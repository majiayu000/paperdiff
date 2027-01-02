"""Recognize a narrow, statically declared YACS training gradient-clip default."""
from __future__ import annotations

import ast
import io
import math
import tokenize


def _path(node: ast.AST) -> tuple[str, ...]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return (node.id, *reversed(parts)) if isinstance(node, ast.Name) else ()


def _constructor(node: ast.AST, alias: str) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == alias and not node.args and not node.keywords)


def _literal_data(node: ast.AST) -> bool:
    # Accept inert sibling data in a configuration declaration, not a
    # call, reference, comprehension, expression or mutable alias.
    try:
        data = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, RecursionError, MemoryError):
        return False
    pending = [data]
    while pending:
        value = pending.pop()
        if isinstance(value, (tuple, list)):
            pending.extend(value)
        elif type(value) not in (str, int, float, bool, type(None)):
            return False
    return True


def _import_names(node: ast.Import | ast.ImportFrom) -> set[str]:
    return {item.asname or item.name.split(".")[0] for item in node.names}


def _version_probe(node: ast.AST, modules: set[str], names: set[str], alias: str) -> bool:
    # A declaration can be preceded by an imported module's version query.
    # Recognize the expression shape only; never evaluate it or import it.
    match node:
        case ast.Call(func=ast.Name(id="int"), args=[
            ast.Subscript(value=ast.Call(func=ast.Attribute(
                value=ast.Attribute(value=ast.Name(id=module), attr="__version__"), attr="split"),
                args=[ast.Constant(value=separator)], keywords=[]),
                slice=ast.Constant(value=index))
        ], keywords=[]):
            return ("int" not in names and alias != "int" and module in modules
                    and isinstance(separator, str) and type(index) is int and index >= 0)
    return False


def _attribute_lookup(call: ast.Call, parameters: set[str]) -> bool:
    # A dormant helper's attribute lookup template is not invoked here.
    # Do not accept arbitrary literal code, expressions or call templates.
    match call:
        case ast.Call(func=ast.Name(id="eval"), args=[ast.JoinedStr(values=[
            ast.Constant(value=prefix),
            ast.FormattedValue(value=ast.Name(id=name), conversion=-1, format_spec=None)
        ])], keywords=[]):
            return (isinstance(prefix, str) and prefix.endswith(".")
                    and prefix[:-1] in parameters and name in parameters)
    return False


def _safe_helper(node: ast.FunctionDef, root: str, alias: str, names: set[str]) -> bool:
    # A helper may clone the declared defaults, as in standard YACS use.
    # This is not a claim about overrides applied later to the returned clone.
    reserved = {root, alias, "eval"}
    parameters = {part.arg for part in ast.walk(node) if isinstance(part, ast.arg)} - reserved
    lookup_reads = {
        id(call.func) for call in ast.walk(node)
        if isinstance(call, ast.Call) and _attribute_lookup(call, parameters)
    } if "eval" not in names and alias != "eval" and root != "eval" else set()
    clone_reads = {
        id(call.func.value)
        for call in ast.walk(node)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name) and call.func.value.id == root
        and call.func.attr == "clone" and not call.args and not call.keywords
    }
    for part in ast.walk(node):
        if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = part.args
            if (part.name in reserved or part.decorator_list or args.defaults
                    or any(default is not None for default in args.kw_defaults)
                    or part.returns is not None or part.type_params
                    or any(a.annotation is not None for a in ast.walk(args) if isinstance(a, ast.arg))):
                return False
        elif isinstance(part, ast.Name) and part.id in reserved:
            if id(part) not in clone_reads and id(part) not in lookup_reads:
                return False
        elif isinstance(part, ast.arg) and part.arg in reserved:
            return False
        elif isinstance(part, (ast.Global, ast.Nonlocal)) and reserved.intersection(part.names):
            return False
        elif isinstance(part, (ast.Import, ast.ImportFrom)) and (
            reserved.intersection(_import_names(part)) or "*" in _import_names(part)
        ):
            return False
        elif isinstance(part, ast.ClassDef) and part.name in reserved:
            return False
        elif isinstance(part, ast.ExceptHandler) and part.name in reserved:
            return False
        elif isinstance(part, (ast.MatchAs, ast.MatchStar)) and part.name in reserved:
            return False
        elif isinstance(part, ast.MatchMapping) and part.rest in reserved:
            return False
        elif isinstance(part, ast.Call) and isinstance(part.func, ast.Name) and part.func.id in {
            "globals", "locals", "vars", "eval", "exec", "setattr", "delattr", "__import__"
        } and id(part.func) not in lookup_reads:
            return False
    return True


def _norm_comment(source: str, line: int) -> bool:
    # Exact, adjacent standalone comment token: not arbitrary prose, strings,
    # a generic clipping threshold, a negation, or a distant unrelated note.
    try:
        return any(
            token.type == tokenize.COMMENT and token.start == (line - 1, 0)
            and token.line.strip().casefold() == "# clip gradient norm"
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
        )
    except (tokenize.TokenError, IndentationError):
        return False


def value_clip_roots(call: ast.Call) -> set[str]:
    """Direct, statically named elementwise clipping of a TRAIN.CLIP_GRAD path."""
    if _path(call.func)[-1:] not in (("clip_grad_value_",), ("clip_grad_value",)):
        return set()
    limits = [*call.args[1:2], *(kw.value for kw in call.keywords if kw.arg == "clip_value")]
    return {path[0] for limit in limits if len(path := _path(limit)) == 3
            and path[1:] == ("TRAIN", "CLIP_GRAD")}


def value_clip_imports(tree: ast.Module) -> tuple[dict[str, tuple[str, str, int] | None], bool]:
    """Prove only a unique, unshadowed module-level from-import of a local name.

    An explicit but unproven binding blocks the older filename heuristic.
    No module resolution, attribute chains, dynamic imports or scope execution.
    """
    direct = {id(node) for node in tree.body}
    imports: dict[str, tuple[str, str, int] | None] = {}
    rebound: set[str] = set()
    wildcard = False
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for item in node.names:
                if item.name == "*":
                    wildcard = True
                    continue
                name = item.asname or item.name.split(".")[0]
                if (name in imports or id(node) not in direct
                        or not isinstance(node, ast.ImportFrom)
                        or node.level not in (0, 1) or not node.module
                        or not node.module.isidentifier()):
                    imports[name] = None
                else:
                    imports[name] = (node.module, item.name, node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            rebound.add(node.id)
        elif isinstance(node, ast.arg):
            rebound.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            rebound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            rebound.update(node.names)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            rebound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            rebound.add(node.rest)
    for name in rebound.intersection(imports):
        imports[name] = None
    return imports, wildcard


def grad_clip_default(tree: ast.Module, source: str) -> tuple[str, ast.expr, float] | None:
    """Return only a unique TRAIN.CLIP_GRAD literal on a proven CfgNode tree.

    Fail closed for unsupported module statements, rebindings, aliases and
    duplicate assignments. This deliberately does not evaluate Python or
    resolve external YAML, command-line or run-time configuration merges.
    The adjacent declaration must explicitly identify a gradient norm.
    """
    imports = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.level == 0
        and node.module == "yacs.config" and len(node.names) == 1
        and node.names[0].name == "CfgNode"
    ]
    if len(imports) != 1:
        return None
    imported = imports[0]
    alias = imported.names[0].asname or "CfgNode"
    bound = False
    root = None
    names: set[str] = set()
    modules: set[str] = set()
    nodes: set[tuple[str, ...]] = set()
    assigned: set[tuple[str, ...]] = set()
    result = None
    for stmt in tree.body:
        if stmt is imported:
            if alias in names:
                return None
            bound = True
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            bindings = _import_names(stmt)
            if root is not None or alias in bindings or "*" in bindings:
                return None
            names.update(bindings)
            modules.difference_update(bindings)
            if isinstance(stmt, ast.Import):
                modules.update(bindings)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
            continue
        elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            path = _path(stmt.targets[0])
            if not path:
                return None
            value = stmt.value
            if len(path) == 1:
                name = path[0]
                if name == alias or name == root:
                    return None
                if bound and _constructor(value, alias):
                    if root is not None or name in names:
                        return None
                    root = name
                    nodes.add(path)
                    assigned.add(path)
                elif not _literal_data(value) and not (
                    root is None and _version_probe(value, modules, names, alias)
                ):
                    return None
                names.add(name)
                modules.discard(name)
                continue
            if (root is None or path[0] != root or path[:-1] not in nodes or path in assigned
                    or not all(component.isupper() for component in path[1:])):
                return None
            assigned.add(path)
            if _constructor(value, alias):
                nodes.add(path)
            elif not _literal_data(value):
                return None
            if path[1:] == ("TRAIN", "CLIP_GRAD_MODE"):
                if not isinstance(value, ast.Constant) or value.value != "norm":
                    return None
            if path[1:] == ("TRAIN", "CLIP_GRAD"):
                if stmt.col_offset != 0 or not _norm_comment(source, stmt.lineno):
                    return None
                try:
                    literal = ast.literal_eval(value)
                    if type(literal) not in (int, float) or literal <= 0 or not math.isfinite(literal):
                        return None
                    result = (".".join(path), value, float(literal))
                except (ValueError, TypeError, OverflowError):
                    return None
        elif isinstance(stmt, ast.FunctionDef) and root is not None and _safe_helper(stmt, root, alias, names):
            continue
        else:
            return None
    return result
