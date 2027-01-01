"""Inline layer-decay assignments need the same scalar semantics as rows."""
import pytest

from paperdiff.paper import Line, extract


@pytest.mark.parametrize("assignment", [
    "disabled (layer_decay=0.75)", "layer_decay = 1.0 (no layer decay)",
    "layer_decay=0.75 (not used in main run)", "only in ablation: layer_decay=0.75",
    "layer_decay=0.75 over epochs", "layer_decay=0.65 to 0.85 over epochs",
    "layer_decay=0.75 if enabled", "layer_decay=0.75, 0.9",
])
def test_inline_non_scalar(assignment):
    rows = [r"\begin{tabular}{ll}", r"config & ViT-B \\",
            f"Settings & {assignment}; lr=0.001 " + r"\\", r"\end{tabular}"]
    claims = extract([Line("main.tex", i, row) for i,row in enumerate(rows, 1)])
    assert [(c.key, c.value) for c in claims] == [("learning_rate", 0.001)]


@pytest.mark.parametrize("assignments", [
    "layer_decay=0.75", "layer_decay=0.75 per layer", "layer_decay=0.75 (geometric decay with depth)",
    r"$\mathrm{layer_decay}=0.75$", "lr=0.001; layer_decay=0.75", "lr=0.001, layer_decay=0.75",
    "layer_decay=0.75, lr=0.001",
])
def test_inline_active(assignments):
    rows = [r"\begin{tabular}{ll}", r"config & ViT-B \\", f"Settings & {assignments} " + r"\\",
            r"\end{tabular}"]
    claims = extract([Line("main.tex", i, row) for i,row in enumerate(rows, 1)])
    expected = [("layer_decay", 0.75)]
    if "lr=" in assignments:
        expected.append(("learning_rate", 0.001))
    assert sorted((c.key,c.value) for c in claims) == expected
