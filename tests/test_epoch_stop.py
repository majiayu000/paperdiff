"""Fixed training endpoints are distinct from schedule milestones and patience."""
import pytest

from paperdiff.paper import Line, extract


@pytest.mark.parametrize(("text", "expected"), [
    ("We stop training after 8 epochs.", 8),
    ("Training stops after 50 epochs.", 50),
    ("We stopped training after 80 epochs.", 80),
    ("Training is stopped after 12 epochs.", 12),
    ("The learning rate decays after 10 epochs, and training stops after 50 epochs.", 50),
    ("We evaluate every 2 epochs. Training was stopped after 32 epochs.", 32),
])
def test_fixed_endpoint(text, expected):
    claims = extract([Line("train.tex", 3, text)])
    assert [c.value for c in claims if c.key == "epochs"] == [expected]


def test_stop_after_decay_tracks_the_endpoint_line():
    claims = extract([
        Line("train.tex", 1, r"\begin{document}"),
        Line("train.tex", 2, "An initial learning rate of 1e-5 is decayed exponentially after 10 epochs,"),
        Line("train.tex", 3, "and we stop training after"),
        Line("train.tex", 4, "50 epochs."),
    ])
    assert [(c.key, c.value, c.line) for c in claims if c.key in {"epochs", "learning_rate"}] == [
        ("learning_rate", 1e-5, 2), ("epochs", 50, 4),
    ]


@pytest.mark.parametrize("text", [
    "The learning rate decays after 10 epochs.",
    "Warmup ends after 10 epochs.",
    "We evaluate every 10 epochs.",
    "We stop training after 10 epochs without improvement.",
    "We stop training after 10 epochs if validation loss increases.",
    "If validation stalls, we stop training after 10 epochs.",
    "If validation stalls: Training stops after 10 epochs.",
    "With early stopping, training stops after 10 epochs.",
    "We do not stop training after 10 epochs.",
    "We stop training after 10 patience epochs.",
    "Training stops after 10 epochs, unless loss improves.",
    "We stop training after 10 steps.",
    "If loss plateaus, the learning rate decays after 5 epochs, and we stop training after 10 epochs.",
    "Training stops after 10 epochs and resumes after 20 epochs.",
    "Training stops after 10 epochs; otherwise, it continues.",
    "Training stops after 10 epochs; Otherwise, it continues.",
    "If the score stalls; Training is stopped after 10 epochs.",
    "We stopped training after 10 epochs without progress.",
    "Training was not stopped after 10 epochs.",
])
def test_not_a_fixed_epoch_count(text):
    assert not any(c.key in {"epochs", "train_steps"} for c in extract([Line("train.tex", 3, text)]))
