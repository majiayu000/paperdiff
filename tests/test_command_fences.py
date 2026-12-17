"""Read launch settings from README examples without running them."""

import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


@pytest.mark.parametrize("opening, closing", [("~~~sh", "~~~~"), ("  ~~~~ bash", " ~~~~  "), ("```bash", "```")])
def test_readme_command_overrides_config(tmp_path, opening, closing):
    paper = tmp_path / "main.tex"
    paper.write_text("\\documentclass{article}\n\\begin{document}\nWe use a batch size of 32.\n\\end{document}\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "train.yaml").write_text("batch_size: 16\n")
    (repo / "README.md").write_text(
        f"{opening}\npython train.py \\\n  --batch-size 32\n{closing}\nNot a command: python train.py --batch-size 8\n"
    )
    out = tmp_path / "out"
    assert main(["check", str(paper), str(repo), "--fail-on", "conflict", "-o", str(out)]) == 0
    [finding] = json.loads((out / "report.json").read_text())["findings"]
    assert finding["category"] == "match"
    assert [(c["loc"], c["value"]) for c in finding["code"]] == [("README.md:2", 32), ("train.yaml:1", 16)]


@pytest.mark.parametrize("fence, inside", [
    ("````", "```"), ("````", "~~~~"), ("````", "````not-a-close"),
    ("~~~~", "~~~"), ("~~~~", "```"), ("~~~~", "~~~~not-a-close"),
])
def test_only_a_matching_fence_can_end_an_example(tmp_path, fence, inside):
    (tmp_path / "README.md").write_text(
        f"{fence}sh\n{inside}\npython train.py --seed 7\n{fence}\nExample: python train.py --seed 42\n"
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(7, 3)]


def test_indented_code_and_shell_commands_still_work(tmp_path):
    (tmp_path / "README.md").write_text("    python train.py --seed 1\n")
    (tmp_path / "run.sh").write_text("python train.py --seed 2\n")
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(1, 1), (2, 1)]


def test_inline_backticks_do_not_start_an_example(tmp_path):
    (tmp_path / "README.md").write_text("```inline```\nExample: python train.py --seed 7\n")
    assert extract_repo(tmp_path) == []
