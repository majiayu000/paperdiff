"""A joint parent describes both runs, not a reason to ignore a specific child."""
import json

import pytest
from paperdiff.cli import main

JOINT = "Pretraining and Fine-tuning"


@pytest.mark.parametrize("style", ["section", "column"])
@pytest.mark.parametrize("stage", ["Pretraining", "Fine-tuning"])
@pytest.mark.parametrize("case", ["match", "conflict", "missing"])
def test_specific_child_of_joint_parent(tmp_path, style, stage, case):
    value = 75
    name, other = ("pretraining", "finetuning") if stage == "Pretraining" else ("finetuning", "pretraining")
    body = r"\section{" + JOINT + "}\n"
    if style == "section":
        body += r"\subsection{" + stage + "}\nWe train for 75 epochs.\n"
    else:
        body += "\\begin{tabular}{ll}\nconfig & " + stage + r" \\" + "\nEpochs & 75 " + r"\\" + "\n\\end{tabular}\n"
    files = {other: 1600}
    if case != "missing":
        files[name] = value + int(case == "conflict")
    f = cli(tmp_path, body, files, int(case == "conflict"))
    assert f["category"] == ("missing_in_code" if case == "missing" else case)
    assert f["scope"].endswith(stage)
    assert f["paper"]["loc"] == ("main.tex:5" if style == "section" else "main.tex:6")
    assert [s["loc"] for s in f["code"]] == ([] if case == "missing" else [name + ".json:1"])


@pytest.mark.parametrize("labels", [
    (JOINT, None, None),
    ("Pretraining", "Fine-tuning", None),
    ("Fine-tuning", JOINT, "Pretraining"),
    (JOINT, None, JOINT),
])
def test_ambiguous_joint_or_contradictory_scopes(tmp_path, labels):
    parent, child, column = labels
    body = r"\section{" + parent + "}\n"
    if child:
        body += r"\subsection{" + child + "}\n"
    if column:
        body += "\\begin{tabular}{ll}\nconfig & " + column + r" \\" + "\nEpochs & 75 " + r"\\" + "\n\\end{tabular}\n"
    else:
        body += "We train for 75 epochs.\n"
    f = cli(tmp_path, body, {"pretraining": 1600, "finetuning": 76}, 0)
    assert f["category"] == "ambiguous"
    assert sorted(f["effective"]) == [76, 1600]


def cli(tmp_path, body, files, rc):
    paper, repo, out = (tmp_path / n for n in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n" + body + "\\end{document}\n")
    for name, value in files.items():
        (repo / (name + ".json")).write_text(json.dumps({"epochs": value}))
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == rc
    findings = json.loads((out / "report.json").read_text())["findings"]
    assert len(findings) == 1 and findings[0]["key"] == "epochs"
    return findings[0]
