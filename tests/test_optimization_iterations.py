"""A fixed optimization run is distinct from a milestone or an ablation."""
import pytest

from paperdiff.align import align
from paperdiff.code import extract_repo
from paperdiff.paper import Line, extract, load_paper


@pytest.mark.parametrize(("count", "expected"), [("25k", 25000), ("300000", 300000)])
def test_optimization_count_keeps_its_source_line(count, expected):
    claims = extract([
        Line("main.tex", 3, "We run"),
        Line("main.tex", 4, f"{count} optimization iterations."),
    ])
    assert [(c.key, c.raw, c.value, c.loc) for c in claims] == [
        ("train_steps", count, expected, "main.tex:4")
    ]


@pytest.mark.parametrize("text", [
    "We run 25k iterations.",
    "We run 25k evaluation iterations.",
    "We run 25k sampling iterations.",
    "We run validation every 25k optimization iterations.",
    "We run warmup for 25k optimization iterations.",
    "We do not run 25k optimization iterations.",
    "We run 25k optimization iterations at inference time.",
    "We run 25k optimization iterations with a batch size of 16 at test time.",
    "At test time: We run 25k optimization iterations.",
    "If needed, we run 25k optimization iterations.",
    "We run 25k optimization iterations per task.",
])
def test_not_a_training_total(text):
    assert not any(c.key == "train_steps" for c in extract([Line("main.tex", 1, text)]))


@pytest.mark.parametrize(("total", "warmup", "result"), [
    (300000, 75000, "match"),
    (300000, 90000, "match"),
    (301000, 75000, "conflict"),
    (100000, 75000, "conflict"),  # equality with the ablation does not assign scope
])
def test_main_and_ablation_are_distinct(tmp_path, total, warmup, result):
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\section{Implementation Details}\n"
        "The schedule changes at 30\\% of training.\n"
        "\\blue{We run 300k optimization iterations with a batch size of 128.\n"
        "The training system is fixed.}\n"
        "For the ablations, we run 100k training steps with a smaller backbone.\n"
        "\\end{document}\n"
    )
    (tmp_path / "config.json").write_text(
        f'{{"training": {{\n"n_iters": {total},\n"warmup_iters": {warmup}, "batch_size": 128}}}}'
    )
    paper = load_paper("latex", tmp_path, "toy")

    def steps():
        return {f.claim.loc: (f.claim.raw, f.category, [s.loc for s in f.candidates])
                for f in align(paper, extract_repo(tmp_path)) if f.key == "train_steps"}

    expected = {
        "main.tex:5": ("300k", result, ["config.json:2"]),
        "main.tex:7": ("100k", "missing_in_code", []),
    }
    assert steps() == expected
    (tmp_path / "ablation.json").write_text('{"n_iters": 100000}')
    expected["main.tex:7"] = ("100k", "match", ["ablation.json:1"])
    assert steps() == expected


@pytest.mark.parametrize("heading", ["Evaluation", "Test-time adaptation", "Inference"])
def test_non_training_heading(heading):
    claims = extract([
        Line("main.tex", 1, f"\\section{{{heading}}}"),
        Line("main.tex", 2, "We run 25k optimization iterations."),
    ])
    assert not any(c.key == "train_steps" for c in claims)


def test_same_line_equal_totals_remain_separate():
    text = "We run 25k optimization iterations. For the ablations, we run 25k training steps."
    claims = extract([Line("main.tex", 1, text)])
    assert [c.step_scope for c in claims if c.key == "train_steps"] == ["main", "ablation"]


@pytest.mark.parametrize("clause", [
    "run 5000 evaluation iterations",
    "run 5000 inference iterations",
    "run 5000 sampling iterations",
    "run 5000 test-time iterations",
    "run 5000 validation steps",
    "run 5000 iterations",
    "run 5000 optimization iterations at inference time",
    "run 5000 training steps per task",
    "run 5000 optimization iterations with a batch size of 16 at test time",
    "do not run 5000 training steps",
    "never run 5000 training steps",
])
def test_ablation_prefix_is_not_training_evidence(clause):
    claims = extract([
        Line("main.tex", 1, "We run 25k optimization iterations."),
        Line("main.tex", 2, f"For the ablations, we {clause}."),
    ])
    assert [(c.raw, c.step_scope) for c in claims if c.key == "train_steps"] == [("25k", "main")]


@pytest.mark.parametrize("budget", [
    "training steps", "optimization iterations", "training iterations",
    "training steps with a compact backbone, with the same training schedule as the main model",
])
def test_explicit_ablation_budget_keeps_scope(budget):
    claims = extract([Line("main.tex", 1, f"For the ablations, we run 5000 {budget}.")])
    assert [(c.raw, c.step_scope) for c in claims if c.key == "train_steps"] == [("5000", "ablation")]


def test_ablation_optimization_under_inference_heading():
    claims = extract([
        Line("main.tex", 1, r"\section{Inference}"),
        Line("main.tex", 2, "For the ablations, we run 5000 optimization iterations."),
    ])
    assert not any(c.key == "train_steps" for c in claims)


def test_ablation_after_test_time_qualifier():
    text = "At test time: For the ablations, we run 5000 optimization iterations."
    assert not any(c.key == "train_steps" for c in extract([Line("main.tex", 1, text)]))
