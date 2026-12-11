import subprocess
from pathlib import Path

import pytest

from aipolicy import config, trailers
from aipolicy.detect import Commit


def make_commit(message, author="Dev <dev@example.com>", committer="", login="", sha="0123456789abcdef"):
    return Commit(sha, trailers.parse(message), author, committer or author, login)


@pytest.fixture
def nixpkgs():
    return config.load(preset="nixpkgs")


@pytest.fixture
def llvm():
    return config.load(preset="llvm")


@pytest.fixture
def generic():
    return config.load(preset="generic")


@pytest.fixture
def repo(tmp_path: Path):
    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True).stdout

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Dev")
    git("config", "user.email", "dev@example.com")
    git("config", "commit.gpgsign", "false")
    git("commit", "-q", "--allow-empty", "-m", "base")

    def commit(message):
        git("commit", "-q", "--allow-empty", "-m", message)
        return git("rev-parse", "HEAD").strip()

    commit.path = tmp_path
    commit.git = git
    return commit
