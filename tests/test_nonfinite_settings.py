"""Non-finite code values do not count as comparable settings."""

import json

import pytest

from paperdiff.cli import main


@pytest.mark.parametrize(("file", "text"), [
    ("train.json", '{"batch_size": 1e309}\n'),
    ("train.py", "batch_size = -1e309\n"),
    ("train.yaml", "batch_size: NaN\n"),
])
def test_nonfinite_settings_do_not_break_the_static_report(tmp_path, file, text):
    assert_check(tmp_path, file, text, "missing_in_code")


def test_finite_setting_still_matches_and_is_cited(tmp_path):
    finding = assert_check(tmp_path, "train.json", '{"batch_size": 32}\n', "match")
    assert [(setting["loc"], setting["value"]) for setting in finding["code"]] == [
        ("train.json:1", 32)
    ]


def assert_check(tmp_path, file, text, category):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nWe use a batch size of 32.\n\\end{document}\n"
    )
    (repo / file).write_text(text)
    assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    assert (out / "report.md").is_file()
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {category: 1}
    finding, = report["findings"]
    if category == "missing_in_code":
        assert finding["code"] == []
    return finding
