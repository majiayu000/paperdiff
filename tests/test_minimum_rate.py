"""A schedule floor is not the initial rate, peak, base or warmup value."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.paper import Line, extract


@pytest.mark.parametrize("label", ["minimum learning rate", "minimum LR", "min_lr"])
@pytest.mark.parametrize("flag,expected", [
    ("--min_lr 1e-6", "match"), ("--min-lr 2e-6", "conflict"),
    ("--warmup_lr 1e-6", "missing_in_code"), ("--base_lr 4e-3", "missing_in_code"),
    ("--min_lr_ratio 1e-6", "missing_in_code"), ("--min_lr -1", "missing_in_code"),
])
def test_cli_floor(tmp_path, label, flag, expected):
    paper, repo, out = (tmp_path / d for d in ("paper", "code", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\section{Training}\n"
        "We train with a learning rate of 4e-3.\n"
        f"The {label} is 1e-6.\n\\end{{document}}\n")
    (repo / "train.sh").write_text(f"python train.py --lr 4e-3 {flag}\n")
    rc = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    assert rc == int(expected == "conflict")
    rows = json.loads((out / "report.json").read_text())["findings"]
    assert sorted((f["key"], f["category"]) for f in rows) == [
        ("learning_rate", "match"), ("min_learning_rate", expected)]
    floor = next(f for f in rows if f["key"] == "min_learning_rate")
    assert floor["paper"]["loc"] == "main.tex:5"
    if expected != "missing_in_code":
        assert [(s["name"], s["loc"]) for s in floor["code"]] == [(flag.split()[0], "train.sh:1")]


def test_unreported_floor(tmp_path):
    paper, repo, out = (tmp_path / d for d in ("paper", "code", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nLearning rate: 4e-3.\n\\end{document}")
    (repo / "train.json").write_text('{"lr": 0.004, "min_lr": 0}')
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 0
    rows = json.loads((out / "report.json").read_text())["findings"]
    assert sorted((f["key"], f["category"]) for f in rows) == [
        ("learning_rate", "match"), ("min_learning_rate", "missing_in_paper")]


def claims(*lines):
    return [(c.key, c.value) for c in extract([Line("main.tex", i, s) for i, s in enumerate(lines, 1)])]


@pytest.mark.parametrize("value", [
    "1e-6 at epoch 5", "1e-6 if enabled", "1e-6 (disabled)", "10%", "1e-6 to 2e-6",
    "-1", "disabled (nominal 1e-6)", "1e-6 or 2e-6", "0.2 times peak LR",
])
def test_not_scalar(value):
    assert not claims(f"The minimum learning rate is {value}.")
    assert not claims(r"\begin{tabular}{ll}", "Minimum LR & " + value, r"\end{tabular}")
    assert not claims(r"\begin{tabular}{ll}", "config & min_lr=" + value, r"\end{tabular}")


@pytest.mark.parametrize("text", [
    "Warmup LR is 1e-6.", "The minimum LR ratio is 0.01.", "No minimum LR is 1e-6.",
    "During warmup the minimum learning rate is 1e-6.", "If enabled: Minimum LR is 1e-6.",
    "Minimum LR decays to 1e-6.", "The minimum learning rate is not set; dropout is 0.2.",
])
def test_not_regular(text):
    assert not [k for k, _ in claims(text) if k.endswith("learning_rate")]


def test_scalar_table_and_assignment():
    assert claims(r"\begin{tabular}{ll}", r"Minimum LR & 0 \\", r"config & min_lr=1e-6 \\",
                  r"\end{tabular}") == [("min_learning_rate", 0), ("min_learning_rate", 1e-6)]


@pytest.mark.parametrize("text", [
    "No minimum   LR is 1e-6.", "Minimum\tLR ratio is 0.01.",
    "Warm    up LR is 1e-6.", "Minimum  learning rate ratio is 0.01.",
    "Minimum- learning rate is disabled (1e-6).",
])
def test_spacing_does_not_reclassify(text):
    assert not [k for k, _ in claims(text) if k.endswith("learning_rate")]


@pytest.mark.parametrize("label", ["minimum   LR", "minimum learning  rate", "min_lr"])
def test_spacing_scalar(label):
    assert claims(f"The {label} is 1e-6.") == [("min_learning_rate", 1e-6)]
