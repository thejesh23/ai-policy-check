"""Split a commit message into subject, body and trailers the way git does."""

from __future__ import annotations

import re
from dataclasses import dataclass

_TRAILER = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*)[ \t]*:[ \t]?(.*)$")
_SCISSORS = re.compile(r"^# -+ >8 -+$")
_GIT_GENERATED = ("signed-off-by:", "(cherry picked from commit ")


@dataclass(frozen=True)
class Trailer:
    key: str
    value: str
    line: str

    def is_(self, name: str) -> bool:
        return self.key.lower() == name.lower().rstrip(":")


@dataclass
class Message:
    subject: str
    body: str  # everything after the subject, trailers included
    trailers: list[Trailer]


def clean(text: str, strip_comments: bool = False) -> str:
    """Normalise newlines; optionally drop '#' lines like `git commit` does."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if strip_comments:
        out = []
        for line in lines:
            if _SCISSORS.match(line):
                break
            if not line.startswith("#"):
                out.append(line)
        lines = out
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def _paragraphs(text: str) -> list[list[str]]:
    paras, cur = [], []
    for line in text.split("\n"):
        if line.strip():
            cur.append(line)
        elif cur:
            paras.append(cur)
            cur = []
    if cur:
        paras.append(cur)
    return paras


def _parse_block(lines: list[str]) -> list[Trailer] | None:
    """Return the trailers if this paragraph is a trailer block, else None."""
    trailers: list[Trailer] = []
    other = 0
    git_generated = False
    for line in lines:
        if line[:1] in (" ", "\t") and trailers:
            prev = trailers[-1]
            trailers[-1] = Trailer(prev.key, f"{prev.value} {line.strip()}", f"{prev.line}\n{line}")
            continue
        if line.lower().startswith(_GIT_GENERATED):
            git_generated = True
        m = _TRAILER.match(line)
        if m:
            trailers.append(Trailer(m.group(1), m.group(2).strip(), line))
        else:
            other += 1
    if not trailers:
        return None
    if other == 0:
        return trailers
    # git accepts a block that is at least 25% trailers if it has a
    # git-generated one (Signed-off-by, cherry-pick note).
    if git_generated and len(trailers) * 3 >= other:
        return trailers
    return None


def parse(text: str, strip_comments: bool = False) -> Message:
    text = clean(text, strip_comments)
    paras = _paragraphs(text)
    if not paras:
        return Message("", "", [])
    subject = " ".join(s.strip() for s in paras[0])
    body = "\n\n".join("\n".join(p) for p in paras[1:])
    trailers: list[Trailer] = []
    if len(paras) > 1:
        trailers = _parse_block(paras[-1]) or []
    return Message(subject, body, trailers)
