"""Load a policy file (TOML), optionally on top of a built-in preset."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

SEVERITIES = ("error", "warning", "off")
DEFAULT_PATHS = (".github/ai-policy.toml", "ai-policy.toml", ".ai-policy.toml")

# Words that, in a pull request description, count as saying that AI was (or
# was not) used. Saying "no AI was used" is also a disclosure, so negations
# are deliberately accepted.
DEFAULT_DISCLOSURE_PATTERNS = (
    r"(?i)\bassisted[- ]by\b",
    r"(?i)\b(ai|llm)s?\b",
    r"(?i)\b(ai|llm|machine)[- ](assisted|generated|written|tools?)\b",
    r"(?i)\b(claude|copilot|chatgpt|gpt-?\d|codex|gemini|cursor|aider|devin|"
    r"windsurf|cody|tabnine|amazon q|jules|kiro|opencode|qwen|deepseek|mistral|llama)\b",
    r"(?i)\blarge language model",
)


class ConfigError(Exception):
    """The policy file is missing or does not make sense."""


@dataclass
class Checkbox:
    text: str
    when: str = "always"  # "always" or "ai-detected"
    severity: str = "error"
    why: str = ""


@dataclass
class Choice:
    """A group of template checkboxes of which exactly one must be ticked."""

    options: list[str]
    ai_option: str | None = None  # ticking this one means AI was used
    severity: str = "error"
    why: str = ""


@dataclass
class Forbid:
    pattern: re.Pattern[str]
    why: str
    fix: str = ""
    severity: str = "error"


@dataclass
class Policy:
    project: str = "This project"
    policy_url: str = ""
    # commits
    trailer: str = "Assisted-by"
    trailer_required: bool = True
    trailer_pattern: re.Pattern[str] | None = None
    trailer_describes: str = "the tool and the model"
    trailer_example: str = "Assisted-by: Claude Code (claude-opus-4-5)"
    not_accepted: list[str] = field(default_factory=lambda: ["Co-authored-by"])
    exempt_tools: list[str] = field(default_factory=list)
    commit_severity: str = "error"
    # pull request
    disclosure_required: bool = True
    disclosure_patterns: list[re.Pattern[str]] = field(default_factory=list)
    disclosure_severity: str = "error"
    checkboxes: list[Checkbox] = field(default_factory=list)
    choices: list[Choice] = field(default_factory=list)
    forbid: list[Forbid] = field(default_factory=list)
    forbid_ai_on_labels: list[str] = field(default_factory=list)
    # AI detection
    extra_identities: list[re.Pattern[str]] = field(default_factory=list)
    extra_footers: list[re.Pattern[str]] = field(default_factory=list)
    skip_authors: list[str] = field(default_factory=list)
    source: str = ""


def preset_names() -> list[str]:
    files = resources.files("aipolicy").joinpath("presets").iterdir()
    return sorted(f.name[:-5] for f in files if f.name.endswith(".toml"))


def load_preset(name: str) -> dict:
    if name not in preset_names():
        raise ConfigError(
            f"There is no preset called {name!r}. Available presets: {', '.join(preset_names())}."
        )
    text = resources.files("aipolicy").joinpath("presets", f"{name}.toml").read_text("utf-8")
    return tomllib.loads(text)


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def find_config(start: Path) -> Path | None:
    for rel in DEFAULT_PATHS:
        path = start / rel
        if path.is_file():
            return path
    return None


def load(path: Path | None = None, preset: str | None = None) -> Policy:
    """Build a Policy from a file, a preset name, or both (the file wins)."""
    data: dict = {}
    source = []
    file_data: dict = {}
    if path is not None:
        try:
            file_data = tomllib.loads(Path(path).read_text("utf-8"))
        except FileNotFoundError:
            raise ConfigError(f"The policy file {path} does not exist.") from None
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"The policy file {path} is not valid TOML: {exc}") from None
        source.append(str(path))
    preset = preset or file_data.pop("preset", None)
    if preset:
        data = load_preset(preset)
        source.insert(0, f"preset {preset}")
    if not preset and path is None:
        raise ConfigError(
            "No policy found. Add .github/ai-policy.toml to the repository or pass --preset "
            f"({', '.join(preset_names())})."
        )
    data = _merge(data, file_data)
    policy = _build(data)
    policy.source = " + ".join(source)
    return policy


def _severity(value: object, where: str) -> str:
    value = str(value).lower()
    if value not in SEVERITIES:
        raise ConfigError(f"{where}: severity must be one of {', '.join(SEVERITIES)}, not {value!r}.")
    return value


def _regex(value: object, where: str) -> re.Pattern[str]:
    try:
        return re.compile(str(value))
    except re.error as exc:
        raise ConfigError(f"{where}: {value!r} is not a valid regular expression ({exc}).") from None


_KNOWN = {
    "": {"project", "policy_url", "commits", "pr", "ai", "preset"},
    "commits": {
        "trailer", "trailer_required", "trailer_pattern", "trailer_describes",
        "trailer_example", "not_accepted", "exempt_tools", "severity",
    },
    "pr": {
        "disclosure_required", "disclosure_patterns", "severity", "checkbox",
        "choice", "forbid", "forbid_ai_on_labels",
    },
    "ai": {"identities", "footers", "skip_authors"},
}


def _check_keys(table: dict, name: str) -> None:
    unknown = set(table) - _KNOWN[name]
    if unknown:
        where = f"[{name}]" if name else "the top level"
        raise ConfigError(
            f"Unknown setting(s) in {where}: {', '.join(sorted(unknown))}. "
            f"Known settings: {', '.join(sorted(_KNOWN[name]))}."
        )


def _build(data: dict) -> Policy:
    _check_keys(data, "")
    commits = data.get("commits", {})
    pr = data.get("pr", {})
    ai = data.get("ai", {})
    _check_keys(commits, "commits")
    _check_keys(pr, "pr")
    _check_keys(ai, "ai")

    p = Policy()
    p.project = data.get("project", p.project)
    p.policy_url = data.get("policy_url", "")

    p.trailer = commits.get("trailer", p.trailer).rstrip(":")
    p.trailer_required = bool(commits.get("trailer_required", p.trailer_required))
    if "trailer_pattern" in commits:
        p.trailer_pattern = _regex(commits["trailer_pattern"], "[commits] trailer_pattern")
    p.trailer_describes = commits.get("trailer_describes", p.trailer_describes)
    p.trailer_example = commits.get("trailer_example", f"{p.trailer}: Claude Code (claude-opus-4-5)")
    p.not_accepted = list(commits.get("not_accepted", p.not_accepted))
    p.exempt_tools = [t.lower() for t in commits.get("exempt_tools", [])]
    p.commit_severity = _severity(commits.get("severity", "error"), "[commits]")

    p.disclosure_required = bool(pr.get("disclosure_required", p.disclosure_required))
    p.disclosure_patterns = [
        _regex(x, "[pr] disclosure_patterns")
        for x in pr.get("disclosure_patterns", DEFAULT_DISCLOSURE_PATTERNS)
    ]
    p.disclosure_severity = _severity(pr.get("severity", "error"), "[pr]")
    for i, cb in enumerate(pr.get("checkbox", [])):
        where = f"[[pr.checkbox]] #{i + 1}"
        if "text" not in cb:
            raise ConfigError(f"{where} needs a 'text' (the checkbox label, or a unique part of it).")
        when = cb.get("when", "always")
        if when not in ("always", "ai-detected"):
            raise ConfigError(f"{where}: 'when' must be \"always\" or \"ai-detected\", not {when!r}.")
        p.checkboxes.append(
            Checkbox(cb["text"], when, _severity(cb.get("severity", "error"), where), cb.get("why", ""))
        )
    for i, ch in enumerate(pr.get("choice", [])):
        where = f"[[pr.choice]] #{i + 1}"
        options = ch.get("options", [])
        if len(options) < 2:
            raise ConfigError(f"{where} needs at least two 'options'.")
        ai_option = ch.get("ai_option")
        if ai_option is not None and ai_option not in options:
            raise ConfigError(f"{where}: 'ai_option' must be one of its 'options'.")
        p.choices.append(
            Choice(list(options), ai_option, _severity(ch.get("severity", "error"), where), ch.get("why", ""))
        )
    for i, fb in enumerate(pr.get("forbid", [])):
        where = f"[[pr.forbid]] #{i + 1}"
        if "pattern" not in fb or "why" not in fb:
            raise ConfigError(f"{where} needs a 'pattern' and a 'why'.")
        p.forbid.append(
            Forbid(_regex(fb["pattern"], where), fb["why"], fb.get("fix", ""),
                   _severity(fb.get("severity", "error"), where))
        )
    p.forbid_ai_on_labels = list(pr.get("forbid_ai_on_labels", []))

    p.extra_identities = [_regex(x, "[ai] identities") for x in ai.get("identities", [])]
    p.extra_footers = [_regex(x, "[ai] footers") for x in ai.get("footers", [])]
    p.skip_authors = [s.lower() for s in ai.get("skip_authors", [])]
    return p
