"""Where commits and pull requests come from: local git, or GitHub."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from . import trailers
from .detect import Commit
from .rules import _CLOSES, PullRequest

_SEP_FIELD = "\x1f"
_SEP_REC = "\x1e"


class SourceError(Exception):
    """Commits or the pull request could not be read."""


# ---------------------------------------------------------------- git

def git_range(rev_range: str, cwd: Path | None = None, include_merges: bool = False) -> list[Commit]:
    fmt = _SEP_FIELD.join(["%H", "%an <%ae>", "%cn <%ce>", "%B"]) + _SEP_REC
    cmd = ["git", "log", f"--format={fmt}", "--reverse"]
    if not include_merges:
        cmd.append("--no-merges")
    cmd.append(rev_range)
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, check=True,
                             encoding="utf-8", errors="replace").stdout
    except FileNotFoundError:
        raise SourceError("git is not installed or not on PATH.") from None
    except subprocess.CalledProcessError as exc:
        hint = ""
        if "unknown revision" in exc.stderr or "bad revision" in exc.stderr:
            hint = (" One side of the range is not in this clone. In GitHub Actions, check out with "
                    "`fetch-depth: 0`, or let the action read the commits from the API (the default).")
        raise SourceError(f"git log {rev_range} failed: {exc.stderr.strip()}{hint}") from None
    commits = []
    for rec in out.split(_SEP_REC):
        rec = rec.lstrip("\n")
        if not rec:
            continue
        sha, author, committer, body = rec.split(_SEP_FIELD, 3)
        commits.append(Commit(sha, trailers.parse(body), author, committer))
    return commits


def message_file(path: Path) -> Commit:
    """A commit message being written (commit-msg hook)."""
    text = Path(path).read_text("utf-8", errors="replace")
    return Commit("", trailers.parse(text, strip_comments=True))


# ---------------------------------------------------------------- GitHub

class GitHub:
    def __init__(self, repo: str, token: str | None, api: str = "https://api.github.com"):
        self.repo = repo
        self.token = token
        self.api = api.rstrip("/")

    def get(self, path: str):
        req = urllib.request.Request(f"{self.api}{path}", headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ai-policy-check",
        })
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            raise SourceError(f"GitHub API {path} returned {exc.code} {exc.reason}.") from None
        except urllib.error.URLError as exc:
            raise SourceError(f"Could not reach the GitHub API: {exc.reason}.") from None

    def pr(self, number: int) -> dict:
        return self.get(f"/repos/{self.repo}/pulls/{number}")

    def pr_commits(self, number: int) -> list[Commit]:
        commits: list[Commit] = []
        page = 1
        while True:
            batch = self.get(f"/repos/{self.repo}/pulls/{number}/commits?per_page=100&page={page}")
            for item in batch:
                if len(item.get("parents", [])) > 1:
                    continue  # merge commits are not authored work
                commits.append(commit_from_api(item))
            if len(batch) < 100 or page >= 3:  # the API stops at 250 commits
                return commits
            page += 1

    def issue_labels(self, ref: str) -> list[str]:
        repo, _, num = ref.rpartition("#")
        issue = self.get(f"/repos/{repo or self.repo}/issues/{num}")
        return [lbl["name"] for lbl in issue.get("labels", [])]


def _who(d: dict | None) -> str:
    if not d:
        return ""
    return f"{d.get('name', '')} <{d.get('email', '')}>"


def commit_from_api(item: dict) -> Commit:
    c = item.get("commit", {})
    login = (item.get("author") or {}).get("login", "")
    return Commit(item.get("sha", ""), trailers.parse(c.get("message", "")),
                  _who(c.get("author")), _who(c.get("committer")), login)


def linked_issues(body: str, repo: str) -> list[str]:
    refs = []
    for m in _CLOSES.finditer(body or ""):
        r = m.group("repo") or m.group("urlrepo") or repo
        ref = f"{r}#{m.group('num')}" if r != repo else f"#{m.group('num')}"
        if ref not in refs:
            refs.append(ref)
    return refs


def from_github_event(event_path: Path, token: str | None, repo: str | None = None,
                      api: str = "https://api.github.com", need_labels: bool = False):
    """Read commits (and the pull request, if any) for the current workflow run."""
    event = json.loads(Path(event_path).read_text("utf-8"))
    repo = repo or (event.get("repository") or {}).get("full_name", "")
    gh = GitHub(repo, token, api)
    if "pull_request" in event:
        pr_data = event["pull_request"]
        number = pr_data["number"]
        if token:
            # The event payload holds the description as it was when the run
            # started; a re-run should see the current one.
            try:
                pr_data = gh.pr(number)
            except SourceError:
                pass
        body = pr_data.get("body") or ""
        author = (pr_data.get("user") or {}).get("login", "")
        try:
            commits = gh.pr_commits(number)
        except SourceError:
            base = pr_data["base"]["sha"]
            head = pr_data["head"]["sha"]
            commits = git_range(f"{base}..{head}")
        labels = None
        if need_labels and token:
            labels = {}
            for ref in linked_issues(body, repo):
                full = ref if "/" in ref else f"{repo}{ref}"
                try:
                    labels[ref] = gh.issue_labels(full)
                except SourceError:
                    labels[ref] = []
        return commits, PullRequest(body, number, author, labels)
    if "commits" in event:  # push
        before, after = event.get("before", ""), event.get("after", "")
        if before and after and not re.fullmatch(r"0+", before):
            try:  # full history when the checkout has it; the payload may be truncated
                return git_range(f"{before}..{after}"), None
            except SourceError:
                pass
        commits = []
        for c in event["commits"]:
            a = c.get("author") or {}
            commits.append(Commit(c.get("id", ""), trailers.parse(c.get("message", "")),
                                  f"{a.get('name', '')} <{a.get('email', '')}>",
                                  _who(c.get("committer")), a.get("username", "")))
        return commits, None
    raise SourceError("This workflow event has no pull request or pushed commits to check. "
                      "Run the action on `pull_request` (or `pull_request_target`) and `push`.")


def github_env() -> tuple[Path | None, str | None, str | None, str]:
    path = os.environ.get("GITHUB_EVENT_PATH")
    return (Path(path) if path else None, os.environ.get("GITHUB_TOKEN") or os.environ.get("INPUT_TOKEN"),
            os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_API_URL", "https://api.github.com"))
