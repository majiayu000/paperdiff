"""Source-line lookups stay logarithmic for ordinary multirow tables."""

from paperdiff.paper import Line, _Joined, extract


class Position(int):
    comparisons = 0

    def __le__(self, other):
        Position.comparisons += 1
        return super().__le__(other)

    def __gt__(self, other):
        Position.comparisons += 1
        return super().__gt__(other)


def test_table_source_line_lookup_work(monkeypatch):
    original = _Joined.__init__

    def instrument(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.starts = [Position(s) for s in self.starts]

    monkeypatch.setattr(_Joined, "__init__", instrument)
    size = 1024
    lines = [Line("table.tex", 1, r"\begin{tabular}{lc}"),
             Line("table.tex", 2, r"Setting & Model \\")]
    lines.extend(Line("table.tex", i + 3, r"Batch size & 32 \\") for i in range(size))
    lines.append(Line("table.tex", size + 3, r"\end{tabular}"))
    Position.comparisons = 0
    claims = extract(lines)
    assert [(c.key, c.value, c.line) for c in claims] == [
        ("batch_size", 32, i + 3) for i in range(size)
    ]
    print("line offset comparisons:", Position.comparisons)
    assert 0 < Position.comparisons <= size * 16


def test_lookup_boundaries_preserve_legacy_selection():
    lines = [Line("table.tex", 1, "é"), Line("table.tex", 2, ""),
             Line("table.tex", 3, "last")]
    for clean in (False, True):
        joined = _Joined(lines, clean=clean)
        for offset in range(-2, len(joined.text) + 3):
            expected = next((lines[i] for i in reversed(range(len(lines)))
                             if joined.starts[i] <= offset), lines[0])
            assert joined.line_at(offset) is expected
