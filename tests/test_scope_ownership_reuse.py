"""Repeated claims from the same section/column need only one ownership scan."""

from unittest.mock import patch

from paperdiff import align
from paperdiff.code import Setting
from paperdiff.paper import Claim, Paper


def test_ownership_scope_scan_once_per_section_and_column():
    claims = [
        Claim(key, value, str(value), f"p.tex:{i}", "p.tex", i,
              section, "", "table", values=[value], column=column)
        for i, (section, column, key, value) in enumerate([
            ("CIFAR", "Tiny", "seed", 1.0),
            ("CIFAR", "Large", "seed", 2.0),
            ("CIFAR", "Tiny", "batch_size", 32.0),
            ("CIFAR", "Large", "batch_size", 64.0),
            ("MNIST", None, "seed", 3.0),
            ("MNIST", None, "batch_size", 128.0),
        ] * 20, 1)
    ]
    paper = Paper("toy", "latex", claims, None, "", "Toy")
    settings = [
        Setting(key, key, value, "config", file, 1, "")
        for key, value, file in [
            ("seed", 1.0, "cifar_tiny.py"),
            ("seed", 2.0, "cifar_large.py"),
            ("seed", 3.0, "mnist.py"),
            ("batch_size", 32.0, "cifar_tiny.py"),
            ("batch_size", 64.0, "cifar_large.py"),
            ("batch_size", 128.0, "mnist.py"),
        ]
    ]
    with patch.object(align, "_scope_units", wraps=align._scope_units) as scope:
        findings = align.align(paper, settings)
    assert len(findings) == len(claims)
    assert all(f.category == "match" for f in findings)
    assert all(f.effective == [f.claim.value] for f in findings)
    # Classification still considers the key-specific candidate units for
    # every claim. Ownership has no key-specific candidates, and is shared.
    ownership_calls = [c for c in scope.call_args_list
                       if len(c.args) == 2 and "cand_units" not in c.kwargs]
    assert len(ownership_calls) == 3
