"""Static calculated AdamW beta pairs keep value-level evidence."""
import json

from paperdiff.cli import main
from paperdiff.code import extract_repo


def test_calculated_betas_are_visible_in_cli(tmp_path):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use AdamW and $(\\beta_1, \\beta_2) = (0.9, 0.999)$.\n"
        "\\end{document}\n"
    )
    src = (
        "opt = torch.optim.AdamW(\n"
        "    params,\n"
        "    betas=(\n"
        "        1 - 0.1,\n"
        "        1 - 1e-3,\n"
        "    ),\n"
        ")\n"
    )
    (repo / "train.py").write_text(src)
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {"match": 3}
    by_key = {finding["key"]: finding["code"][0] for finding in report["findings"]}
    for key, line, value in (("adam_beta1", 4, 0.9), ("adam_beta2", 5, 0.999)):
        setting = by_key[key]
        assert abs(setting["value"] - value) < 1e-12
        assert (setting["loc"], setting["text"]) == (f"train.py:{line}", src.splitlines()[line - 1].strip())


def test_calculated_beta_pairs_preserve_dynamic_and_literal_controls(tmp_path):
    (tmp_path / "train.py").write_text(
        "first = AdamW(params, betas=[9 / 10, 0.99])\n"
        "second = AdamW(params, betas=(0.8, 0.98))\n"
        "third = AdamW(params, betas=(0.9, choose_beta()))\n"
        "fourth = AdamW(params, betas=get_betas())\n"
    )
    actual = [(s.key, s.value, s.line) for s in extract_repo(tmp_path) if s.key.startswith("adam_beta")]
    assert actual == [
        ("adam_beta1", 0.9, 1), ("adam_beta2", 0.99, 1),
        ("adam_beta1", 0.8, 2), ("adam_beta2", 0.98, 2),
    ]
