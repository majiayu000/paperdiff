"""Static linked split fractions are local, not overall training shares."""
import json

import pytest

from paperdiff.cli import main


CHAIN = """from sklearn.model_selection import train_test_split
train, test, train_y, test_y = train_test_split(samples, labels, test_size=0.1)
train_samples, val_samples, _, _ = train_test_split(train, train_y, test_size=0.1)
"""


def report(tmp_path, source, sentence, config=None):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n" + sentence + "\n\\end{document}\n"
    )
    (repo / "preprocess.py").write_text(source)
    if config is not None:
        (repo / "train.yaml").write_text(config)
    rc = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    findings = json.loads((out / "report.json").read_text())["findings"]
    return rc, next(f for f in findings if f["key"] == "train_fraction")


@pytest.mark.parametrize("ratio", ["81:19", "90:10", "81:9:10", "90:5:5"])
def test_linked_split_is_ambiguous(tmp_path, ratio):
    label = "train/validation/test" if ratio.count(":") == 2 else "train/held-out"
    rc, finding = report(tmp_path, CHAIN, f"We use a {ratio} {label} split.")
    assert rc == 0
    assert finding["category"] == "ambiguous"
    assert "local" in finding["note"]
    assert finding["effective"] == []
    assert "overall training fraction unknown" in (tmp_path / "out/report.md").read_text()
    assert {c["loc"] for c in finding["code"]} == {"preprocess.py:2", "preprocess.py:3"}


@pytest.mark.parametrize("source", [
    CHAIN.splitlines()[1] + "\n",
    CHAIN.replace("train, train_y, test_size", "other, other_y, test_size"),
    CHAIN.replace("train, train_y, test_size", "other, train_y, test_size"),
    CHAIN.replace("train, test, train_y, test_y", "train, train, train_y, test_y"),
    CHAIN.replace("train, train_y, test_size", "train_y, train, test_size"),
    CHAIN.replace("train_samples, val_samples, _, _ =",
                  "train = replacement\ntrain_samples, val_samples, _, _ ="),
    CHAIN.replace("train_samples, val_samples, _, _ =",
                  "def other():\n    train_samples, val_samples, _, _ ="),
    CHAIN.replace("train_test_split(train, train_y", "other_split(train, train_y"),
])
def test_independent_or_unproven_links_remain_unchanged(tmp_path, source):
    rc, finding = report(tmp_path, source, "We use a 90:10 train/held-out split.")
    assert rc == 0
    assert finding["category"] == "match"


def test_explicit_global_config_retains_precedence(tmp_path):
    rc, finding = report(tmp_path, CHAIN, "We use an 81:19 train/held-out split.",
                         config="train_fraction: 0.81\n")
    assert rc == 0
    assert finding["category"] == "match"


@pytest.mark.parametrize("source", [
    "def prepare():\n" + "\n".join("    " + line for line in CHAIN.splitlines()[1:]),
    CHAIN.replace(
        "train, train_y, test_size=0.1", "train, train_y, test_size=args.val"),
    CHAIN.replace(
        "train, train_y, test_size=0.1", "train, train_y, test_size=0.2"),
])
def test_linked_context_preserves_uncertainty(tmp_path, source):
    rc, finding = report(tmp_path, source, "We use a 81:19 train/held-out split.")
    assert rc == 0
    assert finding["category"] == "ambiguous"
    assert finding["effective"] == []
