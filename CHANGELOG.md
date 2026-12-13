# Changelog

## 0.1.0 (2026-12-12)

First release.

- `aipolicy check`: checks a range of commits and, optionally, a pull request
  description against a policy, and explains each gap in plain words with a fix.
  Formats: text, GitHub annotations, Markdown (job summary), JSON.
- `aipolicy commit-msg`: the same commit checks as a `commit-msg` hook
  (pre-commit hook id `ai-policy`).
- `aipolicy explain`: prints a policy back in plain words.
- GitHub Action (`uses: thejesh23/ai-policy-check@v0`): reads the pull request,
  its commits and linked issues from the API, so no checkout is needed unless the
  policy file lives in the repository.
- Presets: `nixpkgs`, `llvm`, `generic`. Policy files (`.github/ai-policy.toml`)
  can start from a preset and override any setting.
- Checks AIP001–AIP008: missing or malformed trailer, undisclosed AI use in the
  pull request, description claiming AI use with no trailer, template checkboxes
  and questions, forbidden description text, AI use on banned issue labels.
- Tested on Python 3.11–3.15 on Linux, macOS and Windows, and against two months
  of real Nixpkgs and LLVM history.
