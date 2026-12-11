import pytest

from aipolicy.detect import detect
from conftest import make_commit


@pytest.mark.parametrize("trailer, tool", [
    ("Co-Authored-By: Claude <noreply@anthropic.com>", "Claude"),
    ("Co-authored-by: Claude Opus 4.5 <noreply@anthropic.com>", "Claude"),
    ("Co-authored-by: Copilot <175728472+Copilot@users.noreply.github.com>", "GitHub Copilot"),
    ("Co-authored-by: Cursor Agent <cursoragent@cursor.com>", "Cursor"),
    ("Co-authored-by: aider (gpt-4o) <noreply@aider.chat>", "Aider"),
    ("Co-authored-by: openhands <openhands@all-hands.dev>", "OpenHands"),
    ("Co-authored-by: Devin AI <158243242+devin-ai-integration[bot]@users.noreply.github.com>", "Devin"),
])
def test_known_ai_coauthors(generic, trailer, tool):
    sig = detect(make_commit(f"subj\n\n{trailer}"), generic)
    assert [(s.kind, s.tool) for s in sig] == [("trailer", tool)]


@pytest.mark.parametrize("trailer", [
    "Co-authored-by: Claude Monet <claude@example.org>",
    "Co-authored-by: Devin Smith <devin@example.org>",
    "Co-authored-by: Jules Verne <jules@example.org>",
    "Co-authored-by: Copilot Jones <cj@example.org>",
    "Reviewed-by: Cursor Smith <cs@example.org>",
    "Reviewed-by: Chris R <chrisr@anthropic.com>",
    "Co-authored-by: Peter Bell <peterbell10@openai.com>",
])
def test_people_with_similar_names_are_not_ai(generic, trailer):
    assert detect(make_commit(f"subj\n\n{trailer}"), generic) == []


def test_generated_footer(generic):
    msg = "subj\n\nBody.\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
    assert [(s.kind, s.tool) for s in detect(make_commit(msg), generic)] == [("footer", "Claude")]


def test_footer_text_is_the_footer_line(generic):
    msg = "subj\n\nBody.\n\n\nGenerated with Claude Code\n"
    assert detect(make_commit(msg), generic)[0].text == "Generated with Claude Code"


def test_staff_emails_are_people(generic):
    c = make_commit("subj", author="chrisr-ant <chrisr@anthropic.com>")
    assert detect(c, generic) == []


def test_bot_author_and_aider_committer(generic):
    c = make_commit("subj", author="copilot-swe-agent[bot] <198982749+Copilot@users.noreply.github.com>")
    assert [(s.kind, s.tool) for s in detect(c, generic)] == [("author", "GitHub Copilot")]
    c = make_commit("subj", committer="Dev (aider) <dev@example.com>")
    assert [(s.kind, s.tool) for s in detect(c, generic)] == [("committer", "Aider")]


def test_policy_trailer_is_a_signal(generic):
    sig = detect(make_commit("subj\n\nAssisted-by: Claude Code (claude-opus-4-5)"), generic)
    assert [s.kind for s in sig] == ["policy-trailer"]


def test_custom_identities(tmp_path):
    from aipolicy import config
    f = tmp_path / "p.toml"
    f.write_text('preset = "generic"\n[ai]\n'
                 'identities = [\'@ai\\.corp\\.example>\']\n'
                 'footers = [\'(?m)^Made by Bot\']\n')
    p = config.load(f)
    assert detect(make_commit("s\n\nCo-authored-by: X <x@ai.corp.example>"), p)[0].tool == "an AI tool"
    assert detect(make_commit("s\n\nMade by Bot 3000"), p)[0].kind == "footer"


def test_plain_human_commit(generic):
    assert detect(make_commit("fix typo\n\nSigned-off-by: Dev <dev@example.com>"), generic) == []
