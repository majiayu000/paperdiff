"""Cite Python argument values rather than the line opening a call."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


@pytest.mark.parametrize("pair", ["(\n        .91,\n        .98,\n    )", "[\n        .91,\n        .98,\n    ]"])
def test_multiline_argument_evidence(tmp_path, pair):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use AdamW with a learning rate of 0.001 and a batch size of 4.\n"
        "We use $(\\beta_1, \\beta_2) = (0.9, 0.99)$ and a random seed of 42.\n"
        "\\end{document}\n"
    )
    src = (
        "opt = torch.optim.AdamW(\n"
        "    params,\n"
        "    lr=0.002,\n"
        f"    betas={pair},\n"
        ")\n"
        "torch.manual_seed(\n"
        "    17,\n"
        ")\n"
        "train(\n"
        "    batch_size=8,\n"
        ")\n"
    )
    (repo / "train.py").write_text(src)
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 1
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {"match": 1, "conflict": 5}
    md = (out / "report.md").read_text()
    locs = {"optimizer": 1, "learning_rate": 3, "adam_beta1": 5, "adam_beta2": 6, "seed": 10, "batch_size": 13}
    for finding in report["findings"]:
        setting, = finding["code"]
        line = locs[finding["key"]]
        assert setting["loc"] == f"train.py:{line}"
        assert setting["text"] == src.splitlines()[line - 1].strip()
        assert f"`train.py:{line}`" in md


def test_dynamic_arguments_still_skipped(tmp_path):
    (tmp_path / "train.py").write_text(
        "opt = AdamW(params, lr=schedule(), betas=get_betas())\n"
        "manual_seed(seed)\n"
        "train(batch_size=choose())\n"
    )
    settings = extract_repo(tmp_path)
    assert [(s.key, s.value, s.line) for s in settings] == [("optimizer", "AdamW", 1)]
