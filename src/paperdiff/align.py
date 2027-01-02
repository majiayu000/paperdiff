"""Pair paper claims with code settings and classify the differences (docs/design.md §5)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .code import Setting
from .keys import KEYS, KEYS_BY_NAME, code_leaf
from .paper import NON_TRAINING, Claim, Paper, mentions
from .values import equal, fmt

UNOWNED = "files not tied to another section"
CATEGORIES = ("conflict", "ambiguous", "missing_in_code", "missing_in_paper", "match")

# Words in section titles that say nothing about which script an experiment uses.
SCOPE_STOPWORDS = {
    "appendix", "details", "detail", "implementation", "experiment", "experiments", "experimental", "setup",
    "settings", "setting", "training", "train", "hyperparameters", "hyperparameter", "additional", "results",
    "result", "data", "dataset", "datasets", "task", "tasks", "and", "the", "for", "with", "our", "method",
    "methods", "model", "models", "used", "using", "main", "more", "further", "study", "studies", "analysis",
    "evaluation", "baseline", "baselines", "empirical", "other", "all", "fine", "tuning", "pre",
}


@dataclass
class Finding:
    category: str
    key: str
    claim: Claim | None
    candidates: list[Setting] = field(default_factory=list)  # sorted by priority, highest first
    effective: list[object] = field(default_factory=list)  # distinct values at the highest priority level
    scope: str | None = None
    note: str = ""

    def to_json(self) -> dict:
        return {
            "category": self.category,
            "key": self.key,
            "paper": self.claim.to_json() if self.claim else None,
            "code": [c.to_json() for c in self.candidates],
            "effective": self.effective,
            "scope": self.scope,
            "note": self.note,
        }


def _tokens(text: str, stop: set[str] = SCOPE_STOPWORDS) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower().replace("-", "")) if len(t) >= 3 and
            t not in stop and not t.isdigit()]


def _unit(s: Setting) -> str:
    """The path text a setting is scoped by: the script a command launches plus the file it is in."""
    return re.sub(r"[^a-z0-9]", "", f"{s.target or ''} {s.file}".lower())


def _levels(claim: Claim) -> list[str]:
    levels = [p for p in claim.section.removeprefix("Appendix: ").split(" > ") if p]
    if claim.column:
        levels += claim.column.split(" / ")
    return levels


def _scope_units(claim: Claim, units: dict[str, bool], cand_units: set[str] | None = None,
                 stop: set[str] = SCOPE_STOPWORDS) -> tuple[set[str], list[str]]:
    """Narrow to the files an experiment probably uses, from general (section) to specific (table column).

    `units` maps each scoping unit to whether it is code (a .py file or a command launching one). A level
    that only points at non-code files (say, a config fragment named after the method) is applied only if
    those files actually set the key being checked.
    """
    allowed = set(units)
    used: list[str] = []
    for level in _levels(claim):
        toks = _tokens(level, stop)
        if not toks:
            continue
        scored = [(sum(1 for t in toks if t in u), u) for u in allowed]
        best = max((h for h, _ in scored), default=0)
        if best == 0:
            # A specific level (say a table row group) points at no file: anything narrower would be a guess.
            break
        narrowed = {u for h, u in scored if h == best}
        if cand_units is not None and not narrowed & cand_units and not any(units[u] for u in narrowed):
            continue
        allowed = narrowed
        used.append(level)
    return allowed, used


_Candidate = tuple[Setting, str]  # setting and its normalized scope unit


# Full words only: e.g. "pretrained" may describe weights used in either run.
_EPOCH_STAGE = re.compile(r"(?<![a-z0-9])(?:(pre)[_ -]?train(?:ing)?|fine[_ -]?tun(?:e|ing))(?![a-z0-9])", re.I)
_STAGE_WORDS = {"pretrain", "pretraining", "finetune", "finetuning", "tune"}


def _stages(text: str) -> set[str]:
    return {"pretrain" if m[1] else "finetune" for m in _EPOCH_STAGE.finditer(text)}


def _claim_stages(claim: Claim) -> set[str]:
    # Joint headings introduce both phases; an explicit child/column
    # can narrow that scope. Opposing single-phase labels, however,
    # cannot safely be resolved by picking the innermost one.
    levels = [_stages(level) for level in _levels(claim)]
    specific = set().union(*(stage for stage in levels if len(stage) == 1))
    return specific or set().union(*levels)


def _epoch_candidates(cands: list[_Candidate], stage: str) -> tuple[list[_Candidate], list[_Candidate]]:
    # Inspect original leaf names, not flattened scope units: a parent
    # directory or a --resume argument can describe the checkpoint instead.
    matched, neutral = [], []
    for setting, unit in cands:
        phases = _stages(Path(setting.file).stem)
        if setting.target:
            phases |= _stages(Path(setting.target).name)
        if phases == {stage}:
            matched.append((setting, unit))
        elif not phases:
            neutral.append((setting, unit))
    # A contradictory wrapper/target pair isn't neutral evidence.
    return matched, neutral


def _scope(claim: Claim, cands: list[_Candidate], units: dict[str, bool], owned: set[str],
           stop: set[str]) -> tuple[list[Setting], str | None]:
    stages = _claim_stages(claim) if claim.key == "epochs" else set()
    # Keep ordinary dataset scoping, but never score a phase by substring.
    if stages:
        stop = stop | _STAGE_WORDS
    allowed, used = _scope_units(claim, units, {u for _, u in cands}, stop)
    if stages:
        scoped = [(c, u) for c, u in cands if u in allowed]
        if len(stages) > 1:
            # A joint heading does not distinguish the runs.
            return [c for c, _ in scoped], " > ".join(used) or None
        matched, cands = _epoch_candidates(scoped, next(iter(stages)))
        if matched or not cands:
            labels = [p for p in _levels(claim) if p in used or _stages(p)]
            return [c for c, _ in matched], " > ".join(labels)
    # Inline ablation runs can share the main experiment's section. Never
    # assign their training budget to a generic config, even if values agree.
    if claim.step_scope == "ablation":
        return [c for c, u in cands if u in allowed and "ablation" in u], "ablation"
    if claim.step_scope == "main":
        cands = [(c, u) for c, u in cands if "ablation" not in u]
    if used:
        return [c for c, u in cands if u in allowed], " > ".join(used)
    # No section title points at a file: prefer files that no other section claims.
    unowned = [c for c, u in cands if u not in owned]
    if unowned:
        return unowned, UNOWNED if len(unowned) < len(cands) else None
    return [c for c, _ in cands], None


def _gpu_batch_warning(claim: Claim, cands: list[Setting]) -> str | None:
    if not any(code_leaf(s.name) == "batch_size_per_gpu" for s in cands):
        return None
    text = f"{claim.section} {claim.column or ''} {claim.context}"
    if NON_TRAINING.search(text) or re.search(r"\b(?:eval|evaluate|validate|never|not|no|without)\b|n['’]t\b",
                                             text, re.I):
        return "the batch statement may be negated or for evaluation rather than training"

    # Precedence only resolves alternatives for one run. A command can
    # override its own script's default, not an unrelated config or script.
    if len({Path(s.target or s.file) for s in cands}) > 1:
        return "the per-GPU batch settings may belong to different runs"
    if any(s.batch_role == "uncertain" for s in cands):
        return "the script does not clearly use the per-GPU batch for training"
    if any(s.batch_role == "probe" for s in cands) and not re.search(
        r"\blinear[- ](?:prob(?:e|ing)|classifier|head)\b", text, re.I
    ):
        return "a frozen-feature probe need not use the pretraining batch"
    if _uncertain_gpu_batch(claim, cands):
        return "batch_size_per_gpu is per-device; the paper and top settings must all specify that unit"
    return None


def _uncertain_gpu_batch(claim: Claim, cands: list[Setting]) -> bool:
    # Equal numbers at the same priority can hide mixed units in effective.
    names = {code_leaf(s.name) for s in cands if s.priority == cands[0].priority}
    if "batch_size_per_gpu" not in names:
        return False
    if not names <= {"batch_size_per_gpu", "per_device_train_batch_size"}:
        return True

    # A qualifier elsewhere in a sentence is not evidence for this claim.
    label = KEYS_BY_NAME["batch_size"].phrase
    local = r"per[- ](?:gpu|device)"
    text = claim.context
    if len(re.findall(label, text, re.I)) != 1 or text.endswith("..."):
        return True
    if re.search(r"\b(?:global|effective|total)\b", text, re.I):
        return True
    value = rf"(?: (?:of |is )?{re.escape(claim.raw)})?"
    return not re.search(rf"\b(?:{local}[- ]{label}|{label}{value} {local})\b", text, re.I)


def _top(cands: list[Setting]) -> tuple[list[Setting], list[object]]:
    cands = sorted(cands, key=lambda s: -s.priority)
    if not cands:
        return cands, []
    top_p = cands[0].priority
    distinct: list[object] = []
    for c in cands:
        if c.priority == top_p and not any(equal(c.value, d) for d in distinct):
            distinct.append(c.value)
    return cands, distinct


def _index(settings: list[Setting]) -> tuple[dict[str, bool], dict[str, list[_Candidate]]]:
    """Index once per comparison, preserving input order for equal-priority settings."""
    by_key: dict[str, list[_Candidate]] = {}
    units: dict[str, bool] = {}
    for s in settings:
        code = s.file.endswith(".py") or bool(s.target and s.target.endswith(".py"))
        unit = _unit(s)
        units[unit] = units.get(unit, False) or code
        by_key.setdefault(s.key, []).append((s, unit))
    return units, by_key


def classify(claim: Claim, settings: list[Setting], units: dict[str, bool] | None = None,
             owned: set[str] | None = None, stop: set[str] = SCOPE_STOPWORDS) -> Finding:
    if units is None:
        units, by_key = _index(settings)
        pairs = by_key.get(claim.key, [])
    else:
        pairs = [(s, _unit(s)) for s in settings if s.key == claim.key]
    return _classify(claim, pairs, units, owned or set(), stop)


def _classify(claim: Claim, pairs: list[_Candidate], units: dict[str, bool], owned: set[str],
              stop: set[str]) -> Finding:
    if claim.key == "learning_rate":
        if claim.base_rate:
            pairs = [(s, u) for s, u in pairs if not s.absolute_override]
        else:
            pairs = [(s, u) for s, u in pairs if s.name != "--blr"]
    if not pairs:
        return Finding("missing_in_code", claim.key, claim, note="no setting with this name found in the code")
    cands, scope = _scope(claim, pairs, units, owned, stop)
    if not cands:
        return Finding("missing_in_code", claim.key, claim, scope=scope,
                       note="not set in the files this section points to")
    cands, effective = _top(cands)
    top_p = cands[0].priority
    if claim.key == "batch_size":
        for c in cands:
            if c.priority == top_p and c.accumulation_line is not None:
                return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                               f"batch_size at {c.loc} may be a micro-batch: gradient_accumulation_steps "
                               f"exceeds one at {c.file}:{c.accumulation_line}. Check the effective batch "
                               "per optimizer update before comparing with the paper.")
    if claim.key == "train_fraction":
        for c in cands:
            if c.priority == top_p and c.split_stage_line is not None:
                return Finding("ambiguous", claim.key, claim, cands, [], scope,
                               f"train_test_split at {c.loc} is linked to another split at "
                               f"{c.file}:{c.split_stage_line}; these are local fractions, not an "
                               "established overall training share.")
    in_top = any(equal(v, claim.value) for v in effective)
    multi = len(claim.values) > 1

    if claim.key == "batch_size" and (warning := _gpu_batch_warning(claim, cands)):
        return Finding("ambiguous", claim.key, claim, cands, effective, scope, warning)

    top_sources = {c.source for c in cands if c.priority == top_p}
    yacs_note = ("comparison uses a declared YACS default; runtime configuration merges are not resolved"
                 if "yacs_default" in top_sources else "")
    top_source = ", ".join(sorted(top_sources)) if yacs_note else cands[0].source
    if in_top and not multi and len(effective) == 1:
        return Finding("match", claim.key, claim, cands, effective, scope, yacs_note)
    if in_top and not multi:
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       f"{len(effective)} different values at the same precedence ({top_source}); "
                       "one matches, and the tool cannot tell which one this experiment used")
    if in_top and multi:
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       f"the paper lists several values here ({', '.join(fmt(v) for v in claim.values)})")
    # Earlier branches already settle top-priority matches. Only the
    # first overridden match is needed for the remaining diagnostic.
    lower = next((c for c in cands if equal(c.value, claim.value)), None)
    if lower is not None:
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       f"paper value appears only as a {lower.source} ({lower.loc}), which a {top_source} "
                       f"(precedence {top_p}) likely overrides")
    if multi and any(equal(v, e) for v in claim.values for e in effective):
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       "one of the several values the paper lists matches the code")
    if len(effective) > 1:
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       f"the code sets {len(effective)} different values at the same precedence and none equals "
                       "the paper; the tool cannot tell which one this experiment used")
    if yacs_note and "code_default" in top_sources:
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       "a function-signature default shares precedence with a YACS default; " + yacs_note)
    if cands[0].source == "code_default":
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       "the only value found is a function-signature default, which callers often override")
    if scope == UNOWNED:
        return Finding("ambiguous", claim.key, claim, cands, effective, scope,
                       "no section or table title points at a specific file, so the code compared here may "
                       "belong to a different experiment")
    return Finding("conflict", claim.key, claim, cands, effective, scope, yacs_note)


CORE_GROUPS = [("learning_rate",), ("min_learning_rate",), ("batch_size",), ("epochs", "train_steps"), ("seed",), ("optimizer",)]


def align(paper: Paper, settings: list[Setting]) -> list[Finding]:
    units, by_key = _index(settings)
    # The method's own name ("LoRA: ...") shows up in most paths and says nothing about which script.
    name = paper.title.split(":", 1)[0] if ":" in paper.title else ""
    stop = SCOPE_STOPWORDS | set(_tokens(name))
    owned: set[str] = set()
    # Ownership depends only on the section and column labels, not the
    # claim's key or value. Scan each scope once even for multi-key tables.
    seen_scopes: set[tuple[str, str | None]] = set()
    for c in paper.claims:
        scope = (c.section, c.column)
        if scope in seen_scopes:
            continue
        seen_scopes.add(scope)
        allowed, used = _scope_units(c, units, stop=stop)
        if used:
            owned |= allowed
    findings = [_classify(c, by_key.get(c.key, []), units, owned, stop) for c in paper.claims]
    claimed = {c.key for c in paper.claims}
    for group in CORE_GROUPS:
        if any(k in claimed or mentions(paper, k) for k in group):
            continue
        for k in group:
            cands, effective = _top([s for s, _ in by_key.get(k, []) if s.name != "--blr"])
            if cands:
                findings.append(Finding("missing_in_paper", k, None, cands, effective,
                                        note="the code sets this but the paper never mentions it"))
                break
    order = {c: i for i, c in enumerate(CATEGORIES)}
    key_order = {k.name: i for i, k in enumerate(KEYS)}
    findings.sort(key=lambda f: (order[f.category], key_order.get(f.key, 99), f.claim.loc if f.claim else ""))
    return findings
