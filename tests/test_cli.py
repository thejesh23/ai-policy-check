import json

import pytest

from aipolicy.cli import main

BAD = "nixos/httpd: fix\n\nCo-Authored-By: Claude <noreply@anthropic.com>"
GOOD = "lib: tidy\n\nAssisted-by: Claude Code (claude-opus-4-5)"


@pytest.fixture
def in_repo(repo, monkeypatch):
    monkeypatch.chdir(repo.path)
    for var in ("GITHUB_EVENT_PATH", "GITHUB_TOKEN", "INPUT_TOKEN", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(var, raising=False)
    return repo


def test_check_range_text(in_repo, capsys):
    in_repo(BAD)
    assert main(["check", "--preset", "nixpkgs", "HEAD~1..HEAD"]) == 1
    out = capsys.readouterr().out
    assert "ERROR AIP001" in out
    assert "1 problem must be fixed to meet Nixpkgs' AI policy." in out


def test_check_range_ok_and_json(in_repo, capsys):
    sha = in_repo(GOOD)
    assert main(["check", "--preset", "nixpkgs", "--format", "json", "HEAD~1..HEAD"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and data["ai_commits"] == [sha]


def test_config_file_is_found(in_repo, capsys):
    (in_repo.path / ".github").mkdir()
    (in_repo.path / ".github" / "ai-policy.toml").write_text('preset = "llvm"\n')
    in_repo(BAD)
    assert main(["check", "HEAD~1..HEAD"]) == 0


def test_pr_body_from_stdin_and_strict(in_repo, capsys, monkeypatch):
    import io
    in_repo(GOOD)
    monkeypatch.setattr("sys.stdin", io.StringIO("I used Claude Code for the tests."))
    assert main(["check", "--preset", "nixpkgs", "--pr-body", "-", "HEAD~1..HEAD"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("I used Claude Code for the tests."))
    assert main(["check", "--preset", "nixpkgs", "--strict", "--pr-body", "-", "HEAD~1..HEAD"]) == 1  # AIP005 warning


def test_commit_msg_hook(tmp_path, capsys):
    f = tmp_path / "COMMIT_EDITMSG"
    f.write_text(BAD + "\n# Please enter the commit message for your changes.\n")
    assert main(["commit-msg", "--preset", "nixpkgs", str(f)]) == 1
    assert "AIP001" in capsys.readouterr().err
    f.write_text(GOOD + "\n")
    assert main(["commit-msg", "--preset", "nixpkgs", str(f)]) == 0


def test_usage_errors(in_repo, capsys):
    assert main(["check", "--preset", "nixpkgs"]) == 2
    assert main(["check", "--preset", "nixpkgs", "nope..HEAD"]) == 2
    assert main(["check", "HEAD~1..HEAD"]) == 2  # no policy anywhere
    err = capsys.readouterr().err
    assert "Give a revision range" in err and "No policy found" in err


def test_explain_and_presets(capsys):
    assert main(["explain", "--preset", "nixpkgs"]) == 0
    out = capsys.readouterr().out
    assert "Every AI-assisted commit must end with an Assisted-by: line" in out
    assert main(["presets"]) == 0
    assert "llvm" in capsys.readouterr().out


def test_github_pull_request_event_without_api(in_repo, tmp_path, monkeypatch, capsys):
    base = in_repo.git("rev-parse", "HEAD").strip()
    in_repo(BAD)
    head = in_repo(GOOD)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({
        "repository": {"full_name": "o/r"},
        "pull_request": {"number": 7, "body": "Small fix.", "user": {"login": "dev"},
                          "base": {"sha": base}, "head": {"sha": head}},
    }))
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")  # unreachable: falls back to git
    assert main(["check", "--preset", "nixpkgs", "--github"]) == 1
    out = capsys.readouterr().out
    assert "::error title=AIP001 commit" in out
    assert "::error title=AIP003 pull request" in out
    md = summary.read_text(encoding="utf-8")
    assert md.startswith("### ❌ AI contribution policy")
    assert "*How to fix:*" in md


def test_github_push_event(in_repo, tmp_path, monkeypatch, capsys):
    before = in_repo.git("rev-parse", "HEAD").strip()
    after = in_repo(BAD)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"before": before, "after": after, "commits": []}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s.md"))
    assert main(["check", "--preset", "nixpkgs", "--github"]) == 1
    assert "AIP001" in capsys.readouterr().out


def test_github_push_event_payload_only(tmp_path, monkeypatch, capsys):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"before": "0" * 40, "after": "abc", "commits": [
        {"id": "abc123", "message": BAD, "author": {"name": "Dev", "email": "d@x", "username": "dev"}},
    ]}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s.md"))
    assert main(["check", "--preset", "nixpkgs", "--github"]) == 1


def test_non_ascii_message_on_a_cp1252_console(in_repo, monkeypatch, capsysbinary):
    import io
    import sys
    in_repo("fix 🤖 émoji\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    fake = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", fake)
    assert main(["check", "--preset", "nixpkgs", "HEAD~1..HEAD"]) == 1
    fake.flush()
    assert b"AIP001" in fake.buffer.getvalue()


def test_default_project_name_inside_a_sentence(in_repo, capsys):
    in_repo("plain change")
    assert main(["check", "--preset", "generic", "HEAD~1..HEAD"]) == 0
    assert capsys.readouterr().out.rstrip().endswith("Meets this project's AI policy.")
