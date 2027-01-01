"""Recognize scalar layer-wise decay settings in paper tables."""

from __future__ import annotations

import re

from .values import find_numbers


# A coefficient can vary the rate across depth without being a time
# schedule. Accept a single value with an explicit factor/depth annotation;
# don't infer a setting from nominal, disabled or ablation-only prose.
_LAYER_FACTOR = r"(?:decay )?(?:factor|coefficient)"
_LAYER_DEPTH = r"(?:(?:per|each) (?:layer|block)|(?:over|across|with|by|along) (?:network depth|depth|layers|blocks))"
_LAYER_NOTE = (
    rf"(?:{_LAYER_FACTOR}|layer[- ]wise(?: schedule)?|"
    rf"(?:(?:geometric(?: decay)?|applied|decay|linear) )?{_LAYER_DEPTH})"
)


def layer_decay_scalar(cell: str) -> bool:
    nums = find_numbers(cell)
    if len(nums) != 1:
        return False
    n = nums[0]
    before, after = cell[:n.start].strip(), cell[n.end:].strip()
    return (not before or bool(re.fullmatch(_LAYER_FACTOR + r"\s*[:=]?", before, re.I))) and (
        not after or bool(re.fullmatch(rf"(?:{_LAYER_NOTE}|\({_LAYER_NOTE}\))", after, re.I)))


def layer_decay_assignment(cell: str, assignments: list[re.Match[str]], i: int) -> bool:
    """Isolate this assignment without treating commas inside its value as separators."""
    match = assignments[i]
    start, end = 0, len(cell)
    if i:
        # Only a separator after another assignment can begin a fresh clause.
        prefix = cell[assignments[i - 1].end():match.start()]
        last = max(prefix.rfind(";"), prefix.rfind(","))
        if last >= 0:
            start = assignments[i - 1].end() + last + 1
    if i + 1 < len(assignments):
        # A separator immediately before the next assignment ends this one.
        tail = cell[match.end():assignments[i + 1].start()]
        sep = re.search(r"[,;]\s*$", tail)
        if sep:
            end = match.end() + sep.start()
    return not cell[start:match.start()].strip() and layer_decay_scalar(cell[match.end():end].strip())
