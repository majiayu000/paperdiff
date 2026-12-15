"""Check that a warmup and a full training count keep separate positions."""
import pytest

from paperdiff.paper import Line, extract
from paperdiff.align import classify
from paperdiff.code import extract_repo


@pytest.mark.parametrize(("text", "expected"), [
    ("We warm up for 500 steps, then train for 10000 steps.", {"warmup_steps": 500, "train_steps": 10000}),
    ("We train for 10000 steps with 500 warmup steps.", {"warmup_steps": 500, "train_steps": 10000}),
    ("After a 500-step warmup, we train for 10000 steps.", {"warmup_steps": 500, "train_steps": 10000}),
    ("We train with warmup for 10% of 10000 training steps.", {"train_steps": 10000}),
    ("We warm up before training and train for 10000 steps.", {"train_steps": 10000}),
    ("We linearly warm up the learning rate from 0 to 1e-6 over 500 steps.", {"warmup_steps": 500}),
    ("We train for 10000 steps without warmup.", {"train_steps": 10000}),
])
def test_separate_counts(text, expected, tmp_path):
    (tmp_path / "config.yml").write_text("train_steps: 10000\nwarmup_steps: 500\n")
    settings = extract_repo(tmp_path)
    claims = [c for c in extract([Line("train.tex", 3, text)]) if c.key in {"warmup_steps", "train_steps"}]
    got = [(c.key, c.value, classify(c, settings).category) for c in claims]
    print(text, got)
    assert sorted(got) == sorted((k, v, "match") for k, v in expected.items())


def test_line_tracking():
    got = extract([Line("train.tex", 12, "We warm up for 500 steps,"),
                   Line("train.tex", 13, "then train for 10000 steps.")])
    assert {(c.key, c.loc) for c in got} == {("warmup_steps", "train.tex:12"), ("train_steps", "train.tex:13")}
