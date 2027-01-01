"""Epoch and step warmups cannot be compared without a training schedule."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo
from paperdiff.paper import Line, extract


@pytest.mark.parametrize(("label", "args", "key", "category", "status"), [
    ("warmup epochs", "--warmup_epochs 20", "warmup_epochs", "match", 0),
    ("Warm-up epochs", "--warmup-epochs 5 --warmup-steps 20", "warmup_epochs", "conflict", 1),
    ("warmup epochs", "--warmup-steps 20", "warmup_epochs", "missing_in_code", 0),
    ("warmup epochs", "--warmup-steps 5", "warmup_epochs", "missing_in_code", 0),
    ("warmup steps", "--warmup-epochs 20", "warmup_steps", "missing_in_code", 0),
    ("warmup steps", "--warmup-epochs 5 --warmup-steps 20", "warmup_steps", "match", 0),
])
def test_warmup_units(tmp_path, label, args, key, category, status):
    paper, repo, out = (tmp_path / n for n in ("paper.tex", "repo", "out"))
    paper.write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
LABEL & 20 \\
training epochs & 300 (B), 200 (L/H) \\
\end{tabular}
\end{document}
""".replace("LABEL", label))
    repo.mkdir()
    (repo / "run.sh").write_text(f"# train\npython train.py --epochs 300 {args}\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == status
    rows = json.loads((out / "report.json").read_text())["findings"]
    assert {r["key"]: r["category"] for r in rows} == {"epochs": "ambiguous", key: category}
    row, = [r for r in rows if r["key"] == key]
    assert row["paper"]["loc"] == "paper.tex:4"
    assert [(s["key"], s["loc"]) for s in row["code"]] == (
        [] if category == "missing_in_code" else [(key, "run.sh:2")]
    )


@pytest.mark.parametrize(("label", "value"), [
    ("warmup epochs / steps", "20"),
    ("warmup steps or epochs", "20"),
    ("warmup ratio", "20"),
    ("warmup epochs", r"20\%"),
    ("warmup epochs", "20 steps"),
    ("warmup steps", "20 epochs"),
])
def test_no_unique_warmup_unit(label, value):
    lines = [r"\begin{tabular}{ll}", f"{label} & {value}" + r" \\", r"\end{tabular}"]
    assert not extract([Line("paper.tex", i, text) for i, text in enumerate(lines, 1)])


def test_percentage_is_not_an_epoch_count(tmp_path):
    (tmp_path / "config.yaml").write_text("warmup_epochs: 20%\n")
    assert not extract_repo(tmp_path)


@pytest.mark.parametrize(("unit", "other"), [("epochs", "steps"), ("steps", "epochs")])
@pytest.mark.parametrize("flag", [5, 20])
@pytest.mark.parametrize("template", ["Value (in {})", "{}"])
def test_warmup_header_units_per_column(tmp_path, unit, other, flag, template):
    paper, repo, out = (tmp_path / n for n in ("paper.tex", "repo", "out"))
    paper.write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{lll}
Setting & WRONG & RIGHT \\
warmup UNIT & 20 & 5 \\
\end{tabular}
\end{document}
""".replace("WRONG", template.format(other)).replace("RIGHT", template.format(unit)).replace("UNIT", unit))
    repo.mkdir()
    (repo / "run.sh").write_text(f"python train.py --warmup-{unit} {flag}\n")
    status = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    assert status == int(flag != 5)
    row, = json.loads((out / "report.json").read_text())["findings"]
    assert row["key"] == "warmup_" + unit
    assert row["category"] == ("match" if flag == 5 else "conflict")
    assert (row["paper"]["column"], row["paper"]["loc"]) == (template.format(unit), "paper.tex:5")
    assert row["code"][0]["loc"] == "run.sh:1"


@pytest.mark.parametrize(("header", "unit"), [("Value (iterations)", "epochs"), ("Value (epochs)", "steps")])
def test_warmup_header_also_guards_assignments(header, unit):
    rows = [r"\begin{tabular}{ll}", "Setting & " + header + r" \\",
            "Other & warmup_" + unit + r"=20 \\", r"\end{tabular}"]
    assert not extract([Line("paper.tex", i, row) for i, row in enumerate(rows, 1)])
