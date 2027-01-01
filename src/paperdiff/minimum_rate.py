"""Conservative paper-side rules for a literal learning-rate floor."""
from __future__ import annotations

import re

from .values import Num


def floor_statement(sent: str, m: re.Match, n: Num) -> bool:
    # Only standalone, unconditional declarations. A number reached at an
    # epoch, a percentage of peak, or a disabled value isn't a scalar floor.
    prefix = sent[:m.start()].rpartition(r"\begin{document}")[2].strip()
    gap = sent[m.end():m.end() + n.start].strip()
    tail = sent[m.end() + n.end:].strip()
    return (not n.pct and re.fullmatch(r"(?:(?:we (?:use|set)|we train with) *)?(?:the|a|our)?", prefix, re.I)
            and re.fullmatch(r"(?:is|of|=|:|to|is set to)?", gap, re.I)
            and re.fullmatch(r"\.?\s*(?:\\end\{document\})?", tail))



# A qualified label must never fall back to the generic rate even if the
# complete declaration is conditional or cannot be parsed.
def qualified_lr(text: str, start: int) -> bool:
    return bool(re.search(r"\b(?:minimum|min|warm[-\s]*up)(?:[-\s]+|\\?_)$",
                          text[:start], re.I))


def floor_label(text: str, phrase: str) -> bool:
    return bool(re.fullmatch(r"(?:\\begin\{tabular\}\{[^{}]*\}\s*)?" + phrase, text, re.I))


def floor_context(text: str) -> bool:
    return bool(re.search(r"disabled|not used|epochs?|steps?|warm[- ]?up|schedule|%", text, re.I))


def floor_assignment(cell: str, m: re.Match, n: Num) -> bool:
    return not (cell[:m.start()].strip() or n.pct or cell[m.end() + n.end:].strip())
