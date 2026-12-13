from pathlib import Path

from aipolicy import config
from aipolicy.rules import PullRequest, run
from conftest import make_commit

EXAMPLES = Path(__file__).parent.parent / "examples"
AI = "subj\n\nAssisted-by: Claude Code (claude-opus-4-5)"


def body(*ticked):
    text = (EXAMPLES / "pull_request_template.md").read_text()
    for label in ticked:
        text = text.replace(f"- [ ] {label}", f"- [x] {label}")
    return text


def codes(r):
    return [f.code for f in r.findings]


def test_example_policy_and_template():
    p = config.load(EXAMPLES / "ai-policy.toml")
    # Untouched template: the question is unanswered, and the heading
    # "## AI use" is not a disclosure.
    assert codes(run(p, [make_commit(AI)], PullRequest(body()))) == ["AIP006", "AIP003", "AIP005"]
    yes = body("I used AI tools and reviewed every line", "I can explain every change in my own words")
    assert codes(run(p, [make_commit(AI)], PullRequest(yes))) == []
    no = body("I did not use AI tools")
    assert codes(run(p, [make_commit("plain change")], PullRequest(no))) == []
    # Says yes, but no commit carries the trailer.
    assert codes(run(p, [make_commit("plain change")], PullRequest(yes))) == ["AIP004"]


def test_example_workflow_mentions_edited():
    assert "edited" in (EXAMPLES / "workflow.yml").read_text()


def test_versions_match():
    import tomllib

    import aipolicy
    meta = tomllib.loads((EXAMPLES.parent / "pyproject.toml").read_text(encoding="utf-8"))
    assert meta["project"]["version"] == aipolicy.__version__
    assert f"## {aipolicy.__version__} " in (EXAMPLES.parent / "CHANGELOG.md").read_text(encoding="utf-8")
