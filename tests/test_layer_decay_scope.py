"""Only active layer decay coefficients describe fixed run settings."""
import pytest

from paperdiff.paper import Line, extract


@pytest.mark.parametrize("excluded", [
    "disabled (nominal 0.75)", "1.0 (no layer decay)", "0.75 (not used in main run)",
    "only in ablation: 0.75", "0.75 (ablation only)", r"\textbf{OFF} (0.75)",
    "linearly decays to 0.75 over epochs", "from 0.65 to 0.85 over epochs",
    "0.75 after warmup", "0.75 per training step", "cosine schedule to 0.75",
    "nominal 0.75", "0.75 if enabled", "0.75 → 0.9",
])
def test_exclude_only_non_active_or_temporal_cell(excluded):
    rows = [r"\begin{tabular}{lll}", r"config & A & B \\",
            f"layer-wise lr decay & {excluded} & 0.75 per layer " + r"\\",
            r"weight decay & 0.05 & 0.04 \\", r"\end{tabular}"]
    claims = extract([Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
    assert [(c.key, c.value, c.column) for c in claims] == [
        ("layer_decay", 0.75, "B"), ("weight_decay", 0.05, "A"), ("weight_decay", 0.04, "B"),
    ]


@pytest.mark.parametrize("cell", [
    "0.75", "factor = 0.75", "0.75 (geometric decay with depth)",
    "0.75 across layers", r"\textbf{0.75}", "0.75 (layer-wise schedule)",
])
def test_active_depth_coefficient(cell):
    rows = [r"\begin{tabular}{ll}", r"config & B \\", "layer-wise lr decay & " + cell + r" \\", r"\end{tabular}"]
    claims = extract([Line("table.tex", i, row) for i, row in enumerate(rows, 1)])
    assert [(c.key, c.value) for c in claims] == [("layer_decay", 0.75)]
