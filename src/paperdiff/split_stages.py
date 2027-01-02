"""Recognize direct local holdout stages without estimating global sample shares."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass


@dataclass
class _Split:
    call: ast.Call
    train: tuple[str, ...]
    size: ast.expr


def _split(stmt: ast.stmt) -> _Split | None:
    if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
        return None
    target, call = stmt.targets[0], stmt.value
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id != "train_test_split":
        return None
    if not call.args or any(isinstance(arg, ast.Starred) for arg in call.args):
        return None
    if any(kw.arg is None for kw in call.keywords):
        return None
    if not isinstance(target, (ast.Tuple, ast.List)) or len(target.elts) != 2 * len(call.args):
        return None
    if not all(isinstance(elt, ast.Name) for elt in target.elts):
        return None
    names = [elt.id for elt in target.elts]
    train = tuple(names[::2])
    # A repeated target can overwrite the first result within unpacking.
    counts = Counter(names)
    if "_" in train or any(counts[name] != 1 for name in train):
        train = ()
    sizes = [kw.value for kw in call.keywords if kw.arg == "test_size"]
    if len(sizes) != 1:
        return None
    return _Split(call, train, sizes[0])


def _linked_body(body: list[ast.stmt]) -> dict[ast.expr, int]:
    """Only adjacent assignments in one straight-line body, not aliases or branch flow."""
    linked: dict[ast.expr, int] = {}
    previous = None
    for stmt in body:
        current = _split(stmt)
        if previous is not None and previous.train and current is not None:
            args = current.call.args
            if (len(args) == len(previous.train)
                    and all(isinstance(arg, ast.Name) and arg.id == name
                            for arg, name in zip(args, previous.train))):
                linked[previous.size] = current.size.lineno
                linked[current.size] = previous.size.lineno
        previous = current
    return linked


def linked_holdouts(node: ast.AST) -> dict[ast.expr, int]:
    """Inspect each lexical statement list independently, never joining branches."""
    linked: dict[ast.expr, int] = {}
    for _, value in ast.iter_fields(node):
        if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            linked.update(_linked_body(value))
    return linked
