import json
import sys

import pytest

from paperdiff.cli import main


def write_spec(tmp_path, metric):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({
        "repo": ".",
        "command": [sys.executable, "-c", "print('score=1 score=2')"],
        "budget": {"timeout_s": 10},
        "targets": [
            {"name": "control", "paper": {"value": 2}, "metric": {"regex": r"score=(\d+)"}},
            {"name": "second", "paper": {"value": 1}, "metric": metric},
        ],
    }))
    return spec


@pytest.mark.parametrize("metric, field", [
    ({"regex": "score=(.)", "pick": "frist"}, "metric.pick"),
    ({"regex": "score=(.)", "pick": None}, "metric.pick"),
    ({"regex": "score=("}, "metric.regex"),
    ({"regex": 17}, "metric.regex"),
])
def test_invalid_selector_in_later_target_stops_before_launch(tmp_path, capsys, metric, field):
    spec = write_spec(tmp_path, metric)
    out = tmp_path / "out"
    assert main(["rerun", str(spec), "--allow-run", "-o", str(out)]) == 2
    message = capsys.readouterr().err
    assert "second" in message and field in message
    assert not out.exists()  # the log would have been opened before spawning the command


@pytest.mark.parametrize("pick, expected", [("first", 1), ("last", 2)])
def test_valid_selectors_preserve_default_and_explicit_picks(tmp_path, pick, expected):
    spec = write_spec(tmp_path, {"regex": r"score=(\d+)", "pick": pick})
    out = tmp_path / "out"
    assert main(["rerun", str(spec), "--allow-run", "-o", str(out)]) == 0
    targets = json.loads((out / "rerun.json").read_text())["targets"]
    assert [t["measured"] for t in targets] == [2, expected]
