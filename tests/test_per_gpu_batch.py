"""A training batch specified per GPU is not a global batch."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


def check(root, phrase, files):
    paper, repo, out = (root / n for n in ("main.tex", "repo", "out"))
    paper.write_text("\\documentclass{article}\n\\begin{document}\n"
                     "\\section{Implementation Details}\n"
                     f"We train with a {phrase}.\n\\end{{document}}\n")
    repo.mkdir()
    for name, text in files.items():
        (repo / name).write_text(text)
    status = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    report = json.loads((out / "report.json").read_text())
    row, = [f for f in report["findings"] if f["key"] == "batch_size"]
    return status, row


@pytest.mark.parametrize("name,text", [
    ("train.py", "parser.add_argument('--batch_size_per_gpu', type=int, default=51)"),
    ("train.sh", "python train.py --batch-size-per-gpu 51"),
    ("train.json", '{"train": {"batch_size_per_gpu": 51}}'),
])
@pytest.mark.parametrize("phrase,category", [
    ("per-device batch size of 51", "match"),
    ("per-GPU batch size of 64", "conflict"),
    ("batch size of 51 per GPU", "match"),
    ("global batch size of 4080", "ambiguous"),
    ("effective batch size of 51", "ambiguous"),
    ("batch size of 51", "ambiguous"),
])
def test_training_batch(tmp_path, name, text, phrase, category):
    status, row = check(tmp_path, phrase, {name: text})
    assert (row["category"], status) == (category, int(category == "conflict"))
    assert row["paper"]["loc"] == "main.tex:4"
    assert row["effective"] == [51]
    assert [s["loc"] for s in row["code"]] == [name + ":1"]
    if category == "ambiguous":
        assert "per-device" in row["note"]


@pytest.mark.parametrize("size,category", [(51, "match"), (64, "ambiguous"), (32, "conflict")])
def test_command_overrides_default(tmp_path, size, category):
    status, row = check(tmp_path, f"per-device batch size of {size}", {
        "train.py": "parser.add_argument('--batch_size_per_gpu', default=64)",
        "README.md": "    python train.py --batch_size_per_gpu 51\n",
    })
    assert (row["category"], status) == (category, int(category == "conflict"))
    assert row["effective"] == [51]
    assert [s["loc"] for s in row["code"]] == ["README.md:1", "train.py:1"]


@pytest.mark.parametrize("other", ["global_batch_size", "batch_size"])
def test_mixed_units_even_with_one_number(tmp_path, other):
    status, row = check(tmp_path, "per-device batch size of 51", {
        "train.yaml": f"batch_size_per_gpu: 51\n{other}: 51\n",
    })
    assert (row["category"], status, len(row["code"])) == ("ambiguous", 0, 2)


def test_evaluation_is_not_training(tmp_path):
    (tmp_path / "train.sh").write_text("python eval_knn.py --batch_size_per_gpu 51\n")
    (tmp_path / "eval_linear.py").write_text("parser.add_argument('--batch_size_per_gpu', default=51)")
    (tmp_path / "train.yaml").write_text("eval_batch_size_per_gpu: 51\neval:\n  batch_size_per_gpu: 51\n")
    assert not extract_repo(tmp_path)
