"""Training fraction must use all three explicitly ordered split components."""

import json

import pytest

from paperdiff.cli import main


@pytest.mark.parametrize(("sentence", "expected", "raw"), [
    ("We use an 80:10:10 train/validation/test split.", 0.8, "80:10:10"),
    ("The training, validation, and test split follows 70:20:10.", 0.7, "70:20:10"),
    ("A 90/10 train/validation split is used.", 0.9, "90/10"),
    ("The train/validation/test split is 8/1/1.", 0.8, "8/1/1"),
    ("Train/validation/test split ratio: 80:10:10.", 0.8, "80:10:10"),
    (r"The train/test/validation split is 80\%:10\%:10\%.", 0.8, r"80\%:10\%:10\%"),
])
def test_split_report(tmp_path, sentence, expected, raw):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n" + sentence + "\n\\end{document}\n"
    )
    (repo / "train.yaml").write_text(f"train_fraction: {expected}\n")
    assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    findings = [f for f in report["findings"] if f["key"] == "train_fraction"]
    assert len(findings) == 1
    finding = findings[0]
    assert finding["paper"]["value"] == pytest.approx(expected)
    assert finding["paper"]["raw"] == raw
    assert finding["paper"]["loc"] == "main.tex:3"
    assert report["summary"] == {"match": 1}


@pytest.mark.parametrize("sentence", [
    "The validation/test/train split follows 10:10:80.",
    "The training split ratio is 80:10:10.",
    "The train/validation/test split follows 80:10:5:5.",
    "The train/test/test split follows 80:10:10.",
])
def test_unlabeled_or_inconsistent_multiway_ratios_are_not_binary_claims(sentence):
    from paperdiff.paper import Line, extract

    assert not any(claim.key == "train_fraction" for claim in extract([Line("main.tex", 1, sentence)]))


def test_unrelated_class_ratio_is_not_a_training_share():
    from paperdiff.paper import Line, extract

    claims = extract([Line("main.tex", 1,
        "The train/validation/test split follows 80:10:10 and the class ratio is 3:2:1.")])
    assert [(claim.value, claim.raw) for claim in claims if claim.key == "train_fraction"] == [(0.8, "80:10:10")]


@pytest.mark.parametrize("sentence", [
    "The train/validation/test split ratio is 80:10:10:.",
    "The train/validation/test split is 80:10/10.",
    "An 80:10:10 train/validation/test split follows 70:20:10.",
    "The train/validation/test split is discussed; the class ratio is 3:2:1.",
])
def test_ambiguous_or_malformed_split_is_not_claimed(sentence):
    from paperdiff.paper import Line, extract

    assert not any(claim.key == "train_fraction" for claim in extract([Line("main.tex", 1, sentence)]))
