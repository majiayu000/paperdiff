"""Static reports follow effective YAML merge keys without executing a trainer."""

import json

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


@pytest.mark.parametrize(
    ("settings", "line_by_key"),
    [
        # An explicit setting wins regardless of whether it is before or after the merge.
        (
            "train:\n  batch_size: 32\n  <<:\n    lr: 0.003\n    batch_size: 128\n  lr: 0.001\n",
            {"learning_rate": 6, "batch_size": 2},
        ),
        # In a merge sequence, earlier mappings have precedence. A value present
        # only in a later mapping still contributes to the effective configuration.
        (
            "train:\n  <<:\n    - lr: 0.001\n    - lr: 0.003\n      batch_size: 32\n",
            {"learning_rate": 3, "batch_size": 5},
        ),
    ],
)
def test_cli_reads_the_effective_yaml_merge_and_cites_its_value(tmp_path, settings, line_by_key):
    paper = tmp_path / "paper"
    paper.mkdir()
    (paper / "main.tex").write_text(
        r"\documentclass{article}" "\n" r"\begin{document}" "\n"
        "We use a learning rate of 0.001 and a batch size of 32.\n"
        r"\end{document}" "\n"
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "train.yaml").write_text(settings)
    out = tmp_path / "out"

    assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["summary"] == {"match": 2}
    assert {entry["key"]: entry["code"][0]["loc"] for entry in report["findings"]} == {
        key: f"train.yaml:{line}" for key, line in line_by_key.items()
    }
    assert all(len(entry["code"]) == 1 and "<<" not in entry["code"][0]["name"]
               for entry in report["findings"])


def test_yaml_alias_is_scoped_and_local_nested_mapping_replaces_inherited_mapping(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "base: &base\n  optimizer:\n    lr: 0.001\n"
        "inherited:\n  <<: *base\n"
        "overridden:\n  <<: *base\n  optimizer:\n    lr: 0.003\n"
    )

    settings = [setting for setting in extract_repo(tmp_path) if setting.key == "learning_rate"]

    assert [(p.name, p.value, p.line) for p in settings] == [
        ("base.optimizer.lr", 0.001, 3),
        ("inherited.optimizer.lr", 0.001, 3),
        ("overridden.optimizer.lr", 0.003, 9),
    ]


def test_non_yaml_config_does_not_block_other_settings(tmp_path):
    (tmp_path / "broken.yaml").write_bytes(b"batch_size: \x00")
    (tmp_path / "working.yaml").write_text("batch_size: 32\n")

    assert [(s.loc, s.value) for s in extract_repo(tmp_path)] == [("working.yaml:1", 32.0)]
