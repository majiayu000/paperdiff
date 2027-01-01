"""Inline DropPath assignments must obey the same scalar rule as labeled rows."""
import json

import pytest
from paperdiff.cli import main


@pytest.mark.parametrize("cell", [
    "drop_path=0.15 (disabled)", "drop_path=0.15 if enabled",
    "drop_path=0.15 (linearly decays over epochs)",
    "drop_path=0.05 to 0.15 (linear over epochs)",
    "disabled drop_path=0.15", "no drop_path=0.15",
    "drop_path=0.15 (disabled), lr=0.01",
    "lr=0.01, drop_path=0.15 (disabled)",
    "drop_path=0.15; disabled",
])
@pytest.mark.parametrize("rate", ["0", "0.10", "0.15"])
def test_non_scalar_assignment(tmp_path, cell, rate):
    findings = check(tmp_path, cell, rate, 0)
    assert not any(f["key"] == "drop_path" for f in findings)
    if "lr=" in cell:
        assert any(f["key"] == "learning_rate" and f["category"] == "match" for f in findings)


@pytest.mark.parametrize("cell", [
    "drop_path=0.15", r"drop_path=15\%", r"$drop_path=0.15$",
    "drop_path=0.15 (max)", "drop_path=0.15 (linear over depth)",
    "drop_path=0.15 (maximum over layers)",
    "lr=0.01, drop_path=0.15", "drop_path=0.15, lr=0.01",
])
@pytest.mark.parametrize("rate,rc,expected", [("0.15", 0, "match"), ("0.1", 1, "conflict")])
def test_scalar_assignment(tmp_path, cell, rate, rc, expected):
    findings = check(tmp_path, cell, rate, rc)
    result = next(f for f in findings if f["key"] == "drop_path")
    assert (result["category"], result["paper"]["value"]) == (expected, 0.15)
    assert result["paper"]["loc"] == "main.tex:5"
    assert result["code"][0]["loc"] == "run.sh:1"
    if "lr=" in cell:
        assert any(f["key"] == "learning_rate" and f["category"] == "match" for f in findings)


def check(tmp_path, cell, rate, rc):
    paper, repo, out = (tmp_path / s for s in ("paper", "code", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
dropout & 0.1 \\
setting & VALUE \\
\end{tabular}
\end{document}
""".replace("VALUE", cell))
    (repo / "run.sh").write_text(f"python train.py --dropout 0.1 --drop-path {rate} --lr 0.01\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == rc
    findings = json.loads((out / "report.json").read_text())["findings"]
    assert any(f["key"] == "dropout" and f["category"] == "match" for f in findings)
    return findings
