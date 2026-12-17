"""A UTF-8 signature must not make ordinary static settings disappear."""

import codecs
import io
import json
from pathlib import Path

import pytest

from paperdiff.cli import main
from paperdiff.code import extract_repo


@pytest.mark.parametrize(("name", "source", "evidence"), [
    ("train.py", 'batch_size = 64\n', "batch_size = 64"),
    ("train.json", '{"batch_size": 64}\n', '{"batch_size": 64}'),
])
def test_signature_preserves_cli_conflict_and_source(tmp_path, name, source, evidence):
    paper, repo, out = (tmp_path / n for n in ("paper", "repo", "out"))
    paper.mkdir()
    repo.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nWe use a batch size of 32.\n\\end{document}\n"
    )
    config = repo / name
    reports = []
    for prefix in (b"", codecs.BOM_UTF8):
        config.write_bytes(prefix + source.encode("utf-8"))
        assert main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"]) == 1
        report = json.loads((out / "report.json").read_text())
        assert report["summary"] == {"conflict": 1}
        finding, = report["findings"]
        setting, = finding["code"]
        assert (setting["loc"], setting["text"], setting["value"]) == (f"{name}:1", evidence, 64)
        assert evidence in (out / "report.md").read_text()
        reports.append(finding)
    assert reports[0] == reports[1]


def test_only_the_leading_signature_is_consumed(tmp_path):
    config = tmp_path / "config.json"
    config.write_bytes(codecs.BOM_UTF8 * 2 + b'{"batch_size": 64}')
    assert extract_repo(tmp_path) == []
    line = '"batch_size": 64, "note": "\ufeff"'
    config.write_bytes(codecs.BOM_UTF8 + ("{\n  " + line + "\n}").encode("utf-8"))
    setting, = extract_repo(tmp_path)
    assert (setting.line, setting.text) == (2, line)


@pytest.mark.parametrize(("name", "source"), [
    ("train.py", "batch_size = 64 # café €"),
    ("train.json", '{"batch_size": 64, "note": "café €"}'),
])
def test_unsigned_input_preserves_default_text_decoder(tmp_path, monkeypatch, name, source):
    config = tmp_path / name
    open_path = Path.open
    text_wrapper = io.TextIOWrapper

    def cp1252_open(path, mode="r", buffering=-1, encoding=None, errors=None, newline=None):
        if path == config and "b" not in mode and encoding in (None, "locale"):
            encoding = "cp1252"
        return open_path(path, mode, buffering, encoding, errors, newline)

    def cp1252_wrapper(raw, encoding=None, errors=None, newline=None):
        if raw.name == str(config) and encoding in (None, "locale"):
            encoding = "cp1252"
        return text_wrapper(raw, encoding, errors, newline)

    # Simulate Python's platform default for this input alone, including if
    # the surrounding test run is itself using Python's UTF-8 mode.
    monkeypatch.setattr(Path, "open", cp1252_open)
    monkeypatch.setattr(io, "TextIOWrapper", cp1252_wrapper)
    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: encoding or "locale")

    config.write_bytes((source + "\r\n").encode("cp1252"))
    unsigned, = extract_repo(tmp_path)
    assert unsigned.text == source
    config.write_bytes(codecs.BOM_UTF8 + (source + "\r\n").encode("utf-8"))
    signed, = extract_repo(tmp_path)
    assert signed == unsigned
