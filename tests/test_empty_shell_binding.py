"""An empty shell assignment clears, rather than preserves, earlier evidence."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


@pytest.mark.parametrize(("assignment", "seed", "category", "status"), [
    ("PREFIX=", 7, "match", 0),
    ("export PREFIX=  # reset", 47, "conflict", 1),
    ("PREFIX=''", 7, "match", 0),
    ("# PREFIX=", 47, "match", 0),
])
def test_reset_prefix_in_launcher(tmp_path, assignment, seed, category, status):
    paper, repo, out = (tmp_path / name for name in ("main.tex", "repo", "out"))
    repo.mkdir()
    paper.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        f"We use a random seed of {seed}.\n"
        "\\end{document}\n"
    )
    (repo / "train.sh").write_text(
        "PREFIX=4\n" + assignment + "\n" + 'python train.py --seed "${PREFIX}7"\n'
    )
    result = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    report = json.loads((out / "report.json").read_text())
    assert (result, report["summary"]) == (status, {category: 1})
    evidence, = report["findings"][0]["code"]
    assert evidence["loc"] == "train.sh:3"
    assert evidence["value"] == (47 if assignment.startswith("#") else 7)


def test_empty_value_is_not_a_number_or_a_retroactive_reset(tmp_path):
    (tmp_path / "train.sh").write_text(
        "SEED=9\n"
        'python train.py --seed "$SEED"\n'
        "SEED=\n"
        'python train.py --seed "$SEED"\n'
        "SEED=11\n"
        'python train.py --seed "$SEED"\n'
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(9, 2), (11, 6)]


@pytest.mark.parametrize(("previous", "expected"), [
    ("python prep.py \\", 47),  # continued command argument, not a standalone assignment
    ("printf %s \\", 47),
    ("# reset next \\", 7),
    ("printf %s \\\\", 7),
    ("PREFIX= echo ok", 7),
])
def test_only_standalone_resets(tmp_path, previous, expected):
    (tmp_path / "run.sh").write_text(
        f"PREFIX=4\n{previous}\n  PREFIX=  # reset?\n"
        'python train.py --seed "${PREFIX}7"\n'
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(expected, 4)]


@pytest.mark.parametrize("prior", ["# no prior value", "PREFIX=4"])
def test_reset_does_not_turn_literal_dollars_into_numbers(tmp_path, prior):
    (tmp_path / "run.sh").write_text(
        f"{prior}\nPREFIX=\n"
        "python train.py --seed '${PREFIX}7' --epochs 20\n"
        "python train.py --seed \\${PREFIX}7\n"
        'python train.py --seed "${PREFIX}7"\n'
        'python train.py --seed ${PREFIX}8\n'
    )
    assert [(s.key, s.value, s.line) for s in extract_repo(tmp_path)] == [
        ("epochs", 20, 3), ("seed", 7, 5), ("seed", 8, 6)
    ]


@pytest.mark.parametrize(("prior", "first"), [("# no prior value", []), ("PREFIX=4", [(47, 2), (47, 5)])])
def test_local_empty_assignment_does_not_clear_later_bindings(tmp_path, prior, first):
    (tmp_path / "run.sh").write_text(
        f"{prior}\n"
        'PREFIX= python train.py --seed "${PREFIX}7"\n'
        "printf %s \\\n"
        "  PREFIX=\n"
        'python train.py --seed "${PREFIX}7"\n'
        "PREFIX=\n"
        'python train.py --seed "${PREFIX}7"\n'
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == first + [(7, 7)]


@pytest.mark.parametrize(("value", "seed"), [("", 7), ("5", 57)])
def test_continued_export_still_assigns(tmp_path, value, seed):
    (tmp_path / "run.sh").write_text(
        "PREFIX=4\n"
        "export \\\n"
        f"  PREFIX={value}\n"
        'python train.py --seed "${PREFIX}7"\n'
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(seed, 4)]
