"""Static evidence for --blr. Never import or execute the inspected repository."""

import ast
import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Declaration:
    default: float | None
    line: int
    text: str
    direct: bool


def _body(tree: ast.Module, name: str) -> list[ast.stmt]:
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    if len(funcs) == 1 and not funcs[0].decorator_list:
        args = funcs[0].args
        if not (args.args or args.kwonlyargs or args.posonlyargs or args.vararg or args.kwarg):
            return funcs[0].body
    return []


def _entry(tree: ast.Module) -> list[ast.stmt]:
    for node in tree.body:
        match node:
            case ast.If(test=ast.Compare(ast.Name("__name__"), [ast.Eq()], [ast.Constant("__main__")])):
                return node.body
    return []


def _direct(tree: ast.Module) -> bool:
    match _entry(tree):
        case [ast.Assign(_, ast.Call(ast.Attribute(ast.Call(ast.Name("get_args_parser"), [], []),
                                                  "parse_args"), [], [])), *_]:
            return True
        case [ast.Assign([ast.Name(var)], ast.Call(ast.Name("get_args_parser"), [], [])),
              ast.Assign(_, ast.Call(ast.Attribute(ast.Name(receiver), "parse_args"), [], [])), *_]:
            return receiver == var
    return False


def _arguments(body: list[ast.stmt], var: str) -> dict[str, ast.Call] | None:
    """Only a straight-line parser; reject extra bindings, dynamic flags and rate overrides."""
    flags = {}
    for stmt in body:
        # A trailing comma still evaluates a single add_argument call.
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Tuple) and len(stmt.value.elts) == 1:
            stmt = ast.Expr(stmt.value.elts[0])
        match stmt:
            case ast.Expr(ast.Call(ast.Attribute(ast.Name(receiver), method), args, kws) as call) if receiver == var:
                opts = {k.arg: k.value for k in kws}
                if None in opts:
                    return None
                if method == "set_defaults" and not args and not {"lr", "blr"} & opts.keys():
                    continue
                if method != "add_argument" or len(args) != 1 or not isinstance(args[0], ast.Constant):
                    return None
                flag = args[0].value
                if not isinstance(flag, str) or flag in flags:
                    return None
                dest = opts.get("dest")
                if dest and (not isinstance(dest, ast.Constant) or dest.value in ("lr", "blr")):
                    return None
                flags[flag] = call
            case _:
                return None
    return flags


def _declaration(tree: ast.Module, lines: list[str]) -> Declaration | None:
    match _body(tree, "get_args_parser"):
        case [ast.Assign([ast.Name(var)], ast.Call(ast.Attribute(ast.Name("argparse"), "ArgumentParser"), _, kws)),
              *body, ast.Return(ast.Name(result))] if var == result:
            if any(k.arg not in ("add_help", "description") for k in kws):
                return None
            flags = _arguments(body, var)
        case _:
            return None
    if not flags or "--blr" not in flags:
        return None
    if "--lr" in flags:
        lr = {k.arg: k.value for k in flags["--lr"].keywords}
        if "default" in lr and not (isinstance(lr["default"], ast.Constant) and lr["default"].value is None):
            return None
    call = flags["--blr"]
    opts = {k.arg: k.value for k in call.keywords}
    if opts.keys() - {"type", "default", "help", "metavar"}:
        return None
    match opts:
        case {"type": ast.Name("float"), "help": ast.Constant(str(help_text))}:
            if not re.fullmatch(r"base learning rate(?:: absolute_lr = base_lr \* total_batch_size / 256)?",
                                help_text.strip(), re.I):
                return None
        case _:
            return None
    default = opts.get("default", call)
    value = None
    if default is not call:
        if not isinstance(default, ast.Constant):
            return None
        value = default.value
        if value is not None and (type(value) not in (int, float) or not 0 <= value < math.inf):
            return None
    return Declaration(value, default.lineno, lines[default.lineno - 1].strip()[:200], _direct(tree))


def _rebound(tree: ast.Module, name: str, *, factory: bool = False) -> bool:
    # A module alias must still refer to its sole import at the call site.
    bindings = 0
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            if node.name == name:
                if not factory or not isinstance(node, ast.FunctionDef):
                    return True
                bindings += 1
            continue
        for item in ast.walk(node):
            if isinstance(item, ast.Name) and item.id == name and not isinstance(item.ctx, ast.Load):
                return True
            if isinstance(item, ast.Import):
                for alias in item.names:
                    if (alias.asname or alias.name.split(".")[0]) == name:
                        if factory:
                            return True
                        bindings += 1
            if isinstance(item, ast.ImportFrom) and any((a.asname or a.name) in (name, "*") for a in item.names):
                return True
            if isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name) and item.value.id == name:
                if not isinstance(item.ctx, ast.Load):
                    return True
    return bindings != 1


def _parent(tree: ast.Module) -> str | None:
    """One local module, one factory call, one inherited parser, returned parse result."""
    match _entry(tree):
        case [ast.Expr(ast.Call(ast.Name("main"), [], []))]:
            if _rebound(tree, "main", factory=True):
                return None
            entry = _body(tree, "main")
        case other:
            entry = other
    match entry:
        case [ast.Assign(_, ast.Call(ast.Name("parse_args"), [], [])), *_]:
            pass
        case _:
            return None
    match _body(tree, "parse_args"):
        case [ast.Assign([ast.Name(parent)], ast.Call(ast.Attribute(ast.Name(alias), "get_args_parser"), [], [])),
              ast.Assign([ast.Name(var)], ast.Call(ast.Attribute(ast.Name("argparse"), "ArgumentParser"), _,
                                                   [ast.keyword("parents", ast.List([ast.Name(base)]))])),
              *body, ast.Return(ast.Call(ast.Attribute(ast.Name(receiver), "parse_args"), [], []))]:
            if parent != base or var != receiver or len({alias, parent, var}) != 3:
                return None
            flags = _arguments(body, var)
            if flags is None or {"--blr", "--lr"} & flags.keys():
                return None
            imports = [a.name for n in tree.body if isinstance(n, ast.Import)
                       for a in n.names if (a.asname or a.name) == alias]
            if len(imports) == 1 and imports[0].isidentifier() and not _rebound(tree, alias):
                return imports[0] + ".py"
    return None


def inspect_parser(tree: ast.Module, lines: list[str]) -> Declaration | str | None:
    if not any(isinstance(n, ast.Import) and any(a.name == "argparse" and not a.asname for a in n.names)
               for n in tree.body):
        return None
    parser = _declaration(tree, lines) or _parent(tree)
    if (isinstance(parser, Declaration) and _rebound(tree, "get_args_parser", factory=True)
            or isinstance(parser, str) and _rebound(tree, "parse_args", factory=True)):
        return None
    if parser and not _rebound(tree, "argparse"):
        return parser
    return None
