"""DropPath config tables must give a scalar rate, not a temporal schedule."""
import json
import pytest
from paperdiff.cli import main
from paperdiff.paper import extract, Line


@pytest.mark.parametrize("cell", [
    "disabled (nominal 0.15)", "not used (0.15)", "0.15 if enabled",
    "linear from 0.05 to 0.15", "linearly decays to 0.15",
    "0.15 (decays over epochs)", "0.15 at epoch 10",
    "0.15 (maximum over training)", "0.15 or 0.10", "0.05--0.15",
    "0.15 / 0.10", "0.15 (not applied)", "0.15 (disabled)",
    "linearly warm up to 15%", "0.15 (max; disabled)",
    "maximum 0.15 (temporal schedule)",
])
@pytest.mark.parametrize("code_rate", ["0.15", "0.10", "0"])
def test_non_scalar_cli(tmp_path, cell, code_rate):
    report = cli(tmp_path, cell, code_rate, 0)
    assert [(f["key"], f["category"]) for f in report] == [("dropout", "match")]


@pytest.mark.parametrize("cell", [
    "0.15", r"15\%", r"$0.15$", "maximum 0.15", "0.15 (max)",
    "0.15 (maximum over layers)", "max 0.15 (linear over depth)",
    "0.15 (linear over depth)",
])
@pytest.mark.parametrize("code_rate,rc,category", [("0.15", 0, "match"), ("0.10", 1, "conflict")])
def test_scalar_cli(tmp_path, cell, code_rate, rc, category):
    report = cli(tmp_path, cell, code_rate, rc)
    row = next(f for f in report if f["key"] == "drop_path")
    assert row["category"] == category
    assert row["paper"]["loc"] == "main.tex:6"
    assert row["paper"]["value"] == 0.15
    assert row["code"][0]["loc"] == "run.sh:1"


def cli(tmp_path, cell, rate, rc):
    paper, repo, out = (tmp_path / s for s in ("paper", "code", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
setting & ViT \\
dropout & 0.1 \\
DropPath rate & VALUE \\
\end{tabular}
\end{document}
""".replace("VALUE", cell.replace("%", r"\%") if "\\%" not in cell else cell))
    (repo / "run.sh").write_text(f"python train.py --dropout 0.1 --drop-path {rate}\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == rc
    return json.loads((out / "report.json").read_text())["findings"]


def test_not_general_cell_policy():
    rows = [r"\begin{tabular}{ll}", r"dropout & 0.15 (nominal) \\", r"\end{tabular}"]
    assert [(c.key, c.value) for c in extract([Line("t.tex", i, r) for i, r in enumerate(rows)])] == [
        ("dropout", 0.15)
    ]
