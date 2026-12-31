"""Read ordinary shell assignments with trailing comments as launch evidence."""
import json

from paperdiff.cli import main
from paperdiff.code import extract_repo


def test_commented_assignments_override_config(tmp_path):
    paper, repo, out = (tmp_path / name for name in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}"
        "We use a learning rate of 0.001 and a batch size of 32."
        "\\end{document}\n"
    )
    (repo / "train.yaml").write_text("lr: 0.002\nbatch_size: 16\n")
    (repo / "train.sh").write_text(
        "LR=0.001  # selected learning rate\n"
        "export BATCH='32'\t# per-device batch\n"
        'python train.py --lr "$LR" --batch-size "${BATCH}"\n'
    )
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {"match": 2}
    for finding in report["findings"]:
        command, config = finding["code"]
        expected = {"learning_rate": (0.001, 0.002), "batch_size": (32, 16)}[finding["key"]]
        assert (command["value"], config["value"]) == expected
        assert command["loc"] == "train.sh:3"
        assert command["target"] == "train.py"
        assert command["source"] == "command"


def test_shell_comment_binding_controls(tmp_path):
    (tmp_path / "run.sh").write_text(
        "python train.py --seed $SEED\n"
        "SEED=7\n"
        "python train.py --seed $SEED\n"
        "# SEED=99\n"
        "python train.py --seed $SEED\n"
        'SEED="11" # selected seed\n'
        "python train.py --seed $SEED\n"
        "SEED=13#literal\n"
        "python train.py --seed $SEED\n"
        "export SEED=17\n"
        "python train.py --seed $SEED\n"
    )
    actual = [(s.value, s.line, s.target) for s in extract_repo(tmp_path)]
    assert actual == [(7, 3, "train.py"), (7, 5, "train.py"),
                      (11, 7, "train.py"), (17, 11, "train.py")]
