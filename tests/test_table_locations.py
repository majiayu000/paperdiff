"""A continued table cell starts on its first content line, not on its preceding &."""

import json

from paperdiff.cli import main
from paperdiff.paper import Line, extract


def test_table_cell_citations_in_both_reports(tmp_path):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\begin{tabular}{lc}\nSetting & Model \\\\\n"
        "Batch Size &\n% continuation\n   32 \\\\\n"
        "Other &\n    lr=0.001 \\\\\n"
        "Epochs & 10 \\\\\n\\end{tabular}\n\\end{document}\n"
    )
    (repo / "train.yml").write_text("batch_size: 32\nlr: 0.002\nepochs: 10\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 1
    data = json.loads((out / "report.json").read_text())
    assert data["summary"] == {"match": 2, "conflict": 1}
    assert {f["key"]: f["paper"]["loc"] for f in data["findings"]} == {
        "batch_size": "main.tex:7", "learning_rate": "main.tex:9", "epochs": "main.tex:10",
    }
    md = (out / "report.md").read_text()
    for line in (7, 9, 10):
        assert f"`main.tex:{line}`" in md


def test_spanned_and_empty_cells_preserve_column_offsets():
    rows = [r"\begin{tabular}{lccc}", r"Setting & A & B & C \\",
            "Batch size & ", r"  \multicolumn{2}{c}{32} &", r"  64 \\",
            r"Epochs & 1 & &", r"  3 \\", r"\end{tabular}"]
    claims = extract([Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
    assert [(c.key, c.value, c.column, c.line) for c in claims] == [
        ("batch_size", 32, "A", 4), ("batch_size", 32, "B", 4), ("batch_size", 64, "C", 5),
        ("epochs", 1, "A", 6), ("epochs", 3, "C", 7),
    ]
