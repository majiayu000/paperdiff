"""Markdown must not round a conflict into apparent agreement."""
import json
import sys

import pytest

from paperdiff.cli import main


@pytest.mark.parametrize(("code", "status", "category"), [
    ("0.001000004", 1, "conflict"),
    ("0.0010000015", 0, "match"),  # the relative tolerance still applies
    ("0.0010000010000004", 0, "match"),  # rounded paper extraction and looser comparison stay unchanged
])
def test_report_shows_distinct_learning_rates(tmp_path, code, status, category):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use a learning rate of 0.001000001.\n\\end{document}\n"
    )
    (repo / "config.yaml").write_text(f"lr: {code}\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == status
    finding, = json.loads((out / "report.json").read_text())["findings"]
    assert finding["category"] == category
    assert finding["paper"]["value"] == 0.001000001
    assert finding["effective"] == [float(code)]
    md = (out / "report.md").read_text()
    if status:
        assert "→ 0.001000001 at `main.tex:3`" in md
        assert f"likely effective: {code})" in md
        assert f"  - {code} — config" in md
    else:
        assert f"| {code} (config) |" in md


def test_rerun_shows_close_numbers_with_exact_tolerance(tmp_path):
    # This command is a built-in Python print in a fresh synthetic repo.
    repo = tmp_path / "repo"
    repo.mkdir()
    spec = tmp_path / "spec.json"  # JSON is accepted by the YAML loader.
    paper_value, measured_value = 0.9012345678901234, 0.9012345678901235
    spec.write_text(json.dumps({
        "repo": "repo",
        "command": [sys.executable, "-c", f"print('score={measured_value}')"],
        "budget": {"timeout_s": 5, "gpus": 0},
        "targets": [{
            "name": "score",
            "paper": {"value": paper_value, "source": "main.tex:1"},
            "metric": {"regex": r"score=(\d+\.\d+)"},
            "tolerance": {"abs": 0},
        }],
    }))
    out = tmp_path / "out"
    assert main(["rerun", str(spec), "-o", str(out), "--allow-run"]) == 0
    result = json.loads((out / "rerun.json").read_text())
    assert result["status"] == "finished"
    target, = result["targets"]
    assert (target["verdict"], target["paper"], target["measured"]) == ("differs", paper_value, measured_value)
    assert f"| score | {paper_value} (`main.tex:1`) | {measured_value} |" in (out / "rerun.md").read_text()


def test_fmt_keeps_common_compact_forms():
    from paperdiff.values import fmt

    assert [fmt(v) for v in (20.0, 0.001, 1e-7, 1e15)] == ["20", "0.001", "1e-07", "1e+15"]
