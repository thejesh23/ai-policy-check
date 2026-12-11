"""Turn a Report into text for people, GitHub, or machines."""

from __future__ import annotations

import json
import textwrap

from .config import Policy
from .rules import Report, _a, _cap, possessive


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def headline(r: Report) -> str:
    parts = [f"Checked {_plural(len(r.commits), 'commit')}"]
    if r.pr is not None:
        parts[0] += " and the pull request description"
    n = len(r.ai_commits)
    parts.append(f"{n} show{'s' if n == 1 else ''} AI use")
    if r.skipped:
        parts.append(f"{len(r.skipped)} skipped (exempt authors)")
    return ", ".join(parts) + "."


def verdict(r: Report) -> str:
    if r.errors:
        return (f"{_plural(len(r.errors), 'problem')} must be fixed to meet {possessive(r.policy.project)} AI policy"
                + (f", plus {_plural(len(r.warnings), 'warning')}." if r.warnings else "."))
    if r.warnings:
        return f"Meets {possessive(r.policy.project)} AI policy, with {_plural(len(r.warnings), 'warning')} to look at."
    return f"Meets {possessive(r.policy.project)} AI policy."


def _wrap(s: str, first: str, rest: str) -> str:
    return textwrap.fill(s, 88, break_on_hyphens=False, initial_indent=first, subsequent_indent=rest)


def text(r: Report) -> str:
    out = [headline(r), ""]
    for f in r.findings:
        out.append(f"{f.severity.upper()} {f.code} {f.where}: {f.title}")
        out.append(_wrap(f.explanation, "  ", "  "))
        out.append(_wrap("Fix: " + f.fix, "  ", "       "))
        out.append("")
    for note in r.notes:
        out.append(f"Note: {note}")
    out.append(verdict(r))
    return "\n".join(out)


def _escape_data(s: str) -> str:
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_prop(s: str) -> str:
    return _escape_data(s).replace(":", "%3A").replace(",", "%2C")


def github(r: Report) -> str:
    """Workflow commands: one annotation per finding."""
    lines = []
    for f in r.findings:
        level = "error" if f.severity == "error" else "warning"
        title = _escape_prop(f"{f.code} {f.where}: {f.title}")
        lines.append(f"::{level} title={title}::{_escape_data(f.explanation + ' Fix: ' + f.fix)}")
    for note in r.notes:
        lines.append(f"::notice title=ai-policy-check::{_escape_data(note)}")
    lines.append(headline(r))
    lines.append(verdict(r))
    return "\n".join(lines)


def markdown(r: Report) -> str:
    icon = "❌" if r.errors else ("⚠️" if r.warnings else "✅")
    out = [f"### {icon} AI contribution policy", "", verdict(r), "", headline(r), ""]
    for f in r.findings:
        out.append(f"**{f.severity.capitalize()} · {f.where} · {f.title}** (`{f.code}`)")
        out.append("")
        out.append(f.explanation)
        out.append("")
        out.append(f"*How to fix:* {f.fix}")
        out.append("")
    for note in r.notes:
        out.append(f"> {note}")
        out.append("")
    if r.policy.policy_url:
        out.append(f"Policy: {r.policy.policy_url}")
    return "\n".join(out).rstrip() + "\n"


def as_json(r: Report) -> str:
    return json.dumps({
        "policy": r.policy.project,
        "source": r.policy.source,
        "commits_checked": len(r.commits),
        "ai_commits": [c.sha for c in r.ai_commits],
        "skipped": [c.sha for c in r.skipped],
        "ok": not r.errors,
        "findings": [f.__dict__ for f in r.findings],
        "notes": r.notes,
    }, indent=2)


FORMATS = {"text": text, "github": github, "markdown": markdown, "json": as_json}


def explain(p: Policy) -> str:
    """The configured policy, in plain words."""
    lines = [f"{possessive(p.project)} AI contribution policy, as configured ({p.source}):", ""]
    lines.append("A commit counts as AI-assisted when it has a known AI tool as co-author, author or "
                 f"committer, a footer such as \"Generated with Claude Code\", or {_a(p.trailer)}: line.")
    if p.commit_severity != "off":
        if p.trailer_required:
            lines.append(f"- Every AI-assisted commit must end with {_a(p.trailer)}: line giving "
                         f"{p.trailer_describes}, e.g. \"{p.trailer_example}\".")
            if p.not_accepted:
                lines.append(f"  {', '.join(k + ':' for k in p.not_accepted)} does not count instead.")
        else:
            lines.append(f"- {_cap(_a(p.trailer))}: line is welcome but not required. When present it should "
                         f"give {p.trailer_describes}, e.g. \"{p.trailer_example}\".")
    if p.exempt_tools:
        lines.append(f"- Exempt tools (no AI rules apply): {', '.join(p.exempt_tools)}.")
    if p.disclosure_required and p.disclosure_severity != "off":
        lines.append("- If any commit is AI-assisted, the pull request description must say so too.")
    for ch in p.choices:
        lines.append(f"- The description must tick exactly one of: {' / '.join(ch.options)}.")
    for cb in p.checkboxes:
        cond = "always" if cb.when == "always" else "when AI was used"
        lines.append(f"- The checkbox \"{cb.text}\" must be ticked ({cond}).")
    for fb in p.forbid:
        lines.append(f"- Not allowed in the description: {fb.why}")
    if p.forbid_ai_on_labels:
        labels = " or ".join(f'"{x}"' for x in p.forbid_ai_on_labels)
        lines.append(f"- No AI tools on issues labelled {labels}.")
    if p.skip_authors:
        lines.append(f"- Exempt authors: {', '.join(p.skip_authors)}.")
    if p.policy_url:
        lines += ["", f"Full policy: {p.policy_url}"]
    return "\n".join(lines)
