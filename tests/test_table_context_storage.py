from paperdiff.paper import Line, extract


def test_wide_table_rows_share_identical_citation_context():
    columns = 128
    rows = [
        r"\begin{tabular}{" + "l" + "c" * columns + "}",
        "Setting & " + " & ".join(f"Model{x}" for x in range(columns)) + r" \\",
        "Batch Size & " + " & ".join(str(x + 1) for x in range(columns)) + r" \\",
        "Other & " + " & ".join("lr=0.001, bs=32" for _ in range(columns)) + r" \\",
        r"\end{tabular}",
    ]
    claims = extract([Line("wide.tex", i, row) for i, row in enumerate(rows, 1)])
    batch = [c for c in claims if c.line == 3]
    assigned = [c for c in claims if c.line == 4]
    assert len(batch) == columns
    assert len(assigned) == 2 * columns
    assert [(c.key, c.value, c.column) for c in batch] == [
        ("batch_size", i + 1, f"Model{i}") for i in range(columns)
    ]
    assert [(c.key, c.value, c.column) for c in assigned] == [
        (key, value, f"Model{i}")
        for i in range(columns)
        for key, value in [("learning_rate", 0.001), ("batch_size", 32)]
    ]
    assert batch[0].context == "Batch Size | " + " | ".join(str(x + 1) for x in range(columns))
    assert assigned[0].context == "Other | " + " | ".join("lr=0.001, bs=32" for _ in range(columns))
    # A context is immutable and repeated in every claim from its row.
    assert len({id(c.context) for c in batch}) == 1
    assert len({id(c.context) for c in assigned}) == 1
    assert batch[0].context != assigned[0].context


def test_rows_without_values_and_single_claim_keep_old_semantics():
    rows = [r"\begin{tabular}{lcc}", r"Setting & A & B \\",
            r"Batch Size & n/a & 8 \\", r"Other & --- & n/a \\", r"\end{tabular}"]
    claims = extract([Line("control.tex", i, row) for i, row in enumerate(rows, 1)])
    assert [(c.key, c.value, c.column, c.loc, c.context) for c in claims] == [
        ("batch_size", 8, "B", "control.tex:3", "Batch Size | n/a | 8"),
    ]
