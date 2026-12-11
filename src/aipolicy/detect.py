"""Spot signs that a commit was made with an AI tool.

A commit counts as AI-assisted when it carries the policy's own trailer
(for example Assisted-by), names a known AI identity in another trailer or
as author/committer, or has a footer an AI tool writes ("Generated with
Claude Code"). AI use that leaves no mark cannot be seen; for that, a
pull-request template question ([[pr.choice]]) is the tool.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import Policy
from .trailers import Message, Trailer

# (tool, pattern matched against "Name <email>" or a bot login).
# Kept to identities that only AI tools use, so a person called Claude or
# Devin is not mistaken for a bot.
KNOWN_IDENTITIES: list[tuple[str, re.Pattern[str]]] = [
    ("Claude", re.compile(r"(?i)noreply@anthropic\.com|^claude\[bot\]|^claude code\b")),
    ("GitHub Copilot", re.compile(
        r"(?i)\+copilot@users\.noreply\.github\.com|^copilot(-swe-agent)?(\[bot\])?\b(?! [a-z])|^github copilot\b")),
    ("Cursor", re.compile(r"(?i)cursoragent@cursor\.com|^cursor agent\b|^cursor\[bot\]")),
    ("OpenAI Codex", re.compile(
        r"(?i)noreply@openai\.com|^chatgpt-codex-connector|^(openai )?codex( cli)?\s*(<|$|\[bot\])")),
    ("Gemini", re.compile(r"(?i)^gemini-code-assist|^gemini( cli| code assist)?\s*(<|$)|gemini-cli@google\.com")),
    ("Aider", re.compile(r"(?i)noreply@aider\.chat|\(aider\)|^aider\b")),
    ("Devin", re.compile(r"(?i)devin-ai-integration")),
    ("Jules", re.compile(r"(?i)google-labs-jules")),
    ("Amazon Q", re.compile(r"(?i)amazon-q-developer")),
    ("OpenHands", re.compile(r"(?i)openhands@all-hands\.dev|^openhands-agent")),
    ("Sweep", re.compile(r"(?i)sweep-ai\[bot\]")),
]

KNOWN_FOOTERS: list[tuple[str, re.Pattern[str]]] = [
    ("Claude", re.compile(r"(?im)^[^\w\n]*generated (with|by) \[?claude( code)?\b")),
    ("GitHub Copilot", re.compile(r"(?im)^[^\w\n]*generated (with|by) \[?(github )?copilot\b")),
    ("Cursor", re.compile(r"(?im)^[^\w\n]*generated (with|by) \[?cursor\b")),
    ("OpenAI Codex", re.compile(r"(?im)^[^\w\n]*generated (with|by) \[?(openai )?(codex|chatgpt)\b")),
    ("Gemini", re.compile(r"(?im)^[^\w\n]*generated (with|by) \[?gemini\b")),
    ("Aider", re.compile(r"(?i)^aider: ")),
]

TRAILERS_THAT_NAME_PEOPLE = (
    "co-authored-by", "co-developed-by", "signed-off-by", "helped-by",
    "reviewed-by", "suggested-by", "generated-by", "assisted-by", "authored-by",
)


@dataclass(frozen=True)
class Signal:
    kind: str  # "policy-trailer", "trailer", "footer", "author", "committer"
    tool: str
    text: str
    trailer: Trailer | None = None


@dataclass
class Commit:
    sha: str
    message: Message
    author: str = ""  # "Name <email>"
    committer: str = ""
    login: str = ""  # GitHub login of the author, when known
    signals: list[Signal] = field(default_factory=list)

    @property
    def short(self) -> str:
        return self.sha[:9] if self.sha else "(message)"

    @property
    def ai(self) -> bool:
        return bool(self.signals)


def identify(who: str, policy: Policy) -> str | None:
    who = who.strip()
    for tool, pat in KNOWN_IDENTITIES:
        if pat.search(who):
            return tool
    for pat in policy.extra_identities:
        if pat.search(who):
            return "an AI tool"
    return None


def detect(commit: Commit, policy: Policy) -> list[Signal]:
    msg = commit.message
    found: list[Signal] = []
    for t in msg.trailers:
        if t.is_(policy.trailer):
            if any(t.value.lower().startswith(x) for x in policy.exempt_tools):
                continue  # deterministic tooling the policy exempts
            found.append(Signal("policy-trailer", t.value or "an AI tool", t.line, t))
        elif t.key.lower() in TRAILERS_THAT_NAME_PEOPLE or t.key.lower().endswith("-by"):
            tool = identify(t.value, policy)
            if tool:
                found.append(Signal("trailer", tool, t.line, t))
    full = f"{msg.subject}\n\n{msg.body}"
    for tool, pat in KNOWN_FOOTERS:
        m = pat.search(full)
        if m:
            line = full[m.start():].split("\n", 1)[0].strip()
            found.append(Signal("footer", tool, line))
    for pat in policy.extra_footers:
        m = pat.search(full)
        if m:
            found.append(Signal("footer", "an AI tool", full[m.start():].split("\n", 1)[0].strip()))
    for kind, who in (("author", commit.author), ("author", commit.login), ("committer", commit.committer)):
        if who:
            tool = identify(who, policy)
            if tool and not any(s.kind in ("author", "committer") and s.tool == tool for s in found):
                found.append(Signal(kind, tool, who))
    return found
