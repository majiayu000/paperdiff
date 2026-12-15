"""A zero seed should be compared, not silently disappear like a zero batch size."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.paper import Line, extract


@pytest.mark.parametrize(("value", "category", "status"), [(0, "match", 0), (7, "conflict", 1)])
def test_zero_seed_reaches_fail_on(tmp_path, value, category, status):
    paper, repo, out = (tmp_path / name for name in ("article", "source", "reports"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nWe use a random seed of 0.\n\\end{document}\n"
    )
    (repo / "config.yml").write_text(f"seed: {value}\n")
    result = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    data = json.loads((out / "report.json").read_text())
    print("seed", value, "status", result, "categories", data["summary"])
    assert (result, data["summary"]) == (status, {category: 1})
    finding, = data["findings"]
    assert finding["paper"]["value"] == 0 and finding["paper"]["loc"] == "main.tex:3"
    assert finding["code"][0]["value"] == value


@pytest.mark.parametrize(("text", "expected"), [
    ("We use seed (0).", [0]),
    ("We use seed = 0.", [0]),
    ("We use a seed of 10.", [10]),
    ("We use a seed of -1.", []),
    ("We use a seed of −1.", []),
    ("We use seed = 0.1.", []),
    ("We use seed = 0%.", []),
    ("We use a batch size of 0.", []),
])
def test_zero_is_not_a_general_count(text, expected):
    assert [c.value for c in extract([Line("input.tex", 1, text)])] == expected
