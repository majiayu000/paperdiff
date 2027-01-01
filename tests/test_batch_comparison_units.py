"""Compare batch values only when known units are compatible."""
import json

import pytest

from paperdiff.cli import main


@pytest.mark.parametrize("per_gpu,accum", [(64, 1), (32, 1), (32, 2), (4096, 1)])
def test_per_gpu_recipe_is_not_a_global_comparison(tmp_path, per_gpu, accum):
    paper = tmp_path / "paper.tex"
    paper.write_text(r"""\documentclass{article}
\begin{document}
\begin{tabular}{ll}
config & value \\
batch size & 4096 \\
\end{tabular}
\end{document}
""")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "recipe.sh").write_text(
        f"python submitit_pretrain.py --nodes 8 --batch_size {per_gpu} --accum_iter {accum}\n"
    )
    (repo / "main_pretrain.py").write_text(
        "parser.add_argument('--batch_size', default=64, type=int,\n"
        "                    help='Batch size per GPU (effective batch size is batch_size * accum_iter * # gpus')\n"
    )
    out = tmp_path / "out"
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 0
    finding = next(f for f in json.loads((out / "report.json").read_text())["findings"] if f["key"] == "batch_size")
    assert finding["category"] == "ambiguous"
    assert finding["effective"] == [per_gpu]
    assert [s["loc"] for s in finding["code"]] == ["recipe.sh:1", "main_pretrain.py:1"]
    assert "main_pretrain.py:2" in finding["note"]


@pytest.mark.parametrize("paper_label,code_name,value,category", [
    ("global batch size", "global_batch_size", 4096, "match"),
    ("global batch size", "global_batch_size", 2048, "conflict"),
    ("global batch size", "per_device_train_batch_size", 4096, "ambiguous"),
    ("global batch size", "batch_size", 4096, "ambiguous"),
    ("per-device batch size", "per_device_train_batch_size", 4096, "match"),
    ("per-device batch size", "per_device_train_batch_size", 2048, "conflict"),
    ("batch size", "per_device_train_batch_size", 4096, "ambiguous"),
    ("batch size", "global_batch_size", 4096, "match"),
    ("batch size", "global_batch_size", 2048, "conflict"),
    ("batch size", "batch_size", 2048, "conflict"),
])
def test_batch_unit_controls(tmp_path, paper_label, code_name, value, category):
    paper = tmp_path / "paper.tex"
    paper.write_text("\\documentclass{article}\n\\begin{document}\n"
                     f"We use a {paper_label} of 4096.\n\\end{{document}}\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "train.yaml").write_text(f"{code_name}: {value}\n")
    out = tmp_path / "out"
    assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == (category == "conflict")
    [finding] = json.loads((out / "report.json").read_text())["findings"]
    assert finding["category"] == category
    assert finding["effective"] == [value]
