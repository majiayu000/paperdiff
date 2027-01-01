"""A Python batch size may describe only one gradient accumulation step."""
import json

import pytest

from paperdiff.cli import main


def check(tmp_path, source, size=12, fail_on="conflict", extra=None):
    paper = tmp_path / "main.tex"
    paper.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        f"We use a batch size of {size}.\n\\end{{document}}\n"
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "train.py").write_text(source)
    if extra:
        (repo / extra[0]).write_text(extra[1])
    out = tmp_path / "out"
    status = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", fail_on])
    finding, = json.loads((out / "report.json").read_text())["findings"]
    return status, finding, (out / "report.md").read_text()


@pytest.mark.parametrize("size", [12, 480, 512])
@pytest.mark.parametrize("source,batch,steps", [
    ("gradient_accumulation_steps = 5 * 8\nbatch_size = 12", 2, 1),
    ("batch_size = 12\ngradient_accumulation_steps = 40", 1, 2),
    ("class Run:\n    batch_size: int = 12\n    gradient_accumulation_steps: int = (\n        40\n    )", 2, 4),
])
def test_accumulation_never_infers_an_effective_batch(tmp_path, source, batch, steps, size):
    status, finding, markdown = check(tmp_path, source, size)
    assert (status, finding["category"]) == (0, "ambiguous")
    assert finding["effective"] == [12]
    assert "effective batch size unknown" in markdown
    assert "likely effective: 12" not in markdown
    setting, = finding["code"]
    assert setting["loc"] == f"train.py:{batch}"
    for evidence in (f"train.py:{batch}", f"train.py:{steps}", "gradient_accumulation_steps", "micro-batch"):
        assert evidence in finding["note"]
        assert evidence in markdown


def test_can_fail_on_ambiguity(tmp_path):
    status, finding, _ = check(tmp_path, "batch_size = 12\ngradient_accumulation_steps = 2", fail_on="ambiguous")
    assert (status, finding["category"]) == (1, "ambiguous")


@pytest.mark.parametrize("rhs", [
    "1", "0", "-3", "1 * 1", "0 * 4", "True * 3", "2.0", "'40'", "devices * 4", "choose()", "2 ** 3",
    "4\ngradient_accumulation_steps = 1", "4\ngradient_accumulation_steps //= 4",
])
def test_requires_clear_literal_accumulation(tmp_path, rhs):
    status, finding, _ = check(tmp_path, f"batch_size = 12\ngradient_accumulation_steps = {rhs}", 512)
    assert (status, finding["category"]) == (1, "conflict")


@pytest.mark.parametrize("source", [
    "global_batch_size = 12\ngradient_accumulation_steps = 4",
    "batch_size = 12\n# gradient_accumulation_steps = 4",
    "batch_size = 12\neval_accumulation_steps = 4",
    "batch_size = 12\ndef train():\n    gradient_accumulation_steps = 4",
    "def a():\n    batch_size: int = 12\ndef b():\n    gradient_accumulation_steps = 4",
    "class A:\n    batch_size = 12\nclass B:\n    gradient_accumulation_steps = 4",
    "batch_size = 12\nif training:\n    gradient_accumulation_steps = 4",
    "train(batch_size=12)\ngradient_accumulation_steps = 4",
])
def test_unrelated_evidence_stays_separate(tmp_path, source):
    status, finding, _ = check(tmp_path, source, extra=("other.py", "gradient_accumulation_steps = 4"))
    assert (status, finding["category"]) == (0, "match")


def test_overridden_literal_does_not_block_config_conflict(tmp_path):
    status, finding, _ = check(tmp_path, "batch_size = 12\ngradient_accumulation_steps = 4",
                               512, extra=("config.yaml", "batch_size: 32"))
    assert (status, finding["category"], finding["effective"]) == (1, "conflict", [32])

@pytest.mark.parametrize("rebind", [
    "gradient_accumulation_steps = other = 1",
    "other = gradient_accumulation_steps = 1",
    "gradient_accumulation_steps, other = (1, 2)",
    "[other, gradient_accumulation_steps] = [2, 1]",
    "other, (gradient_accumulation_steps, extra) = (2, (1, 3))",
    "*other, gradient_accumulation_steps = [2, 3, 1]",
])
def test_complex_target_rebinding_invalidates_accumulation(tmp_path, rebind):
    status, finding, _ = check(tmp_path,
        f"batch_size = 12\ngradient_accumulation_steps = 4\n{rebind}", 512)
    assert (status, finding["category"]) == (1, "conflict")


@pytest.mark.parametrize("binding", [
    "other = x = 1",
    "other, x = (1, 2)",
    "settings.gradient_accumulation_steps, x = (1, 2)",
    "values[gradient_accumulation_steps], x = (1, 2)",
])
def test_unrelated_complex_targets_do_not_invalidate_accumulation(tmp_path, binding):
    status, finding, _ = check(tmp_path,
        f"batch_size = 12\ngradient_accumulation_steps = 4\n{binding}", 512)
    assert (status, finding["category"]) == (0, "ambiguous")
