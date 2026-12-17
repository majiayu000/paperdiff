"""Keep local filenames intact inside Markdown match table citations."""

import json
import os

import pytest

from paperdiff.cli import main


@pytest.mark.skipif(os.name == "nt", reason="Windows filenames cannot contain pipes")
def test_match_table_preserves_local_paths_with_pipes(tmp_path):
    paper = tmp_path / "paper|draft.tex"
    paper.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use a batch size of 32.\n\\end{document}\n"
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "run|baseline.yaml").write_text("batch_size: 32\n")
    out = tmp_path / "out"
    assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    md = (out / "report.md").read_text()
    row, = [line for line in md.splitlines() if line.startswith("| batch_size |")]
    assert r"`paper\|draft.tex:3`" in row
    assert r"`run\|baseline.yaml:1`" in row
    report = json.loads((out / "report.json").read_text())
    assert report["findings"][0]["code"][0]["loc"] == "run|baseline.yaml:1"
