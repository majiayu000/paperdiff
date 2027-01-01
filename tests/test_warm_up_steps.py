"""A split warm-up spelling in a config is still a step count."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


PROSE = "We use a warm-up of 4000 steps for alignment."
TABLE = r"""\begin{tabular}{ll}
Warm-up steps & 4000 \\
\end{tabular}"""


def check(tmp_path, text, name, config):
    paper, repo, out = (tmp_path / n for n in ("paper.tex", "repo", "out"))
    paper.write_text("\\documentclass{article}\n\\begin{document}\n" + text + "\n\\end{document}\n")
    repo.mkdir()
    (repo / name).write_text(config)
    status = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    report = json.loads((out / "report.json").read_text())
    row, = [f for f in report["findings"] if f["key"] == "warmup_steps"]
    return status, row


@pytest.mark.parametrize("text", [PROSE, TABLE])
@pytest.mark.parametrize("name", ["train.yaml", "train.json"])
@pytest.mark.parametrize(("value", "category", "status"), [(0, "conflict", 1), (4000, "match", 0)])
def test_split_warmup_config(tmp_path, text, name, value, category, status):
    if name.endswith(".json"):
        config = json.dumps({"model": {"params": {"warm_up_steps": value}}}, indent=2)
        line = 4
    else:
        config = f"model:\n  params:\n    warm_up_steps: {value}\n"
        line = 3
    rc, row = check(tmp_path, text, name, config)
    assert (rc, row["category"], row["effective"]) == (status, category, [value])
    setting, = row["code"]
    assert (setting["name"], setting["source"], setting["loc"], setting["value"]) == (
        "model.params.warm_up_steps", "config", f"{name}:{line}", value,
    )


@pytest.mark.parametrize("lr_steps", [500, 4000])
def test_separate_warmups_are_ambiguous(tmp_path, lr_steps):
    config = f"alignment:\n  warm_up_steps: 0\nscheduler:\n  lr_warmup_steps: {lr_steps}\n"
    rc, row = check(tmp_path, PROSE, "train.yml", config)
    assert (rc, row["category"]) == (0, "ambiguous")
    assert sorted(row["effective"]) == [0, lr_steps]
    assert {s["name"] for s in row["code"]} == {"alignment.warm_up_steps", "scheduler.lr_warmup_steps"}


@pytest.mark.parametrize("value", ["null", "true", "0.25", "10%", "-1", "${steps}"])
def test_no_step_count_inferred(tmp_path, value):
    (tmp_path / "train.yaml").write_text(
        f"warm_up_ratio: 0.1\nwarm_up_epochs: 4\nwarm_up_steps: {value}\n"
    )
    assert not any(s.key == "warmup_steps" for s in extract_repo(tmp_path))
