"""A local Git commit is reportable even without an origin URL."""

import json
import subprocess

from paperdiff.cli import main
from paperdiff.fetch import resolve_repo

from fixtures import paper_dir, repo_dir  # noqa: F401


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def make_local_commit(repo):
    git(repo, "init", "--quiet")
    git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "-m", "fixture")
    return git(repo, "rev-parse", "HEAD")


def test_report_retains_local_head_without_origin(paper_dir, repo_dir, tmp_path):
    commit = make_local_commit(repo_dir)
    output = tmp_path / "out"
    assert main(["check", str(paper_dir), str(repo_dir), "-o", str(output)]) == 0
    identity = json.loads((output / "report.json").read_text())["repo"]
    assert identity["url"] is None
    assert identity["commit"] == commit


def test_resolve_local_head_with_origin(repo_dir):
    commit = make_local_commit(repo_dir)
    git(repo_dir, "remote", "add", "origin", "git@github.com:example/paper.git")
    source = resolve_repo(str(repo_dir))
    assert (source.url, source.commit) == ("https://github.com/example/paper", commit)


def test_resolve_local_directory_without_git(tmp_path):
    source = resolve_repo(str(tmp_path))
    assert (source.url, source.commit) == (None, None)
