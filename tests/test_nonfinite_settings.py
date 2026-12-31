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


@pytest.mark.parametrize(("call", "beta2"), [
    ("AdamW(params, lr=1e309)", []),
    ("AdamW(params, betas=(-1e309, 0.99))", [0.99]),
    ("torch.manual_seed(1e309)", []),
    ("AdamW(params, lr=1e309 - 1e309)", []),
])
def test_explicit_call_keys_skip_nonfinite_values(tmp_path, call, beta2):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use AdamW with a learning rate of 0.001 and a random seed of 42.\n"
        "We use $(\\beta_1, \\beta_2) = (0.9, 0.99)$.\n\\end{document}\n"
    )
    (repo / "train.py").write_text(f"{call}\nAdamW(params, lr=0.002)\ntorch.manual_seed(42)\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 1
    report = json.loads((out / "report.json").read_text())
    json.dumps(report, allow_nan=False)
    by_key = {f["key"]: f for f in report["findings"]}
    assert by_key["optimizer"]["category"] == "match"
    assert by_key["learning_rate"]["category"] == "conflict"
    assert by_key["seed"]["category"] == "match"
    assert by_key["adam_beta1"]["category"] == "missing_in_code"
    assert by_key["adam_beta2"]["effective"] == beta2
    assert [(s["loc"], s["value"]) for s in by_key["learning_rate"]["code"]] == [("train.py:2", 0.002)]
    assert "`train.py:2`" in (out / "report.md").read_text()
