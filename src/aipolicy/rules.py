"""Compare commits and a pull request with the policy; explain each gap."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import Policy
from .detect import Commit, Signal, detect

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_CHECKBOX = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[([ xX])\]\s+(.*)$")
_LINK_DEF = re.compile(r"^\s*\[[^\]]+\]:\s+\S+")
_CLOSES = re.compile(
    r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+"
    r"(?:(?P<repo>[\w.-]+/[\w.-]+)#|#|https://github\.com/(?P<urlrepo>[\w.-]+/[\w.-]+)/issues/)(?P<num>\d+)"
)

CODES = {
    "AIP001": "AI-assisted commit without the required trailer",
    "AIP002": "Trailer is present but not in the required form",
    "AIP003": "Pull request description does not disclose AI use",
    "AIP004": "Pull request says AI was used but no commit has the trailer",
    "AIP005": "Required checkbox is missing or not ticked",
    "AIP006": "Template question is unanswered or has more than one answer",
    "AIP007": "Pull request description contains something the policy forbids",
    "AIP008": "AI tools used on an issue where the policy forbids them",
}


@dataclass
class Finding:
    code: str
    severity: str
    where: str  # "commit 1a2b3c4d5" or "pull request"
    title: str
    explanation: str
    fix: str
    sha: str = ""


@dataclass
class PullRequest:
    body: str = ""
    number: int | None = None
    author: str = ""
    linked_issue_labels: dict[str, list[str]] | None = None  # "#12" -> labels; None = not looked up


@dataclass
class Report:
    policy: Policy
    commits: list[Commit] = field(default_factory=list)
    skipped: list[Commit] = field(default_factory=list)
    pr: PullRequest | None = None
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def ai_commits(self) -> list[Commit]:
        return [c for c in self.commits if c.ai]


def _q(text: str) -> str:
    return f'"{text}"'


def _a(text: str) -> str:
    """'a "Signed-off-by:"' / 'an "Assisted-by:"' (article for a quoted word)."""
    word = text.strip('"')
    return ("an " if word[:1].lower() in "aeio" else "a ") + text


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def mid(name: str) -> str:
    """A project name inside a sentence: "This project" -> "this project"."""
    return name[:1].lower() + name[1:] if name.startswith(("This ", "The ")) else name


def possessive(name: str, inside: bool = False) -> str:
    name = mid(name) if inside else name
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _describe(signals: list[Signal]) -> str:
    parts = []
    for s in signals:
        if s.kind in ("trailer", "policy-trailer", "footer"):
            parts.append(f"the line {_q(s.text)}")
        else:
            parts.append(f"its {s.kind} is {s.tool} ({s.text})")
    return "; ".join(parts)


def _policy_ref(p: Policy) -> str:
    return f" See {p.policy_url}" if p.policy_url else ""


def _skipped(commit: Commit, p: Policy) -> bool:
    if not p.skip_authors:
        return False
    names = {commit.login.lower()}
    if commit.author:
        names.add(commit.author.split("<")[0].strip().lower())
    return bool(names & set(p.skip_authors))


# ---------------------------------------------------------------- commits

def check_commit(commit: Commit, p: Policy) -> list[Finding]:
    out: list[Finding] = []
    sev = p.commit_severity
    if sev == "off":
        return out
    where = f"commit {commit.short}"
    subj = commit.message.subject or "(no subject)"
    mine = [s for s in commit.signals if s.kind == "policy-trailer"]

    for s in mine:
        if p.trailer_pattern and not p.trailer_pattern.search(s.trailer.value):
            out.append(Finding(
                "AIP002", sev, where, CODES["AIP002"],
                f"Commit {commit.short} ({_q(subj)}) has {_q(s.text)}, but {p.project} wants the "
                f"{p.trailer} line to give {p.trailer_describes}, for example "
                f"{_q(p.trailer_example)}.{_policy_ref(p)}",
                f"Reword the last line of the commit message so it reads like {_q(p.trailer_example)}, "
                f"then push again (`git commit --amend` for the latest commit, "
                f"`git rebase -i` for an older one).",
                commit.sha,
            ))

    if p.trailer_required and commit.signals and not mine:
        other = [s for s in commit.signals if s.kind != "policy-trailer"]
        not_ok = [s for s in other if s.trailer and any(s.trailer.is_(k) for k in p.not_accepted)]
        why = (f"Commit {commit.short} ({_q(subj)}) looks AI-assisted: {_describe(other)}. "
               f"{p.project} asks every AI-assisted commit to end with {_a(_q(p.trailer + ':'))} line "
               f"that gives {p.trailer_describes}.")
        if not_ok:
            keys = sorted({s.trailer.key for s in not_ok})
            why += f" {_cap(_a(' or '.join(_q(k + ':') for k in keys)))} line does not count for this."
        why += _policy_ref(p)
        fix = (f"Add {_q(p.trailer_example)} (with your real tool and model) as the last line of "
               f"the commit message, then push again. For the latest commit: "
               f"`git commit --amend --trailer \"{p.trailer_example}\"`; for older ones use "
               f"`git rebase -i` and reword each.")
        if not_ok:
            fix += " You may keep or remove the other line; it does not replace this one."
        out.append(Finding("AIP001", sev, where, CODES["AIP001"], why, fix, commit.sha))
    return out


# ---------------------------------------------------------------- pull request

def _strip_template(body: str) -> str:
    body = _COMMENT.sub("", body.replace("\r\n", "\n"))
    return "\n".join(line for line in body.split("\n") if not _LINK_DEF.match(line))


def checkboxes(body: str) -> list[tuple[bool, str]]:
    out = []
    for line in _strip_template(body).split("\n"):
        m = _CHECKBOX.match(line)
        if m:
            out.append((m.group(1) in "xX", m.group(2).strip()))
    return out


def _find_box(boxes: list[tuple[bool, str]], text: str) -> list[tuple[bool, str]]:
    want = " ".join(text.lower().split())
    return [b for b in boxes if want in " ".join(b[1].lower().split())]


def disclosure_text(body: str, p: Policy) -> str:
    """The parts of the description a person wrote: no comments, no unticked
    boxes, no boilerplate checkbox labels from the policy."""
    template = [
        # the label, then an optional inline link target: "[policy](https://...)"
        re.compile(r"\s+".join(map(re.escape, t.split())) + r"(\([^)\s]*\))?", re.I)
        for t in [c.text for c in p.checkboxes] + [o for ch in p.choices for o in ch.options]
    ]
    keep = []
    for line in _strip_template(body).split("\n"):
        if re.match(r"\s{0,3}#{1,6}\s", line):
            continue  # headings are template structure ("## AI use"), not a disclosure
        m = _CHECKBOX.match(line)
        if m:
            label = m.group(2)
            rest = label
            for pat in template:
                rest = pat.sub(" ", rest)
            if rest != label:
                # Keep what the author added after a template label, e.g.
                # "Follows the [AI policy] (assisted by Cursor for the bump)".
                if re.search(r"\w{2,}", rest):
                    keep.append(rest.strip())
                continue
            if m.group(1) == " ":
                continue
        keep.append(line)
    return "\n".join(keep)


def check_pr(report: Report) -> list[Finding]:
    p, pr = report.policy, report.pr
    assert pr is not None
    out: list[Finding] = []
    body = pr.body or ""
    boxes = checkboxes(body)
    ai_commits = report.ai_commits
    says_ai = False
    answered = False

    for ch in p.choices:
        ticked = [o for o in ch.options if any(t for t, _ in _find_box(boxes, o))]
        present = [o for o in ch.options if _find_box(boxes, o)]
        if len(ticked) == 1:
            answered = True
            says_ai = says_ai or ticked[0] == ch.ai_option
            continue
        if ch.severity == "off":
            continue
        options = " / ".join(_q(o) for o in ch.options)
        if not present:
            why = (f"The pull request template asks you to tick one of {options}, but that question "
                   f"is not in the description (it may have been deleted).")
        elif not ticked:
            why = f"The pull request template asks you to tick exactly one of {options}; none is ticked."
        else:
            why = (f"The pull request template asks you to tick exactly one of {options}; "
                   f"{len(ticked)} are ticked.")
        if ch.why:
            why += f" {ch.why}"
        out.append(Finding("AIP006", ch.severity, "pull request", CODES["AIP006"], why + _policy_ref(p),
                           "Edit the pull request description and tick the one option that is true "
                           "(change `[ ]` to `[x]`). The check reruns when you save."))

    text = disclosure_text(body, p)
    disclosed = answered or any(pat.search(text) for pat in p.disclosure_patterns)
    claims_ai = says_ai or _claims_ai(text)
    says_ai = says_ai or claims_ai or bool(ai_commits)

    if p.disclosure_required and ai_commits and not disclosed and p.disclosure_severity != "off":
        listed = ", ".join(c.short for c in ai_commits[:5]) + (" and more" if len(ai_commits) > 5 else "")
        n = len(ai_commits)
        out.append(Finding(
            "AIP003", p.disclosure_severity, "pull request", CODES["AIP003"],
            f"{n} commit{'s' if n != 1 else ''} in this pull request ({listed}) show{'' if n != 1 else 's'} "
            f"AI use, but the description does not mention it. {p.project} asks you to say in the pull "
            f"request itself that AI tools were used, not only in the commits.{_policy_ref(p)}",
            "Edit the description and add a sentence in your own words saying which tool you used and "
            "for what, e.g. \"I used Claude Code to draft the tests; I reviewed and ran them myself.\"",
        ))

    if (p.trailer_required and claims_ai and not ai_commits and report.commits
            and p.commit_severity != "off"):
        out.append(Finding(
            "AIP004", "warning", "pull request", CODES["AIP004"],
            f"The description says AI tools were used, but none of the {len(report.commits)} commit(s) "
            f"has {_a(_q(p.trailer + ':'))} line. If AI output ended up in a commit, {mid(p.project)} wants "
            f"that commit to say so.{_policy_ref(p)}",
            f"Add {_q(p.trailer_example)} to the commits that contain AI-assisted work. If the tools "
            f"were only used for research or review, you can ignore this warning.",
        ))

    for cb in p.checkboxes:
        if cb.severity == "off" or (cb.when == "ai-detected" and not says_ai):
            continue
        hits = _find_box(boxes, cb.text)
        if hits and any(t for t, _ in hits):
            continue
        reason = (f"the checkbox {_q(cb.text)} is not in the description (it may have been deleted "
                  f"from the template)" if not hits else f"the checkbox {_q(cb.text)} is not ticked")
        lead = "This pull request shows AI use, but " if cb.when == "ai-detected" else ""
        why = f"{lead}{reason}." if lead else f"{reason[0].upper()}{reason[1:]}."
        if cb.why:
            why += f" {cb.why}"
        out.append(Finding("AIP005", cb.severity, "pull request", CODES["AIP005"], why + _policy_ref(p),
                           "If it is true, tick it in the description (change `[ ]` to `[x]`). If it is "
                           "not true yet, fix what it asks for first."))

    clean_body = _strip_template(body)
    for fb in p.forbid:
        if fb.severity == "off":
            continue
        m = fb.pattern.search(clean_body)
        if m:
            line = clean_body[clean_body.rfind("\n", 0, m.start()) + 1:].split("\n", 1)[0].strip()
            out.append(Finding("AIP007", fb.severity, "pull request", CODES["AIP007"],
                               f"The description contains {_q(line)}. {fb.why}{_policy_ref(p)}",
                               fb.fix or "Edit the description and remove it."))

    if p.forbid_ai_on_labels and says_ai:
        if pr.linked_issue_labels is None:
            report.notes.append("Linked issues were not looked up (no GitHub token), so the "
                                f"{', '.join(map(_q, p.forbid_ai_on_labels))} rule was not checked.")
        else:
            banned = {lbl.lower() for lbl in p.forbid_ai_on_labels}
            for issue, labels in pr.linked_issue_labels.items():
                bad = [lbl for lbl in labels if lbl.lower() in banned]
                if bad:
                    out.append(Finding(
                        "AIP008", "error", "pull request", CODES["AIP008"],
                        f"This pull request shows AI use and fixes issue {issue}, which is labelled "
                        f"{_q(bad[0])}. {p.project} does not allow AI tools on those issues: they are "
                        f"kept for people learning the codebase.{_policy_ref(p)}",
                        "Pick an issue without that label for AI-assisted work, or redo this one "
                        "without AI tools.",
                    ))
    return out


_AI_CLAIM = re.compile(
    r"(?i)\b(use|uses|used|using|with (the )?help of|help from|assisted by|generated (with|by)|written (with|by)|"
    r"drafted (with|by)|created (with|by))\b[^.\n]{0,40}?\b(an? )?(ai|llm|claude|copilot|chatgpt|codex|"
    r"gemini|cursor|aider|devin)\b"
)
_NEGATION = re.compile(r"(?i)\b(no|not|never|without|didn't|did not|haven't|have not)\b[^.\n]{0,30}$")


def _claims_ai(text: str) -> bool:
    """True when the description says, in so many words, that AI was used."""
    for m in _AI_CLAIM.finditer(text):
        before = text[max(0, m.start() - 40):m.start()]
        if not _NEGATION.search(before) and not _NEGATION.search(m.group(0)):
            return True
    return False


def run(policy: Policy, commits: list[Commit], pr: PullRequest | None = None) -> Report:
    report = Report(policy, pr=pr)
    if pr is not None and pr.author and pr.author.lower() in policy.skip_authors:
        report.notes.append(f"Skipped: {pr.author} is listed in [ai] skip_authors.")
        return report
    for c in commits:
        if _skipped(c, policy):
            report.skipped.append(c)
            continue
        c.signals = detect(c, policy)
        report.commits.append(c)
        report.findings.extend(check_commit(c, policy))
    if pr is not None:
        report.findings.extend(check_pr(report))
    return report
