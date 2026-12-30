from paperdiff import paper


def test_spanned_row_normalizes_physical_cell_once(monkeypatch):
    original = paper._strip_cell
    seen = []

    def count(raw):
        if r"\multicolumn" in raw:
            seen.append(raw)
        return original(raw)

    monkeypatch.setattr(paper, "_strip_cell", count)
    width = 64
    rows = [
        r"\begin{tabular}{l" + "c" * width + "}",
        "Setting & " + " & ".join(f"Model {i}" for i in range(width)) + r" \\",
        r"Batch Size & \multicolumn{64}{c}{\textbf{32}} \\",
        r"\end{tabular}",
    ]
    claims = paper.extract([paper.Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
    assert [(c.key, c.value, c.column, c.loc) for c in claims] == [
        ("batch_size", 32, f"Model {i}", "table.tex:3") for i in range(width)
    ]
    assert len(seen) == 1


def test_multicolumn_assignments_keep_each_column():
    rows = [
        r"\begin{tabular}{lcc}",
        r"Setting & A & B \\",
        r"Other & \multicolumn{2}{c}{lr=0.001} \\",
        r"\end{tabular}",
    ]
    claims = paper.extract([paper.Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
    assert [(c.key, c.value, c.column, c.loc) for c in claims] == [
        ("learning_rate", 0.001, name, "table.tex:3") for name in ("A", "B")
    ]
