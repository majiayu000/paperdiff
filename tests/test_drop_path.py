"""Compare explicit DropPath table rows independently of ordinary dropout."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.paper import Line, extract


def check(tmp_path, label, commands, rc):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
config & ViT-B \\
dropout & 0.0 \\
LABEL & 0.15 \\
\end{tabular}
\end{document}
""".replace("LABEL", label))
    (repo / "run.sh").write_text("".join(
        f"python train.py --dropout 0.0 {flags}\n" for flags in commands
    ))
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == rc
    findings = json.loads((out / "report.json").read_text())["findings"]
    assert sorted(f["key"] for f in findings) == ["drop_path", "dropout"]
    assert next(f for f in findings if f["key"] == "dropout")["category"] == "match"
    row = next(f for f in findings if f["key"] == "drop_path")
    assert row["paper"]["loc"] == "main.tex:6"
    assert row["paper"]["column"] == "ViT-B"
    return row


@pytest.mark.parametrize("label", ["drop-path", "DropPath", "drop path rate", r"drop\_path\_rate"])
def test_drop_path_conflict(tmp_path, label):
    row = check(tmp_path, label, ["--drop 0.0 --drop-path 0.1"], 1)
    assert (row["category"], row["effective"]) == ("conflict", [0.1])
    assert [c["loc"] for c in row["code"]] == ["run.sh:1"]


@pytest.mark.parametrize("flag,category", [
    ("--drop_path_rate=0.15", "match"),
    ("--drop-path-schedule 0.15 --drop 0.15", "missing_in_code"),
])
def test_drop_path_rate(tmp_path, flag, category):
    assert check(tmp_path, "DropPath rate", [flag], 0)["category"] == category


def test_drop_path_multiple_recipes(tmp_path):
    row = check(tmp_path, "drop-path", ["--drop-path 0.1", "--drop-path 0.15"], 0)
    assert row["category"] == "ambiguous"
    assert sorted(row["effective"]) == [0.1, 0.15]
    assert sorted(c["loc"] for c in row["code"]) == ["run.sh:1", "run.sh:2"]


@pytest.mark.parametrize("label", ["drop path schedule", "drop-path rate schedule", "no DropPath",
                                   "drop_path_schedule", "path length", "drop probability"])
def test_not_a_drop_path_rate(label):
    rows = [r"\begin{tabular}{ll}", label + r" & 0.15 \\", r"\end{tabular}"]
    assert not extract([Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
