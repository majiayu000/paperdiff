"""Extract settings from a code repository without executing it."""

from __future__ import annotations

import ast
import fnmatch
import io
import json
import math
import re
import shlex
import warnings
from codecs import BOM_UTF8
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

from .base_rate import Declaration, inspect_parser
from .keys import code_leaf, key_for_code_name
from .values import parse_scalar
from .yacs_defaults import grad_clip_default, value_clip_imports, value_clip_roots

# Higher wins when guessing which value is in effect (docs/design.md §4).
PRIORITY = {"command": 4, "config": 3, "argparse_default": 2, "flag_default": 2, "code_default": 1, "code_literal": 1, "yacs_default": 1}

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "env", "site-packages", "__pycache__", "build", "dist",
             "third_party", "tests", "test", ".github", ".tox", ".mypy_cache"}
SKIP_FILES = {"environment.yml", "environment.yaml", ".pre-commit-config.yaml", "package.json",
              "package-lock.json", "tsconfig.json", "mkdocs.yml", "codecov.yml", ".readthedocs.yaml"}
MAX_FILE_BYTES = 1_000_000
OPTIMIZER_CLASSES = {"Adam", "AdamW", "SGD", "RMSprop", "Adagrad", "Adadelta", "Adafactor", "LAMB", "Lamb",
                     "Lion", "Adamax", "NAdam", "RAdam", "AdamWeightDecayOptimizer", "AdamOptimizer",
                     "GradientDescentOptimizer", "MomentumOptimizer", "Muon"}
OPTIMIZER_KWARGS = {"lr": "learning_rate", "learning_rate": "learning_rate", "weight_decay": "weight_decay",
                    "weight_decay_rate": "weight_decay", "momentum": "momentum", "eps": "adam_epsilon",
                    "epsilon": "adam_epsilon"}
SEED_CALLS = {"manual_seed", "manual_seed_all", "seed", "set_seed", "seed_everything", "set_random_seed"}
ABSOLUTE_RATE_FLAGS = {"--lr", "--learning-rate", "--learning_rate"}
LAUNCHERS = re.compile(r"(?:^|\s|/)(?:python[\d.]*|torchrun|accelerate|deepspeed|horovodrun|mpirun|srun)\b")
# Only a standalone executable, optionally after simple environment bindings.
# Keep those bindings out of the argument scanner (e.g. SEED= is not --seed).
FAIRSEQ_TRAIN = re.compile(
    r"""(?:[A-Za-z_][A-Za-z0-9_]*=(?:[\w.,:/+-]*|'[^']*'|"[^"]*")\s+)*"""
    r"(?P<command>(?:[\w./+-]*/)?fairseq-train)(?=\s|$)"
)


@dataclass
class Setting:
    key: str
    name: str  # identifier as written in the code
    value: float | str | bool | None
    source: str  # one of PRIORITY
    file: str
    line: int
    text: str  # the source line, trimmed
    target: str | None = None  # for commands: the script they launch
    accumulation_line: int | None = None  # context for a bare batch size, not another batch candidate
    batch_role: str | None = None  # internal evidence, not an assertion that a run occurred

    absolute_override: bool = False  # only when a mixed command has a proven parser

    @property
    def loc(self) -> str:
        return f"{self.file}:{self.line}"

    @property
    def priority(self) -> int:
        return PRIORITY[self.source]

    def to_json(self) -> dict:
        d = {"key": self.key, "name": self.name, "value": self.value, "source": self.source, "loc": self.loc,
             "text": self.text}
        if self.target:
            d["target"] = self.target
        return d


def _mapped(name: str, value: object) -> tuple[str, float | str | bool | None] | None:
    key = key_for_code_name(name)
    if key is None:
        return None
    if key.name == "warmup_epochs" and isinstance(value, str) and "%" in value:
        return None  # parse_scalar would turn a percentage into a fractional epoch.
    v = parse_scalar(value)
    leaf = code_leaf(name)
    if isinstance(v, float) and leaf in key.code_transforms:
        v = key.code_transforms[leaf](v)
    if key.kind in ("int", "float") and (not isinstance(v, float) or not math.isfinite(v)):
        return None
    if key.name == "min_learning_rate" and (v < 0 or "%" in str(value)):
        return None  # Ignore negative sentinels and relative floors.
    if key.kind == "str" and not isinstance(v, str):
        return None
    return key.name, v


# ---------------------------------------------------------------- Python


def _literal(node: ast.AST) -> object:
    """Evaluate constants and simple numeric expressions such as 1e-3, -1, 2**10, 130 // 4, 3 * 10**-4."""
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        pass
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Pow, ast.Div, ast.FloorDiv, ast.Add, ast.Sub)):
        left, right = _literal(node.left), _literal(node.right)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)) and not isinstance(left, bool):
            try:
                if isinstance(node.op, ast.Pow):
                    return left ** right if abs(right) < 64 else None
                if isinstance(node.op, ast.FloorDiv):
                    return left // right if right else None
                return {ast.Mult: left * right, ast.Add: left + right, ast.Sub: left - right,
                        ast.Div: left / right if right else None}[type(node.op)]
            except (OverflowError, ZeroDivisionError):
                return None
    return _NOT_LITERAL


_NOT_LITERAL = object()


def _call_name(func: ast.AST) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _accumulates(expr: ast.expr) -> bool:
    """Prove a positive integer product exceeds one without computing it."""
    factors = [expr]
    multiple = False
    while factors:
        node = factors.pop()
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            factors.extend((node.left, node.right))
        elif isinstance(node, ast.Constant) and type(node.value) is int and node.value > 0:
            multiple |= node.value > 1
        else:
            return False
    return multiple


def _batch_context(body: list[ast.stmt]) -> dict[ast.expr, int]:
    """Pair direct sibling assignments only, regardless of declaration order."""
    batches = []
    steps = []
    for stmt in body:
        if isinstance(stmt, ast.Assign):
            # Chained and unpacking targets can rebind the same name, even
            # though their values are not interpreted as simple declarations.
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                if any(isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)
                       and part.id == "gradient_accumulation_steps"
                       for target in stmt.targets for part in ast.walk(target)):
                    return {}
                continue
            target = stmt.targets[0]
        elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
            target = stmt.target
        else:
            continue
        if not isinstance(target, ast.Name) or stmt.value is None:
            continue
        if target.id == "gradient_accumulation_steps":
            if isinstance(stmt, ast.AugAssign):
                return {}
            steps.append(stmt.value)
        elif target.id == "batch_size":
            batches.append(stmt.value)
    if batches and len(steps) == 1 and _accumulates(steps[0]):
        return {batch: steps[0].lineno for batch in batches}
    return {}


def _batch_role(tree: ast.Module) -> str | None:
    """Look for reasons NOT to treat a local per-GPU flag as pretraining.

    No data flow or execution: only inspect parsed references and calls. A
    standalone parser fragment remains a default, not proof of an unused flag.
    """
    calls = set()
    read = frozen = head = evaluation = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "batch_size_per_gpu" and isinstance(node.ctx, ast.Load):
            read = True
        if isinstance(node, ast.If) and _call_name(node.test) in {"eval", "evaluate", "validate", "eval_only"}:
            evaluation = True
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        calls.add(name)
        if name == "requires_grad_" and node.args and isinstance(node.args[0], ast.Constant):
            frozen |= node.args[0].value is False
        if name == "train" and isinstance(node.func, ast.Attribute):
            head |= bool(re.search(r"(?:^|_)(?:classifier|head|probe)$", _call_name(node.func.value)))
    if not read and calls & {"parse_args", "parse_known_args"}:
        return "uncertain"
    if read and frozen and head:
        return "probe"
    if read and "backward" not in calls:
        if evaluation or calls & {"evaluate", "validate", "validation", "inference"}:
            return "uncertain"
    return None


def _python_settings(rel: str, src: str, roles: dict[str, str] | None = None,
                     parsers: dict[str, Declaration | str] | None = None,
                     value_clips: set[tuple[str, str | None]] | None = None) -> list[Setting]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)  # warnings about the target repo's code, not ours
            tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return []
    # A required argument can have a command value but no extracted default.
    if roles is not None and ("batch_size_per_gpu" in src or "batch-size-per-gpu" in src):
        if role := _batch_role(tree):
            roles[rel] = role
    lines = src.splitlines()
    out: list[Setting] = []
    accumulation: dict[ast.AST, int] = {}

    if parsers is not None and "/" not in rel and "argparse" in src:
        if parser := inspect_parser(tree, lines):
            parsers[rel] = parser

    def add(name: str, value: object, source: str, node: ast.AST, key: str | None = None) -> None:
        if value is _NOT_LITERAL:
            return
        if key is None:
            mapped = _mapped(name, value)
            if mapped is None:
                return
            key, v = mapped
        else:
            v = parse_scalar(value)
            if v is None or (isinstance(v, float) and not math.isfinite(v)):
                return
        ln = getattr(node, "lineno", 1)
        out.append(Setting(key, name, v, source, rel, ln, lines[ln - 1].strip()[:200] if ln <= len(lines) else "",
                           accumulation_line=accumulation.get(node)))

    clip_refs: set[tuple[str, int]] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            accumulation.update(_batch_context(node.body))
        if isinstance(node, ast.Call):
            fname = _call_name(node.func)
            if value_clips is not None and fname in {"clip_grad_value_", "clip_grad_value"}:
                clip_refs.update((root, node.lineno) for root in value_clip_roots(node))
            if fname == "add_argument":
                opts = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                longs = [o for o in opts if o.startswith("--")] or opts
                default = next((k.value for k in node.keywords if k.arg == "default"), None)
                if longs and default is not None:
                    add(longs[0], _literal(default), "argparse_default", default)
            elif fname.startswith("DEFINE_") and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    default = node.args[1] if len(node.args) > 1 else next(
                        (k.value for k in node.keywords if k.arg == "default"), None)
                    if default is not None:
                        add(first.value, _literal(default), "flag_default", default)
            elif fname.startswith("DEFINE_"):
                # absl/tf also permit all-keyword declarations, including default before name.
                kwargs = {kw.arg: kw.value for kw in node.keywords}
                flag, default = kwargs.get("name"), kwargs.get("default")
                if isinstance(flag, ast.Constant) and isinstance(flag.value, str) and default is not None:
                    add(flag.value, _literal(default), "flag_default", default)
            elif fname in OPTIMIZER_CLASSES:
                add("optimizer", fname, "code_literal", node, key="optimizer")
                for kw in node.keywords:
                    if kw.arg in OPTIMIZER_KWARGS:
                        add(kw.arg, _literal(kw.value), "code_literal", kw.value, key=OPTIMIZER_KWARGS[kw.arg])
                    elif kw.arg == "betas" and isinstance(kw.value, (ast.Tuple, ast.List)):
                        betas = _literal(kw.value)
                        if isinstance(betas, (tuple, list)) and len(betas) == 2:
                            add("betas[0]", betas[0], "code_literal", kw.value.elts[0], key="adam_beta1")
                            add("betas[1]", betas[1], "code_literal", kw.value.elts[1], key="adam_beta2")
            elif fname in SEED_CALLS and node.args:
                add(fname, _literal(node.args[0]), "code_literal", node.args[0], key="seed")
            else:
                for kw in node.keywords:
                    if kw.arg:
                        add(kw.arg, _literal(kw.value), "code_literal", kw.value)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            pos = args.posonlyargs + args.args
            for a, d in zip(pos[len(pos) - len(args.defaults):], args.defaults):
                add(a.arg, _literal(d), "code_default", d)
            for a, d in zip(args.kwonlyargs, args.kw_defaults):
                if d is not None:
                    add(a.arg, _literal(d), "code_default", d)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            add(node.target.id, _literal(node.value), "code_default", node.value)
    if value_clips is not None and clip_refs:
        imports, wildcard = value_clip_imports(tree)
        for root, line in clip_refs:
            if wildcard:
                continue
            if root in imports:
                binding = imports[root]
                if binding is not None:
                    module, exported, imported_at = binding
                    if imported_at < line:
                        value_clips.add((str(Path(rel).with_name(f"{module}.py")), exported))
            else:
                # Keep the old narrow fallback only without an explicit import.
                value_clips.add((rel, root))
                value_clips.add((str(Path(rel).with_name(f"{root}.py")), None))
    if declaration := grad_clip_default(tree, src):
        name, node, value = declaration
        add(name, value, "yacs_default", node, key="grad_clip")
    # Plain `name = value` only at module or class level: inside functions these are mostly counters.
    for scope in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        for node in scope.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                add(node.targets[0].id, _literal(node.value), "code_literal", node.value)
    return out


# ---------------------------------------------------------------- YAML / JSON


def _mapped_config(path: str, value: object) -> tuple[str, float | str | bool | None] | None:
    # Accept only explicit step counts for this alias, not percentages or
    # expressions. Keep the original path on Setting for the report.
    if path.rsplit(".", 1)[-1] == "warm_up_steps":
        if not re.fullmatch(r"[0-9]+", str(value).strip()):
            return None
        return _mapped("warmup_steps", value)
    return _mapped(path, value)


def _yaml_settings(rel: str, src: str) -> list[Setting]:
    # Compose nodes rather than constructing values so each effective scalar
    # still points to its original declaration (even through an alias).
    try:
        loader = yaml.SafeLoader(src)
    except yaml.YAMLError:
        return []
    lines = src.splitlines()
    out: list[Setting] = []

    def walk(node: yaml.Node, path: str) -> None:
        if isinstance(node, yaml.MappingNode):
            loader.flatten_mapping(node)
            # PyYAML flattens inherited entries first, leaving the winner
            # last for each key. Resolve the whole key before walking so a
            # local nested mapping replaces, rather than extends, an inherited one.
            effective = {k.value: v for k, v in node.value if isinstance(k, yaml.ScalarNode)}
            for key, value in effective.items():
                walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, yaml.ScalarNode) and path:
            mapped = _mapped_config(path, node.value)
            if mapped:
                ln = node.start_mark.line + 1
                out.append(Setting(mapped[0], path, mapped[1], "config", rel, ln, lines[ln - 1].strip()[:200]))

    try:
        while loader.check_node():
            doc = loader.get_node()
            if doc is not None:
                walk(doc, "")
    except yaml.YAMLError:
        return []
    finally:
        loader.dispose()
    return out


def _json_settings(rel: str, src: str) -> list[Setting]:
    try:
        data = json.loads(src)
    except (json.JSONDecodeError, ValueError):
        return []
    lines = src.splitlines()
    out: list[Setting] = []
    # The citation policy uses the first quoted leaf occurrence across the file.
    # Reuse that lookup even across different nested paths with the same leaf.
    leaf_lines: dict[str, int] = {}

    def walk(obj: object, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif path and not isinstance(obj, (list, dict)):
            mapped = _mapped_config(path, obj)
            if mapped:
                leaf = path.rsplit(".", 1)[-1]
                if leaf not in leaf_lines:
                    leaf_lines[leaf] = next((i for i, t in enumerate(lines, 1) if f'"{leaf}"' in t), 1)
                ln = leaf_lines[leaf]
                out.append(Setting(mapped[0], path, mapped[1], "config", rel, ln, lines[ln - 1].strip()[:200]))

    walk(data, "")
    return out


# ---------------------------------------------------------------- commands (README, shell scripts)


MD_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# A shell comment starts after whitespace, not inside the assignment word.
SHELL_ASSIGN = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(\S+)(?:\s+#.*)?\s*$")


def _command_lines(rel: str, src: str) -> list[tuple[int, str]]:
    """(first line number, logical command) for each launcher command, joining backslash continuations."""
    is_md = rel.lower().endswith(".md")
    out: list[tuple[int, str]] = []
    fence = ""
    buf, start = "", 0
    for i, raw in enumerate(src.splitlines(), start=1):
        line = raw.rstrip()
        if is_md:
            if m := MD_FENCE.match(line):
                marker, info = m.groups()
                if not fence and (marker[0] == "~" or "`" not in info):
                    fence = marker
                    buf = ""
                    continue
                if fence and marker.startswith(fence) and not info:
                    fence = ""
                    buf = ""
                    continue
            if not fence and not raw.startswith("    "):
                continue
        if not buf:
            start = i
        cont = line.endswith("\\")
        buf += " " + (line[:-1] if cont else line)
        if not cont:
            if LAUNCHERS.search(buf):
                out.append((start, buf.strip().lstrip("$ ").strip()))
            elif "fairseq-train" in buf:
                cmd = buf.strip()
                if is_md and cmd.startswith("$ "):
                    cmd = cmd[2:].lstrip()
                # Do not attribute a second command's arguments to the launcher.
                if (m := FAIRSEQ_TRAIN.match(cmd)) and not re.search(r"[;&|`]|\$\(", cmd):
                    out.append((start, cmd[m.start("command"):]))
            buf = ""
    return out


def _base_flags(tokens: list[str], target: str | None) -> set[str]:
    """Require a literal script launch, not a .py option value or a compound shell command."""
    if not target or not target.endswith(".py") or tokens.count(target) != 1:
        return set()
    prefix = tokens[:tokens.index(target)]
    while prefix and re.fullmatch(r"[A-Za-z_]\w*=\S+", prefix[0]):
        prefix.pop(0)
    if not prefix or not re.fullmatch(r"python[0-9.]*", prefix[0]):
        return set()
    if len(prefix) > 1 and not (prefix[1:3] == ["-m", "torch.distributed.launch"] and
                                all(re.fullmatch(r"--nproc_per_node=\d+", t) for t in prefix[3:])):
        return set()
    if any(re.search(r"[;&|]", t) for t in tokens):
        return set()
    # Inspect raw flag names before unresolved shell variables are discarded.
    flags = [t.partition("=")[0] for t in tokens[tokens.index(target) + 1:]]
    return set(flags) if flags.count("--blr") == 1 and "--" not in flags else set()


def _command_settings(rel: str, src: str, base_commands: list[Setting] | None = None,
                      overrides: list[Setting] | None = None) -> list[Setting]:
    variables: dict[str, str] = {}
    lines = src.splitlines()
    shell_lines = iter(enumerate(lines, 1)) if not rel.lower().endswith(".md") else iter(())
    pending = next(shell_lines, None)
    out: list[Setting] = []
    for ln, cmd in _command_lines(rel, src):
        # Resolve simple bindings seen before this command, not later assignments.
        while pending is not None and pending[0] < ln:
            m = SHELL_ASSIGN.match(pending[1])
            if m:
                variables[m.group(1)] = m.group(2).strip("'\"")
            pending = next(shell_lines, None)
        valid_shell = True
        try:
            tokens = shlex.split(cmd, comments=True)
        except ValueError:
            valid_shell = False
            tokens = cmd.split()
        target = next((t for t in tokens if t.endswith(".py")), None)
        if target is None and "-m" in tokens and tokens.index("-m") + 1 < len(tokens):
            target = tokens[tokens.index("-m") + 1]
        flags = _base_flags(tokens, target) if valid_shell and "--blr" in cmd else set()
        mixed = flags & (ABSOLUTE_RATE_FLAGS | {"--base_lr", "--base-lr"})
        base_only = flags and not mixed
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            name = value = None
            if tok.startswith("-") and len(tok) > 1 and not re.match(r"^-\d", tok):
                if "=" in tok:
                    name, value = tok.split("=", 1)
                elif i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                    name, value = tok, tokens[i + 1]
                    i += 1
            elif "=" in tok and re.match(r"^\+{0,2}[A-Za-z_][\w.]*=", tok):
                name, value = tok.lstrip("+").split("=", 1)
            i += 1
            if name is None or value is None:
                continue
            value = re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", lambda m: variables.get(m.group(1), m.group(0)), value)
            if "$" in value:
                continue
            if base_only and name == "--blr" and base_commands is not None:
                number = parse_scalar(value)
                if isinstance(number, float) and 0 <= number < math.inf:
                    base_commands.append(Setting("learning_rate", name, number, "command", rel, ln,
                                                 lines[ln - 1].strip()[:200], target=target))
                continue
            mapped = _mapped(name, value)
            if mapped:
                setting = Setting(mapped[0], name, mapped[1], "command", rel, ln,
                                  lines[ln - 1].strip()[:200], target=target)
                out.append(setting)
                if mixed and name in ABSOLUTE_RATE_FLAGS and overrides is not None:
                    overrides.append(setting)
    return out


# ---------------------------------------------------------------- repository walk


def _skipped(rel: Path, excludes: list[str]) -> bool:
    if any(part in SKIP_DIRS for part in rel.parts[:-1]) or rel.name in SKIP_FILES:
        return True
    return any(fnmatch.fnmatch(str(rel), pat) for pat in excludes)


def _repo_files(root: Path) -> Iterator[Path]:
    for folder, dirs, files in root.walk():
        # Prune before descent rather than traversing ignored dependency trees.
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
        yield from (folder / name for name in files)


def _evaluation_batch(s: Setting) -> bool:
    # Evaluation scripts can use exactly the same per-GPU option as training.
    if s.key != "batch_size" or code_leaf(s.name) != "batch_size_per_gpu":
        return False
    scope = f"{s.file} {s.target or ''} {s.name.rpartition('.')[0]}"
    return bool(re.search(r"(?<![a-z0-9])(?:eval|evaluate|evaluation|val|validation|test|inference)(?![a-z0-9])",
                          scope, re.I))


def extract_repo(root: Path, excludes: list[str] | None = None) -> list[Setting]:
    excludes = excludes or []
    settings: list[Setting] = []
    roles: dict[str, str] = {}
    parsers: dict[str, Declaration | str] = {}
    base_commands: list[Setting] = []
    overrides: list[Setting] = []
    value_clips: set[tuple[str, str | None]] = set()
    for path in sorted(_repo_files(root)):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root)
        if _skipped(rel, excludes):
            continue
        suffix = path.suffix.lower()
        if suffix not in (".py", ".yaml", ".yml", ".json", ".sh", ".md", ".bash"):
            continue
        if suffix == ".md" and not path.name.lower().startswith("readme"):
            continue  # other notes (issue logs, changelogs) are not instructions for running the code
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        if suffix in (".py", ".json"):
            # Select UTF-8 only for a signed file. Otherwise keep the same
            # default text decoder and newline handling as Path.read_text.
            with path.open("rb") as raw:
                encoding = "utf-8-sig" if raw.read(len(BOM_UTF8)) == BOM_UTF8 else None
                raw.seek(0)
                with io.TextIOWrapper(raw, encoding=io.text_encoding(encoding), errors="replace") as stream:
                    src = stream.read()
        else:
            src = path.read_text(errors="replace")
        r = str(rel)
        if suffix == ".py":
            settings.extend(_python_settings(r, src, roles, parsers, value_clips))
        elif suffix in (".yaml", ".yml"):
            settings.extend(_yaml_settings(r, src))
        elif suffix == ".json":
            settings.extend(_json_settings(r, src))
        else:
            settings.extend(_command_settings(r, src, base_commands, overrides))

    # A direct elementwise clip contradicts a declared norm. Only associate
    # a value clip with an exact static local binding, or the same-file /
    # sibling heuristic when there is no explicit import. Unrelated configs
    # and directories are left alone.
    if value_clips:
        settings = [s for s in settings if s.source != "yacs_default" or
                    ((s.file, None) not in value_clips and
                     (s.file, s.name.partition(".")[0]) not in value_clips)]

    # Resolve after the walk: README often sorts before its launch target.
    seen_defaults = set()
    for command in [*base_commands, *overrides]:
        script = (command.target or "").removeprefix("./")
        parser = parsers.get(script)
        source = parser if isinstance(parser, str) else script
        declaration = parsers.get(source)
        if not isinstance(declaration, Declaration) or (script == source and not declaration.direct):
            continue
        if command.name in ABSOLUTE_RATE_FLAGS:
            command.absolute_override = True
            continue
        settings.append(command)
        if declaration.default is not None and source not in seen_defaults:
            settings.append(Setting("learning_rate", "--blr", declaration.default, "argparse_default",
                                    source, declaration.line, declaration.text))
            seen_defaults.add(source)
    for s in settings:
        if s.key == "batch_size" and code_leaf(s.name) == "batch_size_per_gpu":
            s.batch_role = roles.get(str(Path(s.target or s.file)))
    # An evaluation script may actually train a frozen-feature linear probe.
    return [s for s in settings if s.batch_role == "probe" or not _evaluation_batch(s)]
