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


BODY = "\n".join(CHAIN.splitlines()[1:])
FIRST, SECOND = BODY.splitlines()


def _indented(text, spaces=4):
    return "\n".join(" " * spaces + line for line in text.splitlines())


@pytest.mark.parametrize("source", [
    "if __name__ == '__main__':\n" + _indented(BODY),
    "if enabled:\n" + _indented(BODY),
    "if enabled:\n    pass\nelse:\n" + _indented(BODY),
    "with context():\n" + _indented(BODY),
    "for item in datasets:\n" + _indented(BODY),
    "try:\n" + _indented(BODY) + "\nexcept ValueError:\n    pass",
    "try:\n    pass\nexcept ValueError:\n" + _indented(BODY),
    "try:\n    pass\nfinally:\n" + _indented(BODY),
    "match mode:\n    case 'train':\n" + _indented(BODY, 8),
    "def prepare():\n    if enabled:\n        with context():\n" + _indented(BODY, 12),
])
@pytest.mark.parametrize("ratio", ["81:19", "90:10"])
def test_adjacent_calls_within_one_statement_list(tmp_path, source, ratio):
    rc, finding = report(tmp_path, source, f"We use a {ratio} train/held-out split.")
    assert rc == 0
    assert finding["category"] == "ambiguous"
    assert finding["effective"] == []
    assert "overall training fraction unknown" in (tmp_path / "out/report.md").read_text()
    assert len(finding["code"]) == 2
    assert {c["value"] for c in finding["code"]} == {0.9}


@pytest.mark.parametrize("source", [
    "if enabled:\n" + _indented(FIRST) + "\nelse:\n" + _indented(SECOND),
    "if enabled:\n" + _indented(FIRST) + "\nif enabled:\n" + _indented(SECOND),
    "with context():\n" + _indented(FIRST) + "\n" + SECOND,
    "try:\n" + _indented(FIRST) + "\nexcept ValueError:\n" + _indented(SECOND),
    "match mode:\n    case 'train':\n" + _indented(FIRST, 8)
    + "\n    case 'validate':\n" + _indented(SECOND, 8),
    "if enabled:\n" + _indented(FIRST + "\ntrain = replacement\n" + SECOND),
    "if enabled:\n" + _indented(BODY.replace("train, train_y, test_size", "other, other_y, test_size")),
    "if enabled:\n" + _indented(FIRST + "\ndef other():\n" + _indented(SECOND)),
])
def test_separate_or_interrupted_statement_lists_are_not_linked(tmp_path, source):
    rc, finding = report(tmp_path, source, "We use a 90:10 train/held-out split.")
    assert rc == 0
    assert finding["category"] == "match"
    assert finding["effective"] == [0.9]
