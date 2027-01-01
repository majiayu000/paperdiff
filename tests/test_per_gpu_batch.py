"""A training batch specified per GPU is not a global batch."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


def check(root, phrase, files, *, section="Implementation Details", intro="We train with"):
    paper, repo, out = (root / n for n in ("main.tex", "repo", "out"))
    paper.write_text("\\documentclass{article}\n\\begin{document}\n"
                     f"\\section{{{section}}}\n"
                     f"{intro} a {phrase}.\n\\end{{document}}\n")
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


@pytest.mark.parametrize("intro", ["We never use", "We don't use", "We do not use", "For evaluation, we use"])
@pytest.mark.parametrize("value", [16, 32])
def test_not_an_asserted_training_batch(tmp_path, intro, value):
    status, row = check(tmp_path, f"per-GPU batch size of {value}", {"train.yaml": "batch_size_per_gpu: 16"},
                        intro=intro)
    assert (status, row["category"]) == (0, "ambiguous")


FLAG = "parser.add_argument('--batch_size_per_gpu', default=16)\nargs = parser.parse_args()\n"
PROBE = "encoder.requires_grad_(False)\nhead.train()\nfit(head, args.batch_size_per_gpu)\nloss.backward()\n"


@pytest.mark.parametrize("body", [
    "print('args.batch_size_per_gpu')",
    "if args.evaluate:\n    validate(loader(batch_size=args.batch_size_per_gpu))",
    PROBE,
])
@pytest.mark.parametrize("value", [16, 32])
def test_uncertain_pretraining_default(tmp_path, body, value):
    status, row = check(tmp_path, f"per-GPU batch size of {value}", {"run.py": FLAG + body},
                        section="Checkpoint pretraining")
    assert (status, row["category"]) == (0, "ambiguous")


def test_required_validation_argument_with_command(tmp_path):
    status, row = check(tmp_path, "per-GPU batch size of 32", {
        "start.sh": "python ./run.py --batch-size-per-gpu 16",
        "run.py": FLAG.replace("default=16", "required=True") + "validate(args.batch_size_per_gpu)",
    })
    assert (status, row["category"]) == (0, "ambiguous")


@pytest.mark.parametrize("section,category", [
    ("Implementation Details", "ambiguous"),
    ("Checkpoint pretraining", "conflict"),
    ("Small run", "match"),
    ("Linear probe", "conflict"),
])
def test_command_does_not_override_other_runs(tmp_path, section, category):
    status, row = check(tmp_path, "per-device batch size of 32", {
        "checkpoint.yaml": "batch_size_per_gpu: 8",
        "README.md": "    python ./small.py --batch_size_per_gpu 32",
        "small.py": FLAG + "train(args.batch_size_per_gpu)",
        "eval_linear.py": FLAG + PROBE,
    }, section=section)
    assert (status, row["category"]) == (int(category == "conflict"), category)
