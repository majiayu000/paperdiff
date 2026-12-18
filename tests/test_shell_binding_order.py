import json
from paperdiff.cli import main


def test_launchers_use_preceding_assignments(tmp_path):
    paper = tmp_path / "paper.tex"
    paper.write_text(r"\documentclass{article}\begin{document}We use a learning rate of 0.001.\end{document}")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "launch.sh").write_text(
        "python train.py --lr $LR\nLR=0.001\npython train.py --lr $LR\n"
        "LR=0.002\npython train.py --lr $LR\n"
    )
    out = tmp_path / "out"
    assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    data = json.loads((out / "report.json").read_text())
    assert sorted(c["value"] for f in data["findings"] for c in f["code"]) == [0.001, 0.002]
