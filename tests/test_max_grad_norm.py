"""An abbreviated clipping threshold is not an observed gradient statistic."""
import pytest

from paperdiff.paper import Line, extract


def clips(*lines):
    return [(c.raw, c.value, c.loc) for c in extract(lines) if c.key == "grad_clip"]


@pytest.mark.parametrize(("text", "raw"), [
    ("We use a max grad norm of 0.3.", "0.3"),
    ("We also use max grad norm of $1.25$.", "1.25"),
    ("We also use Adam beta2 of 0.999, max grad norm of 0.3 and LoRA dropout of 0.1.", "0.3"),
    ("We use a max gradient norm of 0.3.", "0.3"),
])
def test_clipping_threshold(text, raw):
    assert clips(Line("train.tex", 4, text)) == [(raw, float(raw), "train.tex:4")]


def test_threshold_line_with_model_specific_dropout():
    assert clips(
        Line("train.tex", 4, "We train the model. We also use Adam beta2 of 0.95, max grad norm of"),
        Line("train.tex", 5, "$0.75$ and LoRA dropout of 0.2 for models up to 8B"),
        Line("train.tex", 6, "and 0.1 for 20B and 40B models."),
    ) == [("0.75", 0.75, "train.tex:5")]


@pytest.mark.parametrize("text", [
    "We observe a max grad norm of 0.3.",
    "We do not use a max grad norm of 0.3.",
    "We use a logged max grad norm of 0.3.",
    "We use max grad norm and dropout of 0.3.",
    "We use a max grad norm of 0.3 or 0.5.",
    "We use a max grad norm of -0.3.",
    "We use a max grad norm of 0.3 every 10 steps.",
    "We use a max grad norm of 0.3 per step.",
    "We use a max grad norm of 0.3 at inference.",
    "We use a max grad norm of 0.3 and LoRA dropout of 0.1 during evaluation.",
    "In previous work, we use a max grad norm of 0.3.",
    "They report: We use a max grad norm of 0.3.",
    "For evaluation; We use a max grad norm of 0.3.",
    '"We use a max grad norm of 0.3."',
])
def test_not_a_training_threshold(text):
    assert not clips(Line("train.tex", 4, text))


@pytest.mark.parametrize("section", ["Inference", "Evaluation", "Prior work", "Related Work"])
def test_non_training_context(section):
    assert not clips(Line("train.tex", 1, rf"\section{{{section}}}"),
                     Line("train.tex", 4, "We use a max grad norm of 0.3."))
