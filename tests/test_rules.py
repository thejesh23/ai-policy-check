from aipolicy import config
from aipolicy.rules import PullRequest, _claims_ai, run
from conftest import make_commit

CLAUDE_COAUTHOR = "subj\n\nCo-Authored-By: Claude <noreply@anthropic.com>"
GOOD = "subj\n\nAssisted-by: Claude Code (claude-opus-4-5)"
NIX_TEMPLATE = """Fix the thing.

## Things done

<!-- Please check what applies. -->

- [{box}] Follows the [automation/AI policy].
- Built on platform:
  - [x] x86_64-linux

[automation/AI policy]: https://github.com/NixOS/nixpkgs/blob/master/CONTRIBUTING.md#automationai-policy
"""


def codes(report):
    return [f.code for f in report.findings]


def policy_from(tmp_path, text):
    f = tmp_path / "ai-policy.toml"
    f.write_text(text)
    return config.load(f)


# ---------------------------------------------------------------- commits

def test_coauthor_is_not_enough_for_nixpkgs(nixpkgs):
    r = run(nixpkgs, [make_commit(CLAUDE_COAUTHOR)])
    assert codes(r) == ["AIP001"]
    f = r.findings[0]
    assert 'A "Co-Authored-By:" line does not count' in f.explanation
    assert 'an "Assisted-by:" line' in f.explanation
    assert "git commit --amend --trailer" in f.fix
    assert f.severity == "error"


def test_trailer_without_model_version_is_malformed(nixpkgs):
    r = run(nixpkgs, [make_commit("subj\n\nAssisted-by: Claude Code")])
    assert codes(r) == ["AIP002"]
    assert "model name and version" in r.findings[0].explanation


def test_good_trailer_passes(nixpkgs):
    for value in ("Claude Code (claude-opus-4-5)", "GitHub Copilot (GPT-5.1)", "Claude:claude-opus-4-5"):
        assert codes(run(nixpkgs, [make_commit(f"subj\n\nAssisted-by: {value}")])) == []


def test_real_world_values(nixpkgs):
    # Values seen in merged nixpkgs commits (Oct-Dec 2026).
    ok = ["OpenCode, claude-opus-5-5", "Codex, GPT-6.1-Sol medium", "GLM-5.2 in Kilo-Code 7.8.8",
          "Claude Opus 5.5", "Claude Code (Claude Opus 5.5) with patchix", "Devin SWE-2 High"]
    bad = ["Claude Code", "claude-opus-5-5", "Claude-Code", "Google Antigravity", "OpenAI"]
    for v in ok:
        assert codes(run(nixpkgs, [make_commit(f"s\n\nAssisted-by: {v}")])) == [], v
    for v in bad:
        assert codes(run(nixpkgs, [make_commit(f"s\n\nAssisted-by: {v}")])) == ["AIP002"], v


def test_exempt_tools_are_not_ai(nixpkgs):
    r = run(nixpkgs, [make_commit("s\n\nAssisted-by: nix-init")], PullRequest("Init the package."))
    assert codes(r) == [] and r.ai_commits == []


def test_good_trailer_plus_coauthor_passes(nixpkgs):
    msg = "subj\n\nAssisted-by: Claude Code (claude-opus-4-5)\nCo-Authored-By: Claude <noreply@anthropic.com>"
    assert codes(run(nixpkgs, [make_commit(msg)])) == []


def test_human_commit_passes(nixpkgs):
    assert codes(run(nixpkgs, [make_commit("subj\n\nSigned-off-by: Dev <dev@example.com>")])) == []


def test_llvm_does_not_require_the_trailer(llvm):
    assert codes(run(llvm, [make_commit(CLAUDE_COAUTHOR)])) == []


def test_skip_authors(nixpkgs):
    r = run(nixpkgs, [make_commit(CLAUDE_COAUTHOR, login="r-ryantm")])
    assert codes(r) == [] and len(r.skipped) == 1
    r = run(nixpkgs, [make_commit(CLAUDE_COAUTHOR)], PullRequest("x", author="r-ryantm"))
    assert codes(r) == [] and r.notes


def test_severity_off(tmp_path):
    p = policy_from(tmp_path, 'preset = "nixpkgs"\n[commits]\nseverity = "off"\n')
    assert codes(run(p, [make_commit(CLAUDE_COAUTHOR)])) == []


# ---------------------------------------------------------------- pull request

def test_pr_must_disclose(nixpkgs):
    r = run(nixpkgs, [make_commit(GOOD)], PullRequest(NIX_TEMPLATE.format(box="x")))
    assert codes(r) == ["AIP003"]
    assert "1 commit in this pull request" in r.findings[0].explanation


def test_template_boilerplate_is_not_a_disclosure(nixpkgs):
    # "automation/AI policy" appears in the template's checkbox and link list.
    r = run(nixpkgs, [make_commit(GOOD)], PullRequest(NIX_TEMPLATE.format(box=" ")))
    assert codes(r) == ["AIP003", "AIP005"]


def test_disclosure_in_own_words_passes(nixpkgs):
    body = "I used Claude Code to write the test; reviewed by me.\n" + NIX_TEMPLATE.format(box="x")
    assert codes(run(nixpkgs, [make_commit(GOOD)], PullRequest(body))) == []


def test_disclosure_written_into_the_checkbox_line(nixpkgs):
    # Seen on NixOS/nixpkgs#599567.
    body = ("- [x] Follows the [automation/AI policy](https://github.com/NixOS/nixpkgs/blob/master/"
            "CONTRIBUTING.md#automationai-policy) (draft; assisted by Cursor for the version/hash bump).\n")
    assert codes(run(nixpkgs, [make_commit(GOOD)], PullRequest(body))) == []
    bare = "- [x] Follows the [automation/AI policy](https://example.org/policy).\n"
    assert codes(run(nixpkgs, [make_commit(GOOD)], PullRequest(bare))) == ["AIP003"]


def test_checkbox_only_matters_when_ai_is_used(nixpkgs):
    r = run(nixpkgs, [make_commit("plain change")], PullRequest(NIX_TEMPLATE.format(box=" ")))
    assert codes(r) == []


def test_deleted_checkbox_is_reported(nixpkgs):
    body = "I used Claude Code (claude-opus-4-5) for this."
    r = run(nixpkgs, [make_commit(GOOD)], PullRequest(body))
    assert codes(r) == ["AIP005"]
    assert "may have been deleted" in r.findings[0].explanation
    assert r.findings[0].severity == "warning"


def test_pr_claims_ai_but_no_trailer(nixpkgs):
    body = "I used Copilot to write this.\n" + NIX_TEMPLATE.format(box="x")
    r = run(nixpkgs, [make_commit("plain change")], PullRequest(body))
    assert codes(r) == ["AIP004"]
    assert r.findings[0].severity == "warning"


def test_negated_claims():
    assert not _claims_ai("No AI tools were used.")
    assert not _claims_ai("I did not use AI for this.")
    assert not _claims_ai("Written without using Copilot.")
    assert _claims_ai("I used Claude to draft the docs.")
    assert _claims_ai("Drafted with the help of an LLM, then rewritten.")


def test_llvm_forbids_generated_footer(llvm):
    body = "Fixes the crash.\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
    r = run(llvm, [make_commit(CLAUDE_COAUTHOR)], PullRequest(body))
    assert codes(r) == ["AIP007"]
    assert "written by a person" in r.findings[0].explanation


def test_llvm_good_first_issue(llvm):
    body = "Fixes #123. I used Claude Code to find the bug."
    r = run(llvm, [make_commit(CLAUDE_COAUTHOR)], PullRequest(body, linked_issue_labels={"#123": ["good first issue"]}))
    assert codes(r) == ["AIP008"]
    r = run(llvm, [make_commit(CLAUDE_COAUTHOR)], PullRequest(body, linked_issue_labels={"#123": ["bug"]}))
    assert codes(r) == []
    r = run(llvm, [make_commit(CLAUDE_COAUTHOR)], PullRequest(body))
    assert codes(r) == [] and "not looked up" in r.notes[0]


CHOICE = """preset = "generic"
[[pr.choice]]
options = ["I used AI tools", "I did not use AI tools"]
ai_option = "I used AI tools"
"""


def test_choice_none_ticked(tmp_path):
    p = policy_from(tmp_path, CHOICE)
    body = "- [ ] I used AI tools\n- [ ] I did not use AI tools\n"
    r = run(p, [make_commit("plain")], PullRequest(body))
    assert codes(r) == ["AIP006"] and "none is ticked" in r.findings[0].explanation


def test_choice_both_ticked_and_missing(tmp_path):
    p = policy_from(tmp_path, CHOICE)
    r = run(p, [make_commit("plain")], PullRequest("- [x] I used AI tools\n- [X] I did not use AI tools"))
    assert codes(r) == ["AIP006"] and "2 are ticked" in r.findings[0].explanation
    r = run(p, [make_commit("plain")], PullRequest("Just a fix."))
    assert "not in the description" in r.findings[0].explanation


def test_choice_answer_counts_as_disclosure(tmp_path):
    p = policy_from(tmp_path, CHOICE)
    body = "Fix.\n- [x] I used AI tools\n- [ ] I did not use AI tools\n"
    assert codes(run(p, [make_commit(GOOD)], PullRequest(body))) == []


def test_choice_yes_without_trailer_warns(tmp_path):
    p = policy_from(tmp_path, CHOICE)
    body = "Fix.\n- [x] I used AI tools\n- [ ] I did not use AI tools\n"
    assert codes(run(p, [make_commit("plain")], PullRequest(body))) == ["AIP004"]


def test_always_checkbox(tmp_path):
    p = policy_from(tmp_path, 'preset = "generic"\n[[pr.checkbox]]\ntext = "I have read the AI policy"\n')
    r = run(p, [make_commit("plain")], PullRequest("- [ ] I have read the AI policy"))
    assert codes(r) == ["AIP005"]
    assert r.findings[0].explanation.startswith('The checkbox "I have read the AI policy" is not ticked')
    assert codes(run(p, [make_commit("plain")], PullRequest("* [x] I have read the  AI policy"))) == []
