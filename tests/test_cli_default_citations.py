"""Cite the value of multiline CLI defaults, not the opening call."""
import json

from paperdiff.cli import main
from paperdiff.code import extract_repo


def test_multiline_cli_defaults_cite_values(tmp_path):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    src = (
        'parser.add_argument(\n'
        '    "--lr",\n'
        '    default=0.002,\n'
        ')\n'
        'flags.DEFINE_integer(\n'
        '    "batch_size",\n'
        '    8,\n'
        '    "Training batch size",\n'
        ')\n'
        'flags.DEFINE_integer(\n'
        '    "epochs",\n'
        '    default=3,\n'
        '    help="Training epochs",\n'
        ')\n'
        'flags.DEFINE_integer(\n'
        '    name="seed",\n'
        '    default=17,\n'
        '    help="Random seed",\n'
        ')\n'
    )
    (repo / "train.py").write_text(src)
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "We use a learning rate of 0.001 and a batch size of 4.\n"
        "We train for 2 epochs and use a random seed of 42.\n"
        "\\end{document}\n"
    )
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 1
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {"conflict": 4}
    md = (out / "report.md").read_text()
    expected = {"learning_rate": (3, .002, "argparse_default"),
                "batch_size": (7, 8, "flag_default"),
                "epochs": (12, 3, "flag_default"),
                "seed": (17, 17, "flag_default")}
    actual = {}
    for finding in report["findings"]:
        setting, = finding["code"]
        actual[finding["key"]] = (setting["loc"], setting["value"], setting["source"], setting["text"])
    assert actual == {
        key: (f"train.py:{line}", value, source, src.splitlines()[line - 1].strip())
        for key, (line, value, source) in expected.items()
    }
    for line, _, _ in expected.values():
        assert f"`train.py:{line}`" in md


def test_cli_default_citation_controls(tmp_path):
    src = (
        'parser.add_argument("--lr", default=0.002)\n'
        'flags.DEFINE_integer("batch_size", 8, "Training batch size")\n'
        'flags.DEFINE_integer("seed", default=0, help="Seed")\n'
        'parser.add_argument(\n    "--epochs",\n    default=discover(),\n)\n'
        'flags.DEFINE_integer(\n    "seed",\n    default=discover(),\n    help="Seed",\n)\n'
    )
    (tmp_path / "train.py").write_text(src)
    assert [(s.key, s.value, s.line, s.text) for s in extract_repo(tmp_path)] == [
        ("learning_rate", .002, 1, src.splitlines()[0]),
        ("batch_size", 8, 2, src.splitlines()[1]),
        ("seed", 0, 3, src.splitlines()[2]),
    ]
