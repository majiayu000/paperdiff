"""Ordinary calculated integer defaults are static experimental settings."""
import json

from paperdiff.cli import main
from paperdiff.code import extract_repo


def test_floor_division_settings_are_visible_in_cli(tmp_path):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}\n"
        "We use a batch size of 32 and a learning rate of 0.0003.\n"
        "We train for 1000 training steps.\n"
        "\\end{document}\n"
    )
    src = (
        'parser.add_argument("--batch-size", default=130 // 4)\n'
        "train_steps = 10_003 // 10\n"
        "lr = 3 * 10**-4\n"
    )
    (repo / "train.py").write_text(src)
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {"match": 3}
    by_key = {finding["key"]: finding["code"][0] for finding in report["findings"]}
    for key, line, value, source in (
        ("batch_size", 1, 32, "argparse_default"),
        ("train_steps", 2, 1000, "code_literal"),
        ("learning_rate", 3, 0.0003, "code_literal"),
    ):
        setting = by_key[key]
        assert abs(setting["value"] - value) < 1e-12
        assert (setting["loc"], setting["source"], setting["text"]) == (
            f"train.py:{line}", source, src.splitlines()[line - 1]
        )


def test_static_floor_division_uses_python_rounding_and_preserves_controls(tmp_path):
    (tmp_path / "train.py").write_text(
        "batch_size = 131 // 4\n"
        "train_steps = (1000 + 5) // 2\n"
        "seed = -3 // 2\n"
        "max_seq_len = 128 / 4\n"
        "lr = 3 * 10**-4\n"
        "epochs = get_epochs() // 2\n"
    )
    got = [(s.key, s.value, s.line) for s in extract_repo(tmp_path)]
    assert got == [
        ("batch_size", 32, 1),
        ("train_steps", 502, 2),
        ("seed", -2, 3),
        ("max_seq_length", 32, 4),
        ("learning_rate", 3 * 10**-4, 5),
    ]
