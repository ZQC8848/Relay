"""A Liaison without a mounted checkout clones the team repository from a bundle."""
import subprocess

from relay_liaison.retrieval.repo import Repo
from relay_liaison.state.repo_bundle import fetch


def test_a_bundle_becomes_a_repository_the_liaison_can_read(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(src), "-c", "user.name=Kai", "-c", "user.email=kai@example.test", "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (src / "a.txt").write_text("one\n")
    git("add", "."), git("commit", "-q", "-m", "train: raise SH degree to 3")
    bundle = tmp_path / "team.bundle"
    git("bundle", "create", str(bundle), "--all")

    repo = fetch(f"file://{bundle}", tmp_path / "clone")
    assert [c["subject"] for c in Repo(repo).commits(author="Kai")] == ["train: raise SH degree to 3"]
    assert fetch(f"file://{tmp_path / 'missing.bundle'}", tmp_path / "other") is None
