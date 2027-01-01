"""A pretraining checkpoint and a fine-tuning run need not have the same epoch budget."""

import pytest

from paperdiff.align import align, classify
from paperdiff.code import Setting, extract_repo
from paperdiff.paper import Claim, load_paper


def epochs(file, value, target=None):
    return Setting("epochs", "epochs", float(value), "command" if target else "config", file, 1, "", target=target)


def check(section, *settings, column=None):
    claim = Claim("epochs", 75.0, "75", "p.tex:2", "p.tex", 2, section, "", "text", column=column)
    return classify(claim, list(settings))


def test_both_stages_keep_command_evidence(tmp_path):
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\section{Pre-training}\nWe train for 1600 epochs.\n"
        "\\section{Fine-tuning}\nWe train for 75 epochs.\n\\end{document}\n"
    )
    (tmp_path / "pretrain.sh").write_text("python train.py --epochs 1601\n")
    (tmp_path / "finetune.sh").write_text("python train.py --resume pretraining/checkpoint-1599 --epochs 75\n")
    findings = align(load_paper("latex", tmp_path, "toy"), extract_repo(tmp_path))
    assert [(f.category, f.scope, f.claim.loc, [s.loc for s in f.candidates]) for f in findings] == [
        ("conflict", "Pre-training", "main.tex:4", ["pretrain.sh:1"]),
        ("match", "Fine-tuning", "main.tex:6", ["finetune.sh:1"]),
    ]


@pytest.mark.parametrize("value", [75, 1600])
@pytest.mark.parametrize(("section", "file", "target"), [
    ("Pre-training", "pretraining/finetune.sh", "run_class_finetuning.py"),
    ("Fine-tuning", "run.sh", "finetuning/run_mae_pretraining.py"),
    ("Pretraining", "fine_tune.json", None),
    ("Fine tuning", "PRE-TRAIN.yml", None),
    ("Fine-tuning", "pretrain.sh", "finetune.py"),
    ("Pre-training", "pretrain_and_finetune.json", None),
])
def test_no_unambiguous_setting_for_this_stage(section, file, target, value):
    result = check(section, epochs(file, value, target))
    assert result.category == "missing_in_code"
    assert result.candidates == []


@pytest.mark.parametrize("other", ["pretraining/train.json", "notpretraining.json", "pretrained.json",
                                   "pretraining2.json", "train.json"])
def test_neutral_names_are_not_positive_stage_evidence(other):
    neutral = epochs(other, 76)
    assert check("Pre-training", neutral).category == "conflict"
    result = check("Pre-training", neutral, epochs("pretrain.yaml", 75))
    assert result.category == "match"
    assert result.candidates == [epochs("pretrain.yaml", 75)]


@pytest.mark.parametrize("section", ["Training", "Pre-training and fine-tuning"])
def test_no_unique_phase_keeps_ambiguity(section):
    assert check(section, epochs("pretraining.json", 75), epochs("finetune.json", 80)).category == "ambiguous"


def test_dataset_and_stage_both_matter():
    fine = epochs("mnist/finetune.json", 75)
    pre = epochs("mnist/pretrain.json", 80)
    other = epochs("cifar/finetune.json", 76)
    assert check("MNIST", fine, pre, other, column="Fine-tuning").candidates == [fine]
    assert check("MNIST > Fine-tuning", pre, other).category == "missing_in_code"
    assert check("MNIST > Fine-tuning", fine, epochs("mnist/finetune_b.json", 76)).category == "ambiguous"
