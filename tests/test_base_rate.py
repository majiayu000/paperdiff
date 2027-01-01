"""Only align --blr when the launched parser declares its meaning."""
import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo

TRAIN = """import argparse
def get_args_parser():
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument('--lr', type=float, default=None)
    p.add_argument('--other', type=str),
    p.add_argument('--blr', type=float, default=0.001, help='base learning rate')
    return p
if __name__ == '__main__':
    args = get_args_parser()
    args = args.parse_args()
"""
WRAPPER = """import argparse
import train as recipe
def parse_args():
    parent = recipe.get_args_parser()
    p = argparse.ArgumentParser(parents=[parent])
    return p.parse_args()
def main():
    args = parse_args()
if __name__ == '__main__':
    main()
"""


def check(tmp_path, command, label="base learning rate", train=TRAIN, rc=0):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
config & value \\
LABEL & 1e-3 \\
\end{tabular}
\end{document}
""".replace("LABEL", label))
    (repo / "train.py").write_text(train)
    (repo / "wrapper.py").write_text(WRAPPER)
    (repo / "run.sh").write_text(f"python {command}\n")
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == rc
    [row] = json.loads((out / "report.json").read_text())["findings"]
    return row


@pytest.mark.parametrize("launcher", ["-m torch.distributed.launch --nproc_per_node=8 train.py", "wrapper.py"])
def test_shadowed_base_rate(tmp_path, launcher):
    row = check(tmp_path, launcher + " --blr 5e-4")
    assert row["category"] == "ambiguous"
    assert row["effective"] == [0.0005]
    command, default = row["code"]
    assert (command["name"], command["target"], command["loc"]) == ("--blr", launcher.split()[-1], "run.sh:1")
    assert (default["source"], default["value"], default["loc"]) == ("argparse_default", 0.001, "train.py:6")


def test_no_matching_default(tmp_path):
    row = check(tmp_path, "wrapper.py --blr=5e-4", train=TRAIN.replace("default=0.001", "default=None"), rc=1)
    assert row["category"] == "conflict"


@pytest.mark.parametrize("flags", ["--lr 0.001 --blr=5e-4", "--blr 5e-4 --lr=$UNKNOWN", "--blr 0.001 --blr 0.002"])
def test_do_not_substitute_absolute_rate(tmp_path, flags):
    assert check(tmp_path, "train.py " + flags)["category"] == "missing_in_code"


@pytest.mark.parametrize("label", ["absolute learning rate", "learning rate"])
def test_no_alias_for_other_claims(tmp_path, label):
    row = check(tmp_path, "train.py --blr 0.001", label)
    assert row["category"] == "missing_in_code"


@pytest.mark.parametrize("wrapper", [
    WRAPPER.replace("import train", "import unrelated"),
    WRAPPER.replace("def parse_args", "recipe = other\ndef parse_args"),
    WRAPPER.replace("    p =", "    parent = unrelated()\n    p ="),
    WRAPPER.replace("parents=[parent]", "parents=[]"),
    WRAPPER.replace("return p.", "return other."),
    WRAPPER.replace("recipe.get_args_parser", "recipe.other"),
])
def test_unproven_parent(tmp_path, wrapper):
    (tmp_path / "train.py").write_text(TRAIN)
    (tmp_path / "wrapper.py").write_text(wrapper)
    (tmp_path / "run.sh").write_text("python wrapper.py --blr 0.001\n")
    assert not extract_repo(tmp_path)


@pytest.mark.parametrize("help_text", ["not the base learning rate", "background loss ratio"])
def test_help_must_be_affirmative(tmp_path, help_text):
    train = TRAIN.replace("base learning rate", help_text)
    assert check(tmp_path, "train.py --blr 0.001", train=train)["category"] == "missing_in_code"


@pytest.mark.parametrize("script,command", [
    ("", "train.py --lr 0.001"),
    (TRAIN, "predict.py --lr 0.001"),
])
def test_preserve_legacy_rate_without_proven_mixed_command(tmp_path, script, command):
    assert check(tmp_path, command, train=script)["category"] == "match"


@pytest.mark.parametrize("script,command", [
    (TRAIN + "\nget_args_parser = other\n", "train.py --blr 5e-4"),
    (TRAIN + "\nimport fake as argparse\n", "train.py --blr 5e-4"),
    (TRAIN, 'train.py --blr 5e-4 "unterminated'),
])
def test_unproven_parser_or_command(tmp_path, script, command):
    row = check(tmp_path, command, train=script)
    assert row["category"] == "missing_in_code"
    assert row["code"] == []


@pytest.mark.parametrize("flag", ["--lr", "--learning-rate", "--learning_rate"])
@pytest.mark.parametrize("target", ["train.py", "wrapper.py"])
def test_mixed_absolute_rate_aliases(tmp_path, flag, target):
    command = f"{target} --blr 5e-4 {flag}=0.001"
    row = check(tmp_path, command, train=TRAIN.replace("--lr", flag))
    assert row["category"] == "missing_in_code"
    assert row["code"] == []


@pytest.mark.parametrize("binding", ["def other(): pass\nmain = other", "import other as main"])
def test_rebound_wrapper_entry(tmp_path, binding):
    (tmp_path / "train.py").write_text(TRAIN)
    (tmp_path / "wrapper.py").write_text(WRAPPER.replace("if __name__", binding + "\nif __name__"))
    (tmp_path / "run.sh").write_text("python wrapper.py --blr 0.001\n")
    assert not extract_repo(tmp_path)
