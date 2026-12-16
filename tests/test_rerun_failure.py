import json
import sys

from paperdiff.cli import main


def test_nonzero_exit_keeps_measurements_but_marks_every_target_failed(tmp_path, capsys):
    spec = tmp_path / "spec.json"
    out = tmp_path / "out"
    spec.write_text(json.dumps({
        "repo": ".",
        "command": [sys.executable, "-c", "print('score=91'); raise SystemExit(7)"],
        "budget": {"timeout_s": 10},
        "targets": [
            {"name": name, "paper": {"value": expected}, "metric": {"regex": regex}}
            for name, expected, regex in [
                ("same", 91, "score=(\\d+)"),
                ("different", 85, "score=(\\d+)"),
                ("absent", 3, "steps=(\\d+)"),
            ]
        ],
    }))

    assert main(["rerun", str(spec), "--allow-run", "-o", str(out)]) == 0
    result = json.loads((out / "rerun.json").read_text())
    assert (result["status"], result["exit_code"]) == ("failed", 7)
    assert [t["measured"] for t in result["targets"]] == [91, 91, None]
    assert [t["verdict"] for t in result["targets"]] == ["failed"] * 3
    assert capsys.readouterr().out.count("-> failed") == 3
    assert (out / "rerun.md").read_text().count("| failed |") == 3
