"""A single grouping pass should serve both the summary and the detail sections."""

from paperdiff.align import CATEGORIES, align
from paperdiff.code import extract_repo
from paperdiff.fetch import RepoSource
from paperdiff.paper import load_paper
from paperdiff.report import TITLES, to_markdown


class CountedFindings(list):
    passes = 0

    def __iter__(self):
        self.passes += 1
        return super().__iter__()


def test_markdown_groups_once_and_preserves_order(tmp_path):
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use a batch size of 32 and a learning rate of 0.001.\n"
        "We train for 20 epochs.\nWe use a dropout rate of 0.1.\n\\end{document}\n"
    )
    (tmp_path / "a.yaml").write_text("batch_size: 32\nlr: 0.002\nseed: 7\n")
    (tmp_path / "b.yaml").write_text("batch_size: 64\n")
    paper = load_paper("latex", tmp_path, "toy")
    repo = RepoSource(tmp_path, None, None)
    findings = CountedFindings(reversed(align(paper, extract_repo(tmp_path))))
    md = to_markdown(paper, repo, findings, "fixture")
    counts = [1, 1, 2, 1, 0]
    for category, count in zip(CATEGORIES, counts):
        assert f"| {category} | {count} |" in md
    assert [line for line in md.splitlines() if line.startswith("## ")] == [
        f"## {TITLES[c]} ({n})" for c, n in zip(CATEGORIES, counts) if n
    ]
    assert md.index("M1. `dropout") < md.index("M2. `epochs")
    assert findings.passes == 1
