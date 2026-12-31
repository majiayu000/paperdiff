"""Report the expression line for Python settings split across physical lines."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


@pytest.mark.parametrize("scope", ["", "class Config:\n"])
@pytest.mark.parametrize("annotation, source, category", [
    ("", "code_literal", "conflict"),
    (": int", "code_default", "ambiguous"),
])
def test_assignment_evidence(tmp_path, scope, annotation, source, category):
    paper = tmp_path / "main.tex"
    paper.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use a batch size of 32.\n\\end{document}\n"
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    indent = "    " if scope else ""
    (repo / "train.py").write_text(
        f"{scope}{indent}batch_size{annotation} = (\n"
        f"{indent}    # training batches\n"
        f"{indent}    16 * 4\n"
        f"{indent})\n"
    )
    out = tmp_path / "out"
    rc = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    assert rc == (1 if category == "conflict" else 0)
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {category: 1}
    setting, = report["findings"][0]["code"]
    loc = "train.py:4" if scope else "train.py:3"
    assert (setting["loc"], setting["text"], setting["source"], setting["value"]) == (
        loc, "16 * 4", source, 64
    )
    assert f"`{loc}`" in (out / "report.md").read_text()


def test_assignment_controls(tmp_path):
    (tmp_path / "train.py").write_text(
        "seed: int = 0\n"
        "epochs = 5\n"
        "lr: float\n"
        "batch_size = (\n    choose()\n)\n"
        "def train():\n    batch_size = 16\n"
    )
    assert sorted((s.key, s.line, s.text) for s in extract_repo(tmp_path)) == [
        ("epochs", 2, "epochs = 5"), ("seed", 1, "seed: int = 0"),
    ]
