"""Extract experimental-setting claims from a paper (LaTeX source first, PDF as fallback)."""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

from .layer_decay import layer_decay_assignment, layer_decay_scalar
from .keys import KEYS, KEYS_BY_NAME, PHRASES, Key, key_for_symbol
from .minimum_rate import floor_assignment, floor_context, floor_label, floor_statement, qualified_lr
from .values import Num, clean_latex, find_numbers

COMMENT_RE = re.compile(r"(?<!\\)%.*$")
INPUT_RE = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")
TITLE_RE = re.compile(r"\\(?:icml)?title\*?\s*(?:\[[^\]]*\])?\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
SECTION_RE = re.compile(r"\\(section|subsection|subsubsection)\*?\s*(?:\[[^\]]*\])?\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
FIGURE_BEGIN = re.compile(r"\\begin\{(figure\*?|wrapfigure|tikzpicture)\}")
FIGURE_END = re.compile(r"\\end\{(figure\*?|wrapfigure|tikzpicture)\}")
TABULAR_BEGIN = re.compile(r"\\begin\{(tabular\*?|tabularx|longtable|tabulary)\}")
TABULAR_END = re.compile(r"\\end\{(tabular\*?|tabularx|longtable|tabulary)\}")
SENTENCE_SPLIT = re.compile(r"(?<=[.;:])\s+(?=[A-Z\\(])")
CMD_WITH_ARGS = re.compile(r"\\(?:multirow|multicolumn)\s*\{[^}]*\}\s*\{[^}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
BARE_CMD = re.compile(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?")
CITE_RE = re.compile(r"\\(?:cite|citep|citet|ref|eqref|label|url|href)\w*\s*(?:\[[^\]]*\])?\s*\{[^}]*\}")

# Text between a setting name and its value that means the number is not the value itself.
BETWEEN_REJECT = re.compile(r"\b(?:factor|by|every|per|after|than|times|from|multipl\w*|divid\w*|up to|ratio)\b", re.I)
# A unit right after the number means it measures something other than the setting.
UNIT_AFTER = re.compile(r"^\s*(?:tokens|words|characters|GB|MB|hours?|days?|minutes?|seconds?|ms)\b", re.I)
DURATION_AFTER = re.compile(r"^\s*(?:training |gradient |optimization )?(?:steps|iterations|updates|epochs)\b", re.I)
STEPS_AFTER = re.compile(r"^\s*(?:training |gradient |optimization )?(?:steps|iterations|updates)\b", re.I)
LIST_AFTER = re.compile(r"(?:\s*,\s*(?:and\s+|or\s+)?[\d.]+(?:[eE]-?\d+)?){2,}")
RATIO_PART = r"\d+(?:\.\d+)?"
RATIO_RE = re.compile(rf"(?<![\w.]){RATIO_PART}(?:\s*\\?%?\s*[:/]\s*{RATIO_PART})+(?:\s*\\?%)?(?!\w|\.\d)")
TRAIN_FIRST_SPLIT = re.compile(
    r"\btrain(?:ing)?(?:\s*[/,]\s*|\s+and\s+)"
    r"(?:(validation)|(test))(?:\s*[/,]\s*(?:and\s+)?|\s+and\s+)"
    r"(?(1)test|validation)\s+split\b", re.I,
)
WORD_NUMBER_KEYS = {"num_layers", "num_heads", "num_gpus", "epochs"}
COUNT_SKIP_BEFORE = re.compile(r"\b(?:every|each|per|after|last|within|of the)\s*$", re.I)
# Only a complete, unconditional stop statement overrides the "after" guard.
# A preceding learning-rate decay is a milestone, not the training endpoint.
EPOCH_STOP = re.compile(
    r"\s*(?:(?:an?\s+|the\s+)?(?:initial\s+)?learning\s+rate"
    r"(?:\s+of\s+\d+(?:\.\d+)?(?:e[+-]?\d+)?)?\s+"
    r"(?:is\s+decayed|decays)(?:\s+exponentially)?\s+after\s+\d+\s+epochs?,?\s+and\s+)?"
    r"(?:we\s+stop(?:ped)?\s+training|training\s+(?:stops|(?:is|was)\s+stopped))"
    r"\s+after\s+(?P<count>\d+)\s+epochs?\.?\s*",
    re.I,
)
# "Run" alone also describes evaluation, sampling and test-time adaptation.
# Only admit the complete, affirmative optimization count, optionally inside
# a revision markup block that may continue into the next sentence.
OPTIMIZATION_RUN = re.compile(
    r"\s*(?:\\begin\{document\}\s*)?(?:\\blue\{\s*)?we\s+run\s+[1-9]\d*[kK]?\s+optimization iterations"
    r"(?:\s+with\s+a\s+batch\s+size\s+of\s+[1-9]\d*)?\.?\}?\s*",
    re.I,
)
# "For the ablations" satisfies the generic "for" context on its own.
# Require a positive, explicit training budget before assigning this scope.
ABLATION_RUN = re.compile(
    r"(?:^|\.\}+)\s*(?:\\begin\{document\}\s*)?for\s+(?:the\s+)?ablations?,\s+we\s+"
    r"(?:(?P<negative>do\s+not|don't|never)\s+)?run\s+$", re.I,
)
ABLATION_BUDGET = re.compile(
    r"[1-9]\d*[kK]?\s+(?:training|optimization)\s+(?:steps|iterations|updates)"
    r"(?:\s+with\s+[^.;:!?]+)?\.?\}?\s*", re.I,
)
NON_TRAINING = re.compile(r"\b(?:evaluation|validation|inference|sampling|test)\b", re.I)
# "Max grad norm" alone can be a logged statistic. Only take the explicit
# threshold in a settings sentence, never an adjacent Adam or dropout value.
MAX_GRAD_NORM = re.compile(
    r"\s*(?:\\begin\{document\}\s*)?we\s+(?:also\s+)?use\s+"
    rf"(?:Adam\s+beta2\s+of\s+{RATIO_PART},\s+)?"
    rf"(?:a\s+)?max\s+grad\s+norm\s+of\s+(?P<threshold>{RATIO_PART})"
    rf"(?:\s+and\s+LoRA\s+dropout\s+of\s+{RATIO_PART}"
    rf"(?:\s+for\s+models\s+up\s+to\s+\d+B\s+and\s+{RATIO_PART}"
    r"\s+for\s+\d+B\s+and\s+\d+B\s+models)?)?\.?\s*",
    re.I,
)
WINDOW_AFTER = 80
WINDOW_BEFORE = 40


@dataclass
class Line:
    file: str
    line: int
    text: str
    page: int | None = None
    # Zero-based fragment and fragment count for a line with inline includes.
    # The index reconstructs evidence only from fragments actually emitted.
    citation_fragment: tuple[int, int] | None = None

    @property
    def loc(self) -> str:
        if self.page is not None:
            return f"{self.file}:p{self.page}:L{self.line}"
        return f"{self.file}:{self.line}"


@dataclass
class Claim:
    key: str
    value: float | str
    raw: str
    loc: str
    file: str
    line: int
    section: str
    context: str
    origin: str  # "text" | "table"
    values: list[float | str] = field(default_factory=list)  # >1 when the paper lists several values
    column: str | None = None  # table row group and column header, "RoBERTa base LoRA / MNLI"
    step_scope: str | None = None  # inline main/ablation run within one section
    base_rate: bool = False  # exact table label, not surrounding prose or model name

    def to_json(self) -> dict:
        d = {
            "key": self.key, "value": self.value, "raw": self.raw, "loc": self.loc,
            "section": self.section, "context": self.context, "origin": self.origin,
        }
        if len(self.values) > 1:
            d["values"] = self.values
        if self.column:
            d["column"] = self.column
        return d


@dataclass
class Paper:
    label: str
    kind: str  # "latex" | "pdf"
    claims: list[Claim]
    main_file: str | None
    text_blob: str  # cleaned full text, used to answer "does the paper mention X at all"
    title: str = ""
    lines: list[Line] = field(default_factory=list)  # the loaded source lines, for the optional LLM pass


# ---------------------------------------------------------------- LaTeX loading


def _find_main(root: Path) -> Path:
    candidates = []
    for p in sorted(root.rglob("*.tex")):
        try:
            t = p.read_text(errors="replace")
        except OSError:
            continue
        if "\\documentclass" in t and "\\begin{document}" in t:
            candidates.append(p)
    if not candidates:
        raise ValueError(f"no main .tex (with \\documentclass and \\begin{{document}}) under {root}")
    for p in candidates:
        if p.name == "main.tex":
            return p
    return max(candidates, key=lambda p: p.stat().st_size)


def _resolve_input(root: Path, base: Path, name: str) -> Path | None:
    name = name.strip()
    for d in (base.parent, root):
        for cand in (d / name, d / f"{name}.tex"):
            if cand.is_file():
                return cand
    return None


class _EndOfDocument(Exception):
    pass


def load_latex(root: Path) -> tuple[list[Line], str]:
    main = _find_main(root)
    out: list[Line] = []
    seen: set[Path] = set()

    def expand(path: Path) -> None:
        if path in seen:
            return
        seen.add(path)
        rel = str(path.relative_to(root))
        for i, raw in enumerate(path.read_text(errors="replace").splitlines(), start=1):
            text, end, _ = COMMENT_RE.sub("", raw).partition("\\end{document}")
            parts = INPUT_RE.split(text)
            if len(parts) == 1:
                out.append(Line(rel, i, text))
            else:
                spans, names = parts[::2], parts[1::2]
                includes_only = not any(span.strip() for span in spans)
                for position, span in enumerate(spans):
                    if span.strip() or (position == 0 and includes_only):
                        out.append(Line(rel, i, span, citation_fragment=(position, len(spans))))
                    if position < len(names):
                        target = _resolve_input(root, path, names[position])
                        if target is not None:
                            expand(target)
            if end:
                raise _EndOfDocument

    try:
        expand(main)
    except _EndOfDocument:
        pass
    return out, str(main.relative_to(root))


def load_pdf(path: Path) -> list[Line]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    out: list[Line] = []
    for pno, page in enumerate(reader.pages, start=1):
        for i, text in enumerate((page.extract_text() or "").splitlines(), start=1):
            out.append(Line(path.name, i, text, page=pno))
    return out


# ---------------------------------------------------------------- extraction helpers


class _Joined:
    """Several source lines joined into one string, with offsets back to lines."""

    def __init__(self, lines: list[Line], clean: bool = True):
        parts, self.starts, self.lines = [], [], []
        pos = 0
        for ln in lines:
            t = _clean(ln.text) if clean else ln.text
            self.starts.append(pos)
            self.lines.append(ln)
            parts.append(t)
            pos += len(t) + 1
        self.text = " ".join(parts)

    def line_at(self, offset: int) -> Line:
        # Starts are strictly increasing: even an empty line contributes
        # its separator. Preserve the first-line fallback before offset zero.
        idx = max(0, bisect_right(self.starts, offset) - 1)
        return self.lines[idx]


def _clean(s: str) -> str:
    s = CITE_RE.sub("", s)
    return clean_latex(s)


RULES_RE = re.compile(r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})")


def _strip_cell(s: str) -> str:
    s = CMD_WITH_ARGS.sub(r"\1", s)
    s = clean_latex(s)
    s = RULES_RE.sub(" ", s)
    s = BARE_CMD.sub(" ", s)
    s = s.replace("{", " ").replace("}", " ")
    return re.sub(r"\s+", " ", s).strip()


def _other_phrase_in(text: str, key: Key) -> bool:
    for k, rx in PHRASES:
        if k.name != key.name and rx.search(text):
            return True
    return False


BETA_PAIR = re.compile(
    r"\(\s*\\beta_?\{?1\}?\s*,\s*\\beta_?\{?2\}?\s*\)\s*=\s*\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*\)"
)


def _plausible(key: Key, n: Num, text: str) -> bool:
    if re.search(r"[A-Za-z]\($", text[:n.start]):  # m(0), f(1): a function argument, not a setting
        return False
    if key.name == "seed":
        # A random seed is an identifier, not a positive count. Accept explicit
        # zero (also in "seed (0)") but do not turn a signed sentinel into its magnitude.
        if re.search(r"[-−]\s*$", text[:n.start]):
            return False
        if not n.pct and n.value.is_integer() and re.fullmatch(r"\s*(?:=|:|of|is|\()\s*", text[:n.start], re.I):
            return True
    if re.search(r"\(\s*$", text[:n.start]) and re.match(r"\s*\)", text[n.end:]):  # "(2)": an equation number
        return False
    if key.kind == "int":
        return not n.pct and n.value >= 1 and n.value == int(n.value)
    return True


def _warmup_duration(sent: str, marker: re.Match) -> Num | None:
    """Find the step span tied to this warmup, without stealing the next training phase."""
    start = max(0, marker.start() - WINDOW_BEFORE)
    before = sent[start:marker.start()]
    previous = find_numbers(before)
    if previous:
        n = previous[-1]
        gap = before[n.end:]
        if (STEPS_AFTER.match(sent[marker.end():]) and re.fullmatch(r"[\s-]*", gap)) or re.fullmatch(
            r"[\s-]+(?:step|iteration|update)[\s-]+", gap, re.I
        ):
            if not n.pct and n.value.is_integer():
                return Num(n.value, start + n.start, start + n.end, n.raw)

    start = marker.end()
    window = sent[start:start + WINDOW_AFTER]
    for n in find_numbers(window):
        if not STEPS_AFTER.match(window[n.end:]) or n.pct or not n.value.is_integer():
            continue
        if re.search(r"\b(?:then|before|followed by|out of|(?:and|we) train)\b|%\s+of\b",
                     window[:n.start], re.I):
            break
        return Num(n.value, start + n.start, start + n.end, n.raw)
    return None


def _training_ratios(sent: str) -> list[Num]:
    """Keep binary ratios and only directly associated, ordered three-way splits."""
    labels = list(TRAIN_FIRST_SPLIT.finditer(sent))
    ratios = []
    for m in RATIO_RE.finditer(sent):
        raw = m.group(0)
        # Don't accept a partial or malformed chain of ratio components.
        if (re.search(r"\d\s*\\?%?\s*[:/]\s*$", sent[:m.start()])
                or sent[m.end():].lstrip().startswith((":", "/"))):
            continue
        if len(set(re.findall(r"[:/]", raw))) != 1:
            continue
        parts = [float(part) for part in re.findall(RATIO_PART, raw)]
        if labels:
            # A nearby, explicit three-way label must have exactly three
            # values, before the label or connected by a short ratio phrase.
            if len(parts) != 3 or not any(
                (
                    m.end() <= label.start()
                    and re.fullmatch(r"\s*", sent[m.end():label.start()])
                ) or (
                    label.end() <= m.start()
                    and re.fullmatch(r"\s*(?:ratio\s*)?(?:(?:is|of|follows)\s*|[:=]\s*)?",
                                     sent[label.end():m.start()], re.I)
                )
                for label in labels
            ):
                continue
        elif len(parts) != 2:
            continue
        total = sum(parts)
        if total:
            ratios.append(Num(parts[0] / total, m.start(), m.end(), raw))
    # Several directly associated ratios in one sentence are ambiguous.
    return [] if labels and len(ratios) > 1 else ratios


def _claims_from_sentence(sent: str, offset: int, joined: _Joined, section: str) -> list[Claim]:
    claims: list[Claim] = []
    context = re.sub(r"\s+", " ", sent).strip()
    if len(context) > 300:
        context = context[:297] + "..."

    def add(key: str, num_or_str: Num | str, pos: int, values: list | None = None, raw: str | None = None):
        ln = joined.line_at(offset + pos)
        if isinstance(num_or_str, Num):
            value, raw_v = num_or_str.value, raw or num_or_str.raw
        else:
            value, raw_v = num_or_str, raw or num_or_str
        claims.append(Claim(key, value, raw_v, ln.loc, ln.file, ln.line, section, context, "text",
                            values=values or [value]))

    def starts_sentence() -> bool:
        # A split after "At test time:" must not hide the qualifier.
        previous = offset
        while previous and joined.text[previous - 1].isspace():
            previous -= 1
        return not previous or joined.text[previous - 1] == "."

    threshold = MAX_GRAD_NORM.fullmatch(sent)
    if (threshold and starts_sentence() and not NON_TRAINING.search(section)
            and not re.search(r"\b(?:related|previous|prior) work\b", section, re.I)):
        num, = find_numbers(threshold.group("threshold"))
        if 0 < num.value < float("inf"):
            add("grad_clip", num, threshold.start("threshold"))

    endpoint = None
    if "stop" in sent.lower():
        preamble, marker, _ = sent.rpartition(r"\begin{document}")
        stop = EPOCH_STOP.fullmatch(sent, len(preamble) + len(marker))
        # A colon or semicolon can split off a condition from the stop clause.
        if stop:
            previous = offset
            while previous and joined.text[previous - 1].isspace():
                previous -= 1
            if not previous or joined.text[previous - 1] == ".":
                endpoint = stop.start("count")

    warmups = {}
    for marker in re.finditer(KEYS_BY_NAME["warmup_steps"].phrase, sent, re.I):
        if (duration := _warmup_duration(sent, marker)) is not None:
            warmups[duration.start] = duration
            add("warmup_steps", duration, duration.start)

    beta_done = False
    for m in BETA_PAIR.finditer(sent):
        for key, grp in (("adam_beta1", 1), ("adam_beta2", 2)):
            nums = find_numbers(m.group(grp))
            if len(nums) == 1:
                add(key, nums[0], m.start(grp))
                beta_done = True

    for key, rx in PHRASES:
        if beta_done and key.name in ("adam_beta1", "adam_beta2"):
            continue
        if key.name == "train_fraction":
            # "split ... with 75:25 ratio", "a 90/10 train/validation split" -> 0.75, 0.9
            if rx.search(sent):
                for ratio in _training_ratios(sent):
                    add(key.name, ratio, ratio.start)
            continue
        optimization_run = False
        if key.context and not re.search(key.context, sent):
            if key.name != "train_steps" or not OPTIMIZATION_RUN.fullmatch(sent):
                continue
            if NON_TRAINING.search(section):
                continue
            optimization_run = True
            if not starts_sentence():
                continue
        for m in rx.finditer(sent):
            if key.name == "learning_rate" and qualified_lr(sent, m.start()):
                continue
            if key.kind == "str":
                add(key.name, m.group(0), m.start())
                continue
            if key.number_before:
                lo = max(0, m.start() - WINDOW_BEFORE)
                window = sent[lo:m.start()]
                nums = find_numbers(window, words=key.name in WORD_NUMBER_KEYS)
                if not nums:
                    continue
                n = nums[-1]
                if not _plausible(key, n, window):
                    continue
                gap = window[n.end:]
                if not re.fullmatch(r"[\s\-]*(?:[\w\-]+[\s\-]+){0,2}", gap):
                    continue
                if n.raw.isalpha() and not re.fullmatch(r"[\s\-]*", gap):  # "two-layer", not "one extra layer"
                    continue
                if key.name in ("epochs", "train_steps") and COUNT_SKIP_BEFORE.search(window[:n.start]):
                    if key.name != "epochs" or lo + n.start != endpoint:
                        continue
                ablation = None
                if key.name == "train_steps":
                    if lo + n.start in warmups:
                        continue
                    ablation = ABLATION_RUN.search(sent, 0, lo + n.start)
                    if ablation and (
                        ablation["negative"] or not ABLATION_BUDGET.fullmatch(sent, lo + n.start)
                        or NON_TRAINING.search(section) or NON_TRAINING.search(sent, lo + n.start)
                        or (not ablation.start() and not starts_sentence())
                    ):
                        continue
                add(key.name, n, lo + n.start)
                if key.name == "train_steps":
                    if optimization_run:
                        claims[-1].step_scope = "ablation" if "ablation" in section.lower() else "main"
                    elif ablation:
                        claims[-1].step_scope = "ablation"
                continue
            # Step durations are counted above. Only explicit table labels specify warmup epochs.
            if key.name in ("warmup_steps", "warmup_epochs"):
                continue
            window = sent[m.end():m.end() + WINDOW_AFTER]
            nums = [x for x in find_numbers(window) if not UNIT_AFTER.match(window[x.end:])
                    and not DURATION_AFTER.match(window[x.end:])]
            if not nums:
                continue
            n = nums[0]
            if not _plausible(key, n, window):
                continue
            if key.name == "min_learning_rate" and (not starts_sentence() or not floor_statement(sent, m, n)):
                continue
            listed = LIST_AFTER.match(window[n.end:])
            if listed:  # "values of the learning rate: 0.0001, 0.00025, 0.0005": a sweep, not one setting
                vals = [n.value] + [x.value for x in find_numbers(listed.group(0))]
                add(key.name, n, m.end() + n.start, values=vals)
                continue
            between = window[:n.start]
            if len(between) > 60 or BETWEEN_REJECT.search(between) or _other_phrase_in(between, key):
                continue
            if re.search(r"\{\s*$|\bin\s*\{", between):
                close = window.find("}", n.start)
                grid = [x for x in nums if close == -1 or x.start < close]
                add(key.name, n, m.end() + n.start, values=[x.value for x in grid],
                    raw=window[between.rfind("{"):close + 1 if close != -1 else None].strip())
                continue
            add(key.name, n, m.end() + n.start)
    # A sentence giving several values for one setting ("r = 8 and r = 64") compares them; it does not state one.
    for key_name in {c.key for c in claims}:
        group = [c for c in claims if c.key == key_name]
        distinct = list(dict.fromkeys(c.value for c in group))
        if len(distinct) > 1:
            for c in group:
                c.values = distinct
    return claims


MAKECELL_RE = re.compile(r"\\(?:makecell|shortstack)(?:\[[^\]]*\])?\{[^{}]*\}")
MULTICOL_RE = re.compile(r"\\multicolumn\s*\{(\d+)\}")


def _is_number_cell(text: str) -> bool:
    nums = find_numbers(text)
    return len(nums) == 1 and nums[0].start == 0 and nums[0].end == len(text)


def _invalid_setting_context(key: Key, text: str) -> bool:
    if key.name == "min_learning_rate":
        return floor_context(text)
    # A contradictory unit in the label, column header or value rules out comparison.
    if key.name == "warmup_steps":
        return bool(re.search(r"epochs?\b", text, re.I))
    if key.name == "warmup_epochs":
        return bool(re.search(r"%|\b(?:steps?|iterations?|updates?)\b", text, re.I))
    return False


def _param_key(cell_raw: str) -> Key | None:
    """The setting a row is about, if this cell names one ("Batch Size", "# Epochs", "LoRA $\\alpha$")."""
    text = clean_latex(RULES_RE.sub(" ", cell_raw)).strip()
    # A layer-wise LR label contains both "layer" and "lr". Only a complete
    # coefficient label qualifies; never fall back to depth or the base rate.
    if re.search(r"\blayer[- ]?wise\s+(?:lr|learning)\b", text, re.I):
        label = _strip_cell(CITE_RE.sub("", cell_raw))
        key = KEYS_BY_NAME["layer_decay"]
        return key if re.fullmatch(key.phrase, label, re.I) else None
    if not text or len(_strip_cell(cell_raw)) > 40 or re.search(r"ratio|proportion|fraction", text, re.I):
        return None
    if find_numbers(text):  # "LoRA r = 8" labels a configuration in a results table, not a setting row
        return None
    best: tuple[int, int, Key] | None = None
    for key, rx in PHRASES:
        m = rx.search(text)
        if key.name == "learning_rate" and m and qualified_lr(text, m.start()):
            continue
        if m and (best is None or (m.start(), -len(m.group(0))) < (best[0], -best[1])):
            best = (m.start(), len(m.group(0)), key)
    if best is None:
        return None
    key = best[2]
    if key.name == "min_learning_rate" and not floor_label(text, key.phrase):
        return None
    if _invalid_setting_context(key, text):
        return None
    if key.number_before and not re.match(
        r"^\W*(?:#\s*|num(?:ber)?\.? (?:of )?|total )?(?:training )?(?:" + key.phrase + r")", text, re.I
    ):
        return None
    return key


ASSIGN_CHAIN_RE = re.compile(r"((?:\\?[A-Za-z]+(?:_\{?[A-Za-z0-9]+\}?)?\s*=\s*)+)(?=[-+.\d])")


def _assignment_claims(cells, texts, header, group, rows_joined: _Joined, section: str) -> list[Claim]:
    """Settings written as assignments inside a cell, e.g. `$r_q=r_v=8$` or `lr=1e-4, bs=32`."""
    claims: list[Claim] = []
    context = None
    for j, (cpos, raw, _) in enumerate(cells):
        cell = clean_latex(raw)
        assignments = list(ASSIGN_CHAIN_RE.finditer(cell))
        for i, m in enumerate(assignments):
            nums = find_numbers(cell[m.end():])
            if not nums or nums[0].start != 0:
                continue
            keys = {k.name: k for sym in re.split(r"\s*=\s*", m.group(1)) if sym.strip()
                    and (k := key_for_symbol(sym)) is not None}
            if "layer_decay" in keys and not layer_decay_assignment(cell, assignments, i):
                del keys["layer_decay"]
            col = header[j] if header and j < len(header) and header[j] else None
            col = " / ".join(x for x in (group, col) if x) or None
            ln = rows_joined.line_at(cpos)
            for key in sorted((k for k in keys.values() if k.kind != "str"), key=lambda k: k.name):
                if header and j < len(header) and _invalid_setting_context(key, header[j]):
                    continue
                if key.name == "drop_path" and not _drop_path_assignment(cell, m):
                    continue
                if key.name == "min_learning_rate" and not floor_assignment(cell, m, nums[0], " / ".join([col or "", *texts[:min(j, 2)]])):
                    continue
                # Every claim in this row cites the same immutable text.
                if context is None:
                    context = " | ".join(t for t in texts if t)
                claims.append(Claim(key.name, nums[0].value, m.group(0) + nums[0].raw, ln.loc, ln.file, ln.line,
                                    section, context, "table", column=col,
                                    values=[nums[0].value]))
    return claims


# An explicit maximum over network depth can be the scalar DropPath
# parameter, unlike a changing rate over training time.
_DROP_PATH_MAX = r"max(?:imum)?"
_DROP_PATH_DEPTH = r"(?:over|across|along) (?:network depth|depth|layers)"
_DROP_PATH_ANNOTATION = rf"(?:{_DROP_PATH_MAX}(?: {_DROP_PATH_DEPTH})?|linear(?:ly)? {_DROP_PATH_DEPTH})"


def _drop_path_scalar(cell: str, nums) -> bool:
    if len(nums) != 1:
        return False
    number = nums[0]
    before = cell[:number.start].strip().lower()
    after = cell[number.end:].strip().lower()
    # Only accept plain values or explicit maximum/depth annotations.
    # A nominal number in a disabled, conditional or scheduled cell is not
    # evidence for the fixed code rate even when the numbers coincide.
    return (not before or bool(re.fullmatch(_DROP_PATH_MAX + r"\s*[:=]?", before))) and (
        not after or bool(re.fullmatch(rf"\({_DROP_PATH_ANNOTATION}\)", after)))


def _drop_path_assignment(cell: str, match: re.Match) -> bool:
    # A neighboring assignment may have its own scalar. Bound the value
    # only at a separator followed by another assignment, not at a comma
    # or semicolon within a qualification ("0.15; disabled").
    separator = re.compile(r"[,;]\s*(?=" + ASSIGN_CHAIN_RE.pattern + ")")
    prefix = cell[:match.start()].strip()
    if prefix:
        if not ASSIGN_CHAIN_RE.match(cell.lstrip()):
            return False
        previous = list(separator.finditer(cell, 0, match.end() + 1))
        if not previous or previous[-1].end() != match.start():
            return False
    value = cell[match.end():]
    end = separator.search(value)
    if end:
        value = value[:end.start()]
    value = value.strip()
    return _drop_path_scalar(value, find_numbers(value))


def _table_claims(rows_joined: _Joined, section: str) -> list[Claim]:
    # Line breaks inside \makecell{a \\ b} are not row ends; blank them without shifting offsets.
    text = MAKECELL_RE.sub(lambda m: m.group(0).replace("\\\\", "  "), rows_joined.text)
    rows: list[list[tuple[int, str, str]]] = []  # (offset, raw, stripped) per cell
    pos = 0
    for row in re.split(r"\\\\", text):
        cells, cpos = [], pos
        for cell in re.split(r"(?<!\\)&", row):
            # A continued cell may start several physical lines after its delimiter.
            content_pos = cpos + len(cell) - len(cell.lstrip())
            span = MULTICOL_RE.search(cell)
            # Normalize a physical cell once; its logical columns share the text and location.
            width = int(span.group(1)) if span else 1
            if width:
                entry = (content_pos, cell, _strip_cell(cell))
                for _ in range(width):
                    cells.append(entry)
            cpos += len(cell) + 1
        rows.append(cells)
        pos += len(row) + 2

    header: list[str] | None = None
    group = ""
    claims: list[Claim] = []
    for cells in rows:
        texts = [c[2] for c in cells]
        if len(texts) < 2:
            continue
        idx = next((i for i in (0, 1) if i < len(cells) and _param_key(cells[i][1])), None)
        # Bare unit headings like "Setting & Steps & Epochs" also look like
        # setting names. Keep the header instead of treating it as a data row.
        if (header is None and idx == 1
                and re.search(r"\b(?:(?:hyper)?parameters?|settings?|config)$", texts[0], re.I)
                and (re.fullmatch(r"epochs?|steps?|iterations?|updates?", texts[1], re.I) or floor_context(texts[1]))
                and not any(find_numbers(t) for t in texts[2:])):
            header = texts
            continue
        if idx is None:
            found = _assignment_claims(cells, texts, header, group, rows_joined, section)
            claims.extend(found)
            if not found and header is None and not any(_is_number_cell(t) for t in texts if t):
                header = texts
            continue
        key = _param_key(cells[idx][1])
        if idx == 1 and texts[0]:
            group = texts[0]
        row_group = group if idx == 1 else ""
        context = None
        for j in range(idx + 1, len(cells)):
            cpos, _, cell = cells[j]
            if not cell or _invalid_setting_context(key, cell):
                continue
            col = header[j] if header and j < len(header) and header[j] else None
            if _invalid_setting_context(key, f"{row_group} / {col or ''}" if key.name == "min_learning_rate" else col or ""):
                continue
            col = " / ".join(x for x in (row_group, col) if x) or None
            ln = rows_joined.line_at(cpos)
            if key.kind == "str":
                vals = [mm.group(0) for mm in re.finditer(key.phrase, cell)]
                if vals:
                    if context is None:
                        context = " | ".join(t for t in texts if t)
                    claims.append(Claim(key.name, vals[0], cell, ln.loc, ln.file, ln.line, section,
                                        context, "table", values=vals, column=col))
                continue
            if key.name == "layer_decay" and not layer_decay_scalar(cell):
                continue
            nums = find_numbers(cell)
            if not nums:
                continue
            if key.name == "min_learning_rate" and (nums[0].pct or not _is_number_cell(cell)):
                continue
            if key.name == "drop_path" and not _drop_path_scalar(cell, nums):
                continue
            if context is None:
                context = " | ".join(t for t in texts if t)
            claims.append(Claim(key.name, nums[0].value, cell, ln.loc, ln.file, ln.line, section,
                                context, "table", values=[n.value for n in nums], column=col,
                                base_rate=key.name == "learning_rate" and texts[idx].lower() == "base learning rate"))
    return claims


def _section_title(s: str) -> str:
    return re.sub(r"\s+", " ", _strip_cell(s)).strip()


def extract(lines: list[Line]) -> list[Claim]:
    claims: list[Claim] = []
    sections = {"section": "", "subsection": "", "subsubsection": ""}
    in_appendix = False
    para: list[Line] = []
    table: list[Line] | None = None

    def section_path() -> str:
        parts = [sections[k] for k in ("section", "subsection", "subsubsection") if sections[k]]
        path = " > ".join(parts)
        return f"Appendix: {path}" if in_appendix else path

    def flush_para() -> None:
        if not para:
            return
        joined = _Joined(para)
        offset = 0
        for sent in SENTENCE_SPLIT.split(joined.text):
            start = joined.text.find(sent, offset)
            claims.extend(_claims_from_sentence(sent, start, joined, section_path()))
            offset = start + len(sent)
        para.clear()

    in_figure = False
    for ln in lines:
        text = ln.text
        # Figures hold plotting details (smoothing, colours), not training settings.
        if in_figure or FIGURE_BEGIN.search(text):
            in_figure = not FIGURE_END.search(text)
            flush_para()
            continue
        if table is not None:
            table.append(ln)
            if TABULAR_END.search(text):
                claims.extend(_table_claims(_Joined(table, clean=False), section_path()))
                table = None
            continue
        if TABULAR_BEGIN.search(text):
            flush_para()
            table = [ln]
            if TABULAR_END.search(text):
                claims.extend(_table_claims(_Joined(table, clean=False), section_path()))
                table = None
            continue
        if "\\appendix" in text:
            flush_para()
            in_appendix = True
        m = SECTION_RE.search(text)
        if m:
            flush_para()
            level = m.group(1)
            sections[level] = _section_title(m.group(2))
            if level == "section":
                sections["subsection"] = ""
                sections["subsubsection"] = ""
            elif level == "subsection":
                sections["subsubsection"] = ""
            continue
        if not text.strip():
            flush_para()
            continue
        para.append(ln)
    flush_para()

    seen, unique = set(), []
    for c in claims:
        sig = (c.key, str(c.value), c.loc, c.column, c.step_scope, c.base_rate)
        if sig not in seen:
            seen.add(sig)
            unique.append(c)
    return unique


def load_paper(kind: str, path: Path, label: str) -> Paper:
    if kind == "latex":
        lines, main = load_latex(path)
    else:
        lines, main = load_pdf(path), None
    claims = extract(lines)
    blob = " ".join(_clean(ln.text) for ln in lines)
    m = TITLE_RE.search(" ".join(ln.text for ln in lines)) if kind == "latex" else None
    title = _section_title(m.group(1)) if m else ""
    return Paper(label, kind, claims, main, blob, title, lines)


def mentions(paper: Paper, key_name: str) -> bool:
    """Whether the paper mentions a setting at all, even without a value we could parse."""
    key = KEYS_BY_NAME[key_name]
    flags = 0 if key.name == "optimizer" else re.I
    return any(key_name != "learning_rate" or not qualified_lr(paper.text_blob, m.start())
               for m in re.finditer(key.phrase, paper.text_blob, flags))


__all__ = ["Claim", "Paper", "Line", "KEYS", "load_paper", "extract", "mentions"]
