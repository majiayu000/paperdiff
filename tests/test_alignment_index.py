"""Alignment should index settings once, without changing scope or precedence."""

from unittest.mock import patch

from paperdiff import align
from paperdiff.code import Setting, extract_repo
from paperdiff.paper import Claim, load_paper


def test_unit_normalization_does_not_scale_with_claims(tmp_path):
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\section{MNIST}\nWe use a batch size of 32.\n"
        "\\section{CIFAR}\nWe use a batch size of 64.\n\\end{document}\n"
    )
    (tmp_path / "mnist.yaml").write_text("batch_size: 32\nseed: 7\n")
    (tmp_path / "cifar.yaml").write_text("batch_size: 64\n")
    (tmp_path / "other_cifar.yaml").write_text("batch_size: 128\n")
    paper = load_paper("latex", tmp_path, "toy")
    settings = extract_repo(tmp_path)
    with patch.object(align, "_unit", wraps=align._unit) as unit:
        findings = align.align(paper, settings)
    assert [(f.category, f.scope, f.effective) for f in findings] == [
        ("ambiguous", "CIFAR", [64.0, 128.0]),
        ("missing_in_paper", None, [7.0]),
        ("match", "MNIST", [32.0]),
    ]
    assert unit.call_count <= len(settings)


def test_classify_respects_explicit_units_and_scope_collisions():
    claim = Claim("seed", 7.0, "7", "p.tex:1", "p.tex", 1, "MNIST", "", "text")
    seed = Setting("seed", "seed", 7.0, "config", "shared.yaml", 1, "")
    script = Setting("epochs", "epochs", 20.0, "code_literal", "mnist.py", 1, "")
    other = Setting("epochs", "epochs", 15.0, "config", "MNIST-py", 2, "")
    # Colliding normalized paths still count as code if either is a script.
    for settings in ([script, other, seed], [other, script, seed]):
        scoped = align.classify(claim, settings)
        assert (scoped.category, scoped.scope) == ("missing_in_code", "MNIST")
        assert align.classify(claim, settings, units={}).category == "match"
