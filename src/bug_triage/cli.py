"""bug-triage CLI entrypoint.

Default: analyze a bug report and either point at a similar existing Jira
ticket OR propose a new one (with description + goal).

Use --create to actually create the proposed ticket in Jira.
Use --link SNP-XXX to comment-link the report onto an existing ticket.
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path
from typing import Optional

from atlassian import Jira

from .analyzer import Draft, draft_new_ticket
from .config import Config
from .jira_client import comment_on_ticket, create_bug_ticket, make_client
from .jira_search import (
    SimilarityCandidate,
    fetch_recent_bugs,
    rank_similarity,
)
from .llm import (
    ClaudeLLM,
    VerboseLLM,
    make_anthropic_client,
    make_bedrock_client,
)
from .vision import describe_image_file


def _build_llm(config: Config, verbose: bool = False) -> ClaudeLLM | VerboseLLM:
    if config.llm_provider == "bedrock":
        client = make_bedrock_client(config.aws_region)
    else:
        client = make_anthropic_client(config.anthropic_api_key)
    llm: ClaudeLLM | VerboseLLM = ClaudeLLM(client=client, model=config.anthropic_model)
    if verbose:
        llm = VerboseLLM(llm)
    return llm


# --------- ANSI helpers (auto-disabled when not a TTY) ---------


def _supports_color() -> bool:
    return sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def _bold(t: str) -> str:
    return _c("1", t)


def _green(t: str) -> str:
    return _c("32", t)


def _yellow(t: str) -> str:
    return _c("33", t)


def _cyan(t: str) -> str:
    return _c("36", t)


def _dim(t: str) -> str:
    return _c("2", t)


# --------- Output formatters ---------


def _print_similar(
    top: SimilarityCandidate,
    others: list[SimilarityCandidate],
    threshold: float,
    cmd_to_link: str,
    cmd_to_create: str,
) -> None:
    pct = int(round(top.score * 100))
    print()
    print(_bold(_green(f"🔎 SIMILAR TICKET FOUND: {top.key}  ({pct}% match)")))
    print()
    print(f"  {_bold('Title:')} {top.summary}")
    print(f"  {_bold('URL:')}   {top.url}")
    print(f"  {_bold('Why:')}   {top.reason}")
    print()
    if others:
        print(_dim("  Other candidates considered:"))
        for c in others[:3]:
            other_pct = int(round(c.score * 100))
            print(_dim(f"    - {c.key}  ({other_pct}%)  {c.summary[:70]}"))
        print()
    print(f"  {_bold('To link this report')} as a comment on {top.key}, run:")
    print(f"    {_cyan(cmd_to_link)}")
    print()
    print(f"  {_bold('Or create a new ticket anyway')} (probably a duplicate):")
    print(f"    {_cyan(cmd_to_create)}")
    print()
    print(_dim(f"  (similarity threshold: {threshold:.2f})"))


def _print_draft(
    draft: Draft,
    candidates: list[SimilarityCandidate],
    threshold: float,
    cmd_to_create: str,
) -> None:
    print()
    print(_bold(_yellow("📝 NO SIMILAR TICKETS FOUND. SUGGESTED NEW TICKET:")))
    print()
    print(f"  {_bold('Summary:')}         {draft.summary}")
    services = ", ".join(draft.likely_services) or _dim("unknown")
    print(f"  {_bold('Likely services:')} {services}")
    print()
    print(_bold("  Description:"))
    indented = textwrap.indent(draft.description.strip(), "    ")
    print(indented)
    print()
    if candidates:
        print(_dim("  Closest non-matching candidates (below threshold):"))
        for c in candidates[:3]:
            pct = int(round(c.score * 100))
            print(_dim(f"    - {c.key}  ({pct}%)  {c.summary[:70]}"))
        print()
    print(f"  {_bold('To create this ticket in Jira')}, run:")
    print(f"    {_cyan(cmd_to_create)}")
    print()
    print(_dim(f"  (similarity threshold: {threshold:.2f})"))


# --------- Pipeline ---------


def _build_unified_text(text: str, image: Optional[str], llm: ClaudeLLM) -> str:
    text = (text or "").strip()
    if image:
        print(_dim(f"  Describing screenshot: {image}…"), file=sys.stderr)
        desc = describe_image_file(image, llm, surrounding_text=text or None)
        if text:
            return f"{text}\n\n[Screenshot: {Path(image).name}]\n{desc}"
        return f"[Screenshot: {Path(image).name}]\n{desc}"
    if not text:
        raise ValueError("No bug text provided. Pass text as the positional argument.")
    return text


def _analyze(
    config: Config,
    jira: Jira,
    llm: ClaudeLLM,
    unified: str,
) -> tuple[list[SimilarityCandidate], Draft]:
    print(_dim("  Fetching recent SNP bugs…"), file=sys.stderr)
    existing = fetch_recent_bugs(
        jira, config.jira_project_key, config.recent_bugs_limit
    )
    print(_dim(f"  Got {len(existing)} bugs. Ranking similarity…"), file=sys.stderr)

    candidates = rank_similarity(
        unified, existing, llm, base_url=config.atlassian_base_url
    )

    print(_dim("  Drafting a new-ticket proposal…"), file=sys.stderr)
    draft = draft_new_ticket(unified, flow_context=None, llm=llm)
    return candidates, draft


# --------- Subcommands ---------


def _run_analyze(args: argparse.Namespace, config: Config) -> int:
    llm = _build_llm(config, verbose=args.verbose)
    jira = make_client(
        config.atlassian_base_url,
        config.atlassian_user_email,
        config.atlassian_api_token,
    )

    unified = _build_unified_text(args.text, args.image, llm)
    candidates, draft = _analyze(config, jira, llm, unified)

    top = candidates[0] if candidates else None
    quoted_text = _shell_quote(args.text or "")

    if args.verbose:
        # Show every candidate with its score
        print()
        print(_bold("All similarity scores (descending):"))
        for c in candidates:
            pct = int(round(c.score * 100))
            print(f"  {pct:3d}%  {c.key:<10}  {c.summary[:80]}")
        # Show the draft even when we matched a duplicate
        print()
        print(_bold("Draft (would be used if 'Create new anyway' is chosen):"))
        print(f"  Summary:         {draft.summary}")
        services = ", ".join(draft.likely_services) or "(none)"
        print(f"  Likely services: {services}")
        print("  Description:")
        print(textwrap.indent(draft.description.strip(), "    "))

    if top and top.score >= config.similarity_threshold:
        cmd_link = f"python -m bug_triage.cli {quoted_text} --link {top.key}"
        cmd_create = f"python -m bug_triage.cli {quoted_text} --create"
        _print_similar(
            top=top,
            others=candidates[1:],
            threshold=config.similarity_threshold,
            cmd_to_link=cmd_link,
            cmd_to_create=cmd_create,
        )
    else:
        cmd_create = f"python -m bug_triage.cli {quoted_text} --create"
        _print_draft(
            draft=draft,
            candidates=candidates,
            threshold=config.similarity_threshold,
            cmd_to_create=cmd_create,
        )
    return 0


def _run_create(args: argparse.Namespace, config: Config) -> int:
    llm = _build_llm(config, verbose=args.verbose)
    jira = make_client(
        config.atlassian_base_url,
        config.atlassian_user_email,
        config.atlassian_api_token,
    )

    unified = _build_unified_text(args.text, args.image, llm)
    print(_dim("  Drafting ticket…"), file=sys.stderr)
    draft = draft_new_ticket(unified, flow_context=None, llm=llm)

    full_description = (
        f"{draft.description}\n\n---\n"
        f"_Created via bug-triage CLI._\n"
        f"_Original report:_\n\n> {unified[:1500]}"
    )

    if args.dry_run:
        print()
        print(_yellow("DRY RUN — would create the following ticket:"))
        print()
        print(f"  {_bold('Project:')}    {config.jira_project_key}")
        print(f"  {_bold('Issue type:')} {config.jira_issue_type}")
        print(f"  {_bold('Summary:')}    {draft.summary}")
        services = ", ".join(draft.likely_services) or "(none)"
        print(f"  {_bold('Services:')}   {services}")
        print()
        print(_bold("  Description:"))
        print(textwrap.indent(full_description, "    "))
        return 0

    print(_dim("  Creating ticket in Jira…"), file=sys.stderr)
    ticket = create_bug_ticket(
        jira,
        config.atlassian_base_url,
        config.jira_project_key,
        config.jira_issue_type,
        draft.summary,
        full_description,
    )
    print()
    print(_bold(_green(f"✅ Created {ticket.key}")))
    print(f"   {ticket.url}")
    print()
    return 0


def _run_link(args: argparse.Namespace, config: Config) -> int:
    llm = _build_llm(config, verbose=args.verbose)
    jira = make_client(
        config.atlassian_base_url,
        config.atlassian_user_email,
        config.atlassian_api_token,
    )

    unified = _build_unified_text(args.text, args.image, llm)
    body = f"Linked from bug-triage CLI:\n\n{{quote}}\n{unified[:1500]}\n{{quote}}"

    if args.dry_run:
        print()
        print(_yellow(f"DRY RUN — would post the following comment on {args.link}:"))
        print()
        print(textwrap.indent(body, "    "))
        return 0

    print(_dim(f"  Adding comment to {args.link}…"), file=sys.stderr)
    comment_on_ticket(jira, args.link, body)
    url = f"{config.atlassian_base_url.rstrip('/')}/browse/{args.link}"
    print()
    print(_bold(_green(f"✅ Linked to {args.link}")))
    print(f"   {url}")
    print()
    return 0


# --------- Entrypoint ---------


def _shell_quote(s: str) -> str:
    """Basic single-quote shell-escape for printing example commands."""
    if not s:
        return '""'
    if all(c.isalnum() or c in "-_./" for c in s):
        return s
    return "'" + s.replace("'", "'\\''") + "'"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bug-triage",
        description=(
            "Analyze a bug report. Either link to a similar existing Jira "
            "ticket, or propose a new one (with description + goal)."
        ),
    )
    parser.add_argument(
        "text",
        nargs="?",
        default="",
        help="Bug description (text). Optional if --image is given.",
    )
    parser.add_argument(
        "--image",
        "-i",
        help="Path to a screenshot (png/jpg/gif/webp) describing the bug.",
    )
    parser.add_argument(
        "--create",
        action="store_true",
        help="Actually create the proposed ticket in Jira.",
    )
    parser.add_argument(
        "--link",
        metavar="SNP-XXX",
        help="Comment-link the report onto an existing Jira ticket.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="With --create or --link: print what would happen, don't write to Jira.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Log every LLM prompt/response to stderr and show all candidates with scores.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.create and args.link:
        parser.error("--create and --link are mutually exclusive.")

    try:
        config = Config.from_env()
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    try:
        if args.create:
            return _run_create(args, config)
        if args.link:
            return _run_link(args, config)
        return _run_analyze(args, config)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as e:  # noqa: BLE001 — surface real error to user
        print(f"❌ {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
