"""A layer-wise learning rate decay coefficient isn't the depth or the base rate."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.paper import Line, extract


def check(tmp_path, flags, rc, *, default="None", label="layer-wise lr decay"):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
config & ViT-B \\
layers & 12 \\
LABEL & 0.75 \\
weight decay & 0.05 \\
base learning rate & 0.001 \\
\end{tabular}
\end{document}
""".replace("LABEL", label))
    (repo / "train.py").write_text(f"""import argparse
def get_args_parser():
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument('--layer_decay', type=float, default={default})
    p.add_argument('--lr', type=float, default=None)
    p.add_argument('--blr', type=float, default=None, help='base learning rate')
    return p
if __name__ == '__main__':
    args = get_args_parser()
    args = args.parse_args()
""")
    (repo / "run.sh").write_text("".join(
        f"python train.py --depth 12 --weight_decay 0.05 --blr 0.001 {flag}\n" for flag in flags
    ))
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == rc
    findings = json.loads((out / "report.json").read_text())["findings"]
    assert sorted(f["key"] for f in findings) == ["layer_decay", "learning_rate", "num_layers", "weight_decay"]
    assert all(f["category"] == "match" for f in findings if f["key"] != "layer_decay")
    return next(f for f in findings if f["key"] == "layer_decay")


@pytest.mark.parametrize("label", [
    "layer-wise lr decay", r"layer-wise lr decay \cite{a,b}",
    r"Layer-wise learning rate decay \cite{long_reference_2020}",
])
def test_layer_decay_conflict(tmp_path, label):
    row = check(tmp_path, ["--layer_decay 0.65"], 1, label=label)
    assert (row["category"], row["effective"]) == ("conflict", [0.65])
    assert row["paper"]["loc"] == "main.tex:6"
    assert row["paper"]["column"] == "ViT-B"
    assert [c["loc"] for c in row["code"]] == ["run.sh:1"]


def test_layer_decay_override(tmp_path):
    row = check(tmp_path, ["--layer_decay=0.65"], 0, default="0.75")
    assert (row["category"], row["effective"]) == ("ambiguous", [0.65])
    assert [(c["loc"], c["value"]) for c in row["code"]] == [("run.sh:1", 0.65), ("train.py:4", 0.75)]


def test_layer_decay_multiple_commands(tmp_path):
    row = check(tmp_path, ["--layer_decay 0.65", "--layer_decay 0.75"], 0)
    assert row["category"] == "ambiguous"
    assert sorted(row["effective"]) == [0.65, 0.75]


@pytest.mark.parametrize("flags,category", [("--layer-decay 0.75", "match"), ("", "missing_in_code")])
def test_layer_decay_independent(tmp_path, flags, category):
    assert check(tmp_path, [flags], 0)["category"] == category


@pytest.mark.parametrize("label", ["layer-wise lr decay steps", "layer-wise lr decay / weight decay",
                                   "no layer-wise lr decay"])
def test_not_a_coefficient(label):
    rows = [r"\begin{tabular}{ll}", label + r" & 12 \\", r"\end{tabular}"]
    assert not extract([Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
