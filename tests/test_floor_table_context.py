"""A literal cell does not establish an absolute, unconditional floor on its own."""
import json
import pytest
from paperdiff.cli import main


@pytest.mark.parametrize("header,row,expected", [
    ("Setting & Value (if enabled)", "Minimum LR & 1e-6", []),
    ("Setting & Fraction of peak LR", "Minimum LR & 0.01", []),
    ("Setting & Ratio to initial LR", "Minimum LR & 0.01", []),
    ("Setting & Relative to peak LR", "Minimum LR & 0.01", []),
    ("Setting & Value", "Minimum LR & 1e-6", [("match", 1e-6)]),
    ("Setting & Value & Ratio to initial LR", "Minimum LR & 1e-6 & 0.01", [("match", 1e-6)]),
    ("Setting & Fraction of peak LR & Value", "Minimum LR & 0.01 & 2e-6", [("conflict", 2e-6)]),
    ("Group & Setting & Value", "If enabled & Minimum LR & 1e-6", []),
    ("Group & Setting & Value", "Ablation only & Minimum LR & 1e-6", []),
    ("Group & Setting & Value", "Main run & Minimum LR & 1e-6", [("match", 1e-6)]),
    ("Setting & Ratio to peak LR", "config & min_lr=0.01", []),
    ("Setting & Value (if enabled)", "config & min_lr=1e-6", []),
    ("Setting & Value", "If enabled & min_lr=1e-6", []),
    ("Setting & Value", "Ablation only & min_lr=1e-6", []),
    ("Setting & Value", "config & min_lr=1e-6", [("match", 1e-6)]),
    ("Setting & Value & Ratio to peak LR", "config & min_lr=1e-6 & min_lr=0.01", [("match", 1e-6)]),
])
def test_floor_context_cli(tmp_path, header, row, expected):
    paper, code, out = (tmp_path / d for d in ("paper", "code", "out"))
    paper.mkdir()
    code.mkdir()
    (paper / "main.tex").write_text(
        r"\documentclass{article}" + "\n" + r"\begin{document}" + "\n"
        "Learning rate is 4e-3.\n" + r"\begin{tabular}{lll}" + "\n"
        + header + r" \\" + "\n" + row + r" \\" + "\n"
        + r"\end{tabular}" + "\n" + r"\end{document}")
    (code / "train.sh").write_text("python train.py --lr 4e-3 --min_lr 1e-6\n")
    rc = main(["check", str(paper), str(code), "-o", str(out), "--fail-on", "conflict"])
    report = json.loads((out / "report.json").read_text())["findings"]
    actual = [(f["category"], f["paper"]["value"]) for f in report
              if f["key"] == "min_learning_rate" and f["paper"]]
    assert rc == int(any(cat == "conflict" for cat, _ in expected))
    assert actual == expected
    assert [(f["category"], f["paper"]["value"]) for f in report if f["key"] == "learning_rate"] == [
        ("match", 4e-3)]
    for f in report:
        if f["key"] == "min_learning_rate" and f["paper"]:
            assert f["paper"]["loc"] == "main.tex:6"
            assert f["code"][0]["loc"] == "train.sh:1"


def test_other_settings_keep_their_columns(tmp_path):
    paper, code, out = (tmp_path / d for d in ("paper", "code", "out"))
    paper.mkdir()
    code.mkdir()
    (paper / "main.tex").write_text(
        r"\documentclass{article}" + "\n" + r"\begin{document}" + "\n"
        + r"\begin{tabular}{lll}" + "\n"
        + r"Setting & Value & Ratio to initial LR \\" + "\n"
        + r"Minimum LR & 1e-6 & 0.01 \\" + "\n"
        + r"Weight decay & 0.05 & \\" + "\n"
        + r"\end{tabular}" + "\n" + r"\end{document}")
    (code / "train.sh").write_text("python train.py --min_lr 1e-6 --weight_decay 0.05\n")
    assert main(["check", str(paper), str(code), "-o", str(out), "--fail-on", "conflict"]) == 0
    rows = json.loads((out / "report.json").read_text())["findings"]
    assert sorted((f["key"], f["category"], f["paper"]["column"]) for f in rows) == [
        ("min_learning_rate", "match", "Value"), ("weight_decay", "match", "Value")]
