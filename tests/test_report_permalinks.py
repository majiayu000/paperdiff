"""A citation's label and JSON location are paths, not URL components."""

import json
from pathlib import Path

import pytest

from paperdiff import cli
from paperdiff.fetch import RepoSource
from paperdiff.report import _llm_markdown

REMOTE = "https://github.com/example/model"
COMMIT = "c" * 40


@pytest.mark.parametrize("size, category", [(32, "match"), (64, "conflict")])
def test_github_links_preserve_the_actual_source_path(tmp_path, monkeypatch, size, category):
    paper = tmp_path / "main.tex"
    paper.write_text("\\documentclass{article}\n\\begin{document}\nWe use a batch size of 32.\n\\end{document}\n")
    repo = tmp_path / "repo"
    path = Path("实验 (A)") / "run #1 50%.yaml"
    (repo / path).parent.mkdir(parents=True)
    (repo / path).write_text(f"train:\n  batch_size: {size}\n")
    monkeypatch.setattr(cli, "resolve_repo", lambda _: RepoSource(repo, REMOTE, COMMIT))

    out = tmp_path / "out"
    assert cli.main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {category: 1}
    assert report["findings"][0]["code"][0]["loc"] == f"{path}:2"
    encoded = "%E5%AE%9E%E9%AA%8C%20%28A%29/run%20%231%2050%25.yaml"
    md = (out / "report.md").read_text()
    label = str(path).replace("\\", "\\\\")
    assert md.count(f"[{label}:2]({REMOTE}/blob/{COMMIT}/{encoded}#L2)") == 1


def test_method_citations_use_the_same_links_without_changing_local_labels(tmp_path):
    # Already-recorded, synthetic report data; no model call.
    stats = dict(model="fixture", chunks=1, calls=0, cache_hits=0, cost_usd=0, proposed=1, kept=1, dropped=0)
    row = dict(summary="Example", reason="Test", confidence="high",
               paper=dict(loc="main.tex:3", quote="batch size of 32"),
               code=dict(loc="config [A] #1.yml:2", quote="batch_size: 64"))
    data = dict(stats=stats, findings=[row])
    local = RepoSource(tmp_path, None, None)
    assert "`config [A] #1.yml:2`" in "\n".join(_llm_markdown(local, data))
    remote = RepoSource(tmp_path, REMOTE, COMMIT)
    expected = rf"[config \[A\] #1.yml:2]({REMOTE}/blob/{COMMIT}/config%20%5BA%5D%20%231.yml#L2)"
    assert "\n".join(_llm_markdown(remote, data)).count(expected) == 1
