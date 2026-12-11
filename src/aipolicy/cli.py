"""Command line: aipolicy check | commit-msg | explain | presets."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__, config, report, rules, sources
from .detect import Commit

EXIT_OK, EXIT_FINDINGS, EXIT_USAGE = 0, 1, 2


def _policy(args) -> config.Policy:
    path = Path(args.config) if args.config else None
    if path is None and not args.preset:
        path = config.find_config(Path.cwd())
    return config.load(path, args.preset)


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", help="policy file (default: .github/ai-policy.toml, ai-policy.toml or .ai-policy.toml)")
    p.add_argument("--preset", help=f"built-in policy: {', '.join(config.preset_names())}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="aipolicy",
        description="Check commits and pull requests against a project's AI-contribution policy.",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="check a range of commits and, optionally, a pull request description")
    _common(c)
    c.add_argument("range", nargs="?", help="git revision range, e.g. origin/main..HEAD")
    c.add_argument("--pr-body", metavar="FILE", help="pull request description to check ('-' for stdin)")
    c.add_argument("--github", action="store_true",
                   help="read the commits and pull request of the current GitHub Actions run")
    c.add_argument("--format", choices=sorted(report.FORMATS), default=None,
                   help="output format (default: github with --github, else text)")
    c.add_argument("--summary", metavar="FILE", help="also write a Markdown summary to FILE")
    c.add_argument("--strict", action="store_true", help="fail on warnings too")

    m = sub.add_parser("commit-msg", help="check one commit message (for a git commit-msg hook)")
    _common(m)
    m.add_argument("file", help="the commit message file git passes to the hook")

    e = sub.add_parser("explain", help="print the configured policy in plain words")
    _common(e)

    sub.add_parser("presets", help="list built-in policies")
    return ap


def _exit_code(r: rules.Report, strict: bool) -> int:
    if r.errors or (strict and r.warnings):
        return EXIT_FINDINGS
    return EXIT_OK


def cmd_check(args) -> int:
    policy = _policy(args)
    pr = None
    if args.github:
        event, token, repo, api = sources.github_env()
        if event is None:
            raise sources.SourceError("--github needs GITHUB_EVENT_PATH; it is set inside GitHub Actions.")
        commits, pr = sources.from_github_event(event, token, repo, api,
                                                need_labels=bool(policy.forbid_ai_on_labels))
    else:
        if not args.range and not args.pr_body:
            raise sources.SourceError("Give a revision range (e.g. origin/main..HEAD), --pr-body, or --github.")
        commits = sources.git_range(args.range) if args.range else []
    if args.pr_body:
        body = sys.stdin.read() if args.pr_body == "-" else Path(args.pr_body).read_text("utf-8")
        pr = rules.PullRequest(body=body) if pr is None else rules.PullRequest(
            body, pr.number, pr.author, pr.linked_issue_labels)
    r = rules.run(policy, commits, pr)
    fmt = args.format or ("github" if args.github else "text")
    print(report.FORMATS[fmt](r))
    summary = args.summary or (os.environ.get("GITHUB_STEP_SUMMARY") if args.github else None)
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(report.markdown(r))
    return _exit_code(r, args.strict)


def cmd_commit_msg(args) -> int:
    policy = _policy(args)
    commit: Commit = sources.message_file(Path(args.file))
    r = rules.run(policy, [commit])
    if r.findings:
        print(report.text(r), file=sys.stderr)
    return _exit_code(r, False)


def _safe_stdout(utf8: bool) -> None:
    """Never crash on a commit message the console cannot show (cp1252 on
    Windows). GitHub Actions reads workflow commands as UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if utf8:
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _safe_stdout(utf8=getattr(args, "github", False))
    try:
        if args.cmd == "presets":
            print("\n".join(config.preset_names()))
            return EXIT_OK
        if args.cmd == "explain":
            print(report.explain(_policy(args)))
            return EXIT_OK
        if args.cmd == "commit-msg":
            return cmd_commit_msg(args)
        return cmd_check(args)
    except (config.ConfigError, sources.SourceError, OSError) as exc:
        print(f"aipolicy: {exc}", file=sys.stderr)
        return EXIT_USAGE
