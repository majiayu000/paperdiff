"""Compare literal training flags, without running a launcher."""

import json

from paperdiff.cli import main
from paperdiff.code import extract_repo


def test_fairseq_flags_in_check(tmp_path):
    paper = tmp_path / "main.tex"
    paper.write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
Batch Size & 256 \\
Warm-up Steps & 40K \\
Weight Decay & 0.01 \\
\end{tabular}
\end{document}
""")
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "out"
    for batch, warmup, expected in [(64, 60000, "conflict"), (256, 40000, "match")]:
        (repo / "run.sh").write_text(
            "# training\nCUDA_VISIBLE_DEVICES=0 fairseq-train \\\n"
            f"  --batch-size {batch} --warmup-updates={warmup} --weight-decay 0.01\n"
        )
        assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
        findings = json.loads((out / "report.json").read_text())["findings"]
        assert {f["key"]: f["category"] for f in findings} == {
            "batch_size": expected, "warmup_steps": expected, "weight_decay": "match",
        }
        assert [c["loc"] for f in findings for c in f["code"]] == ["run.sh:2"] * 3


def test_only_fairseq_in_command_position(tmp_path):
    (tmp_path / "run.sh").write_text(
        "# fairseq-train --seed 1\n"
        "echo /bin/fairseq-train --seed 2\n"
        "Try fairseq-train --seed 3\n"
        "fairseq-train-extra --seed 4\n"
        "other-fairseq-train --seed 5\n"
        "CMD=/bin/fairseq-train --seed 6\n"
        "fairseq-train && echo --seed 7\n"
        "SEED=8 CUDA_VISIBLE_DEVICES=0 /opt/bin/fairseq-train --seed 9 # --seed 10\n"
        "fairseq-train --seed 11\n"
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(9, 8), (11, 9)]


def test_fairseq_in_readme_example(tmp_path):
    (tmp_path / "README.md").write_text(
        "fairseq-train --seed 1\n```sh\n$ ./fairseq-train --seed 2\n```\n"
    )
    assert [(s.value, s.line) for s in extract_repo(tmp_path)] == [(2, 3)]
