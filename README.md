# ai-policy-check

Open-source projects are writing rules for AI-assisted contributions. Nixpkgs wants an
`Assisted-by:` trailer naming the tool and model on every AI-assisted commit. LLVM wants AI
use disclosed in the pull request, with a description written by a person. More projects are
adding rules like these, and contributors miss them.

`ai-policy-check` reads a pull request's commits and description, compares them with the
project's policy, and explains each gap in plain words, with the exact fix:

```
ERROR AIP001 commit a8e6456f5: AI-assisted commit without the required trailer
  Commit a8e6456f5 ("nixos/httpd: fix log format") looks AI-assisted: the line
  "Co-Authored-By: Claude <noreply@anthropic.com>". Nixpkgs asks every AI-assisted
  commit to end with an "Assisted-by:" line that gives at least the tool name and the
  primary model name and version. A "Co-Authored-By:" line does not count for this.
  Fix: Add "Assisted-by: Claude Code (claude-opus-4-5)" (with your real tool and model)
       as the last line of the commit message, then push again. For the latest commit:
       `git commit --amend --trailer "Assisted-by: Claude Code (claude-opus-4-5)"` ...
```

It runs as a GitHub Action, a command-line tool, or a `commit-msg` hook. It is pure Python
(3.11+) with no dependencies.

## GitHub Action

```yaml
# .github/workflows/ai-policy.yml
name: AI policy
on:
  pull_request:
    types: [opened, edited, synchronize, reopened]   # "edited": rerun when the description changes
permissions:
  contents: read
  pull-requests: read
  issues: read          # only for forbid_ai_on_labels
jobs:
  ai-policy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7      # only needed for a policy file in the repo
      - uses: thejesh23/ai-policy-check@v0
        with:
          preset: nixpkgs              # or generic, llvm, or leave out and add .github/ai-policy.toml
```

`@v0` follows the latest 0.x release; pin `@v0.1.0` or a commit SHA for a fixed version.
Each finding becomes an annotation, and the job summary lists them with fixes. Inputs:
`config`, `preset`, `token` (default `github.token`), `strict` (fail on warnings), `python`.
Output: `ok`.

## What it checks

| Code | Finding |
|------|---------|
| AIP001 | A commit shows AI use but lacks the required trailer (a `Co-authored-by:` line does not count where the policy says so) |
| AIP002 | The trailer is there but not in the required form (e.g. no model version) |
| AIP003 | Commits show AI use but the pull request description does not mention it |
| AIP004 | The description says AI was used but no commit has the trailer (warning) |
| AIP005 | A required template checkbox is unticked or was deleted |
| AIP006 | A template question ("I used AI" / "I did not") has no answer or two |
| AIP007 | The description contains something the policy forbids (e.g. LLVM: a "Generated with Claude Code" footer) |
| AIP008 | AI use on an issue whose label forbids it (LLVM: `good first issue`) |

A commit counts as AI-assisted when it has the policy's trailer, a known AI tool as
co-author, author or committer (Claude, Copilot, Cursor, Codex, Gemini, Aider, Devin, Jules,
Amazon Q, OpenHands, Sweep: matched by their bot or `noreply` addresses, so a person called
Claude is not a bot), or a footer such as "Generated with Claude Code". AI use that leaves no
mark cannot be detected; a template question (`[[pr.choice]]`) asks for it instead.

## Presets

```bash
aipolicy presets          # generic, llvm, nixpkgs
aipolicy explain --preset llvm
```

- **nixpkgs**: `Assisted-by:` with tool and model version on AI-assisted commits;
  `Co-authored-by:` does not count; disclosure in the PR too; the template's "Follows the
  automation/AI policy" box ticked when AI was used (warning); update bots exempt.
- **llvm**: disclosure in the PR description; no "Generated with ..." footer in it; no AI on
  `good first issue` issues; `Assisted-by:` is optional.
- **generic**: `Assisted-by: <tool> (<model>)` on AI-assisted commits, disclosure in the PR.

## Your own policy

Put a TOML file at `.github/ai-policy.toml`. It can start from a preset and override
anything; see [examples/ai-policy.toml](examples/ai-policy.toml) and the matching
[pull request template](examples/pull_request_template.md).

```toml
preset = "generic"
project = "Example"
policy_url = "https://example.org/CONTRIBUTING.md#ai-policy"

[commits]
trailer = "Assisted-by"
trailer_required = true
trailer_pattern = '(?=.*\d)\S+[\s,:;(/+]+\S'   # tool + model with a version
trailer_example = "Assisted-by: Claude Code (claude-opus-4-5)"
not_accepted = ["Co-authored-by"]
exempt_tools = ["renovate"]

[pr]
disclosure_required = true

[[pr.choice]]
options = ["I did not use AI tools", "I used AI tools and reviewed every line"]
ai_option = "I used AI tools and reviewed every line"

[[pr.checkbox]]
text = "I can explain every change in my own words"
when = "ai-detected"        # or "always"
severity = "warning"        # error | warning | off

[[pr.forbid]]
pattern = '(?i)generated (with|by) \[?claude code'
why = "Descriptions should be written by the contributor."

[ai]
identities = ['@agents\.example\.org>']   # extra AI identities
skip_authors = ["renovate[bot]"]
```

`aipolicy explain` prints any policy back in plain words, which is a quick way to check
the file says what you mean.

## Command line and hook

```bash
pip install git+https://github.com/thejesh23/ai-policy-check
aipolicy check origin/main..HEAD                     # commits on your branch
aipolicy check origin/main..HEAD --pr-body pr.md     # and a description draft
aipolicy check --preset nixpkgs --format json HEAD~20..HEAD
```

As a [pre-commit](https://pre-commit.com) `commit-msg` hook, it stops an AI-assisted commit
without the trailer before it is made:

```yaml
- repo: https://github.com/thejesh23/ai-policy-check
  rev: v0.1.0
  hooks:
    - id: ai-policy
      args: [--preset, nixpkgs]
```

Exit codes: 0 = meets the policy (warnings allowed unless `--strict`), 1 = problems found,
2 = bad policy file or input.

## Tried on real history

Run on 2026-12-11 against merged work in the two projects whose presets ship here:

- **Nixpkgs**, 25,236 non-merge commits since 2026-10-11: 2,434 (9.6%) show AI use.
  22 carry only `Co-authored-by: Claude ...`, which the policy says does not count.
  Of 2,470 `Assisted-by:` values, 175 name no model version or no tool
  (103 of them are just `Claude Code`).
- **Nixpkgs**, 100 pull requests whose description mentions `Assisted-by`: none
  wrongly flagged as undisclosed; 9 used AI with the "Follows the automation/AI policy"
  box unticked or deleted; 4 said AI helped while no commit had the trailer.
- **LLVM**, 12,291 non-merge commits since 2026-10-11: 3,547 show AI use, 2,533 of them
  from the project's approved Bazel-fixer bot. 15 of 15 sampled pull requests with a
  "Generated with Claude Code" footer were flagged, and one AI-assisted pull request
  that fixed a `good first issue` was caught (it had been closed).

Every flagged case that was checked by hand matched the policy text. Two false positives
found along the way were fixed: staff email addresses at AI companies counted as bots, and a
disclosure written into the policy checkbox line was ignored.

## License

MIT
