"""Skipped repository subtrees should not be scanned."""
import os
from pathlib import Path

from paperdiff.code import extract_repo


def test_repository_walk_prunes_skipped_subtrees(tmp_path, monkeypatch):
    for name in ("b/config.yaml", "a/config.yaml", "a/node_modules/deep/config.yaml",
                 "build/nested/config.yaml", "tests/fixtures/config.yaml"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("lr: 0.01\n")
    (tmp_path / "alias").symlink_to(tmp_path / "a", target_is_directory=True)
    (tmp_path / "linked.yaml").symlink_to(tmp_path / "a/config.yaml")

    scanned = set()
    scan = os.scandir

    def observe(path):
        scanned.add(Path(path))
        return scan(path)

    monkeypatch.setattr(os, "scandir", observe)
    settings = extract_repo(tmp_path)
    assert [(s.file, s.value) for s in settings] == [
        ("a/config.yaml", 0.01), ("b/config.yaml", 0.01),
    ]
    assert scanned == {tmp_path, tmp_path / "a", tmp_path / "b"}
