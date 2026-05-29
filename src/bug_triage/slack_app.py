"""Slack Bolt entrypoint (Socket Mode).

Per message in the configured channel:
  1. Optionally describe screenshots via Claude vision.
  2. Fetch recent SNP bugs and rank similarity.
  3. Reply in thread with either a duplicate-card (Link/Create buttons) or
     a draft-card (Create button).
  4. On button click: create a real Jira ticket OR comment on an existing
     ticket, then update the original reply with a confirmation card.

State is held in an in-memory cache keyed by the bot's reply timestamp.
A process restart loses pending interactions — acceptable for a hackathon.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Any, Optional

import httpx
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .analyzer import Draft, draft_new_ticket
from .blocks import (
    build_created_blocks,
    build_draft_blocks,
    build_error_blocks,
    build_linked_blocks,
    build_similar_blocks,
)
from .config import Config
from .jira_client import comment_on_ticket, create_bug_ticket
from .jira_client import make_client as make_jira_client
from .jira_search import (
    SimilarityCandidate,
    fetch_recent_bugs,
    make_jira_url,
    rank_similarity,
)
from .llm import ClaudeLLM, make_anthropic_client, make_bedrock_client
from .vision import SUPPORTED_MEDIA_TYPES, describe_image_bytes

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("bug-triage-slack")


# ---------- In-memory pending-interaction cache ----------


@dataclass
class Pending:
    """Data we need to act on a button click."""

    unified_text: str
    draft: Draft
    top_candidate: Optional[SimilarityCandidate]
    reporter_user_id: str


_PENDING: dict[str, Pending] = {}


# ---------- Helpers ----------


def _build_llm(config: Config) -> ClaudeLLM:
    if config.llm_provider == "bedrock":
        client = make_bedrock_client(config.aws_region)
    else:
        client = make_anthropic_client(config.anthropic_api_key)
    return ClaudeLLM(client=client, model=config.anthropic_model)


def _validate_slack_config(config: Config) -> None:
    missing = [
        name
        for name, val in (
            ("SLACK_BOT_TOKEN", config.slack_bot_token),
            ("SLACK_APP_TOKEN", config.slack_app_token),
            ("SLACK_CHANNEL_ID", config.slack_channel_id),
        )
        if not val
    ]
    if missing:
        raise RuntimeError(
            "Missing Slack env vars: "
            + ", ".join(missing)
            + ". See docs/slack-setup.md for how to create a Slack app."
        )


def _download_slack_file(url_private: str, bot_token: str) -> bytes:
    resp = httpx.get(
        url_private,
        headers={"Authorization": f"Bearer {bot_token}"},
        timeout=30.0,
        follow_redirects=True,
    )
    resp.raise_for_status()
    return resp.content


def _build_unified_text(
    text: str, files: list[dict], llm: ClaudeLLM, bot_token: str
) -> str:
    text = (text or "").strip()
    described: list[str] = []
    for f in files:
        mt = f.get("mimetype", "")
        if mt not in SUPPORTED_MEDIA_TYPES:
            continue
        try:
            blob = _download_slack_file(f["url_private"], bot_token)
            desc = describe_image_bytes(blob, mt, llm, surrounding_text=text or None)
            described.append(f"[Screenshot: {f.get('name', 'image')}]\n{desc}")
        except Exception as e:  # noqa: BLE001
            log.warning("failed to describe %s: %s", f.get("name"), e)
    pieces = [p for p in [text, *described] if p]
    return "\n\n".join(pieces)


# ---------- Bolt app ----------


def build_app(config: Config) -> App:
    app = App(token=config.slack_bot_token)
    llm = _build_llm(config)
    jira = make_jira_client(
        config.atlassian_base_url,
        config.atlassian_user_email,
        config.atlassian_api_token,
    )

    @app.event("message")
    def handle_message(event: dict[str, Any], say, logger) -> None:
        # Filter: only the configured channel
        if event.get("channel") != config.slack_channel_id:
            return
        # Ignore bots and edits/deletes
        if event.get("bot_id"):
            return
        subtype = event.get("subtype")
        if subtype and subtype not in (None, "file_share"):
            return
        # Don't loop on our own thread replies
        if event.get("thread_ts") and event.get("thread_ts") != event.get("ts"):
            return

        text = event.get("text", "") or ""
        files = event.get("files") or []
        if not text.strip() and not files:
            return

        # Optional keyword filter (mimics a Workflow Builder "contains" trigger).
        if config.slack_trigger_keywords:
            haystack = text.lower()
            if not any(kw in haystack for kw in config.slack_trigger_keywords):
                logger.info("skipping: no trigger keyword in text (%r)", text[:60])
                return

        logger.info("received: text=%r files=%d", text[:60], len(files))

        # 1. Build unified text (text + screenshot descriptions)
        try:
            unified = _build_unified_text(text, files, llm, config.slack_bot_token)
        except Exception as e:  # noqa: BLE001
            logger.error("vision pipeline failed: %s", e)
            say(
                blocks=build_error_blocks(f"Couldn't process the report: {e}"),
                text="Error",
                thread_ts=event["ts"],
            )
            return
        if not unified:
            return

        # 2. Similarity search
        try:
            existing = fetch_recent_bugs(
                jira, config.jira_project_key, config.recent_bugs_limit
            )
            candidates = rank_similarity(
                unified, existing, llm, base_url=config.atlassian_base_url
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("similarity search failed (continuing as new): %s", e)
            candidates = []

        top = candidates[0] if candidates else None

        # 3. Always also draft, so "Create" works regardless of branch
        try:
            draft = draft_new_ticket(unified, flow_context=None, llm=llm)
        except Exception as e:  # noqa: BLE001
            logger.error("draft failed: %s", e)
            say(
                blocks=build_error_blocks(f"Couldn't draft a ticket: {e}"),
                text="Error",
                thread_ts=event["ts"],
            )
            return

        # 4. Reply with the right card
        if top and top.score >= config.similarity_threshold:
            blocks = build_similar_blocks(top, draft, message_ts="placeholder")
            fallback = f"Looks like {top.key}: {top.summary}"
        else:
            blocks = build_draft_blocks(draft, message_ts="placeholder")
            fallback = f"Draft ticket: {draft.summary}"

        result = say(blocks=blocks, text=fallback, thread_ts=event["ts"])
        reply_ts = result["ts"]

        # Re-render with the real ts in button values, so callbacks can find pending state
        if top and top.score >= config.similarity_threshold:
            blocks = build_similar_blocks(top, draft, message_ts=reply_ts)
        else:
            blocks = build_draft_blocks(draft, message_ts=reply_ts)
        app.client.chat_update(
            channel=event["channel"], ts=reply_ts, blocks=blocks, text=fallback
        )

        # Stash data for button handlers
        _PENDING[reply_ts] = Pending(
            unified_text=unified,
            draft=draft,
            top_candidate=top
            if (top and top.score >= config.similarity_threshold)
            else None,
            reporter_user_id=event.get("user", ""),
        )

    @app.action("link_existing")
    def handle_link(ack, body, client, logger) -> None:
        ack()
        msg_ts = body["message"]["ts"]
        pending = _PENDING.pop(msg_ts, None)
        if not pending or not pending.top_candidate:
            client.chat_postMessage(
                channel=body["channel"]["id"],
                thread_ts=body["message"].get("thread_ts") or msg_ts,
                text="⚠️ Sorry, I lost the context for this report. Please re-post it.",
            )
            return

        cand = pending.top_candidate
        slack_user = body["user"]["id"]
        comment = (
            f"Linked from Slack by <@{slack_user}>:\n\n"
            f"{{quote}}\n{pending.unified_text[:1500]}\n{{quote}}"
        )
        try:
            comment_on_ticket(jira, cand.key, comment)
        except Exception as e:  # noqa: BLE001
            logger.error("comment failed: %s", e)
            client.chat_postMessage(
                channel=body["channel"]["id"],
                thread_ts=body["message"].get("thread_ts") or msg_ts,
                text=f"⚠️ Failed to comment on {cand.key}: {e}",
            )
            return

        new_blocks = build_linked_blocks(cand.key, cand.url, cand.summary)
        client.chat_update(
            channel=body["channel"]["id"],
            ts=msg_ts,
            blocks=new_blocks,
            text=f"Linked to {cand.key}",
        )

    @app.action("create_new")
    def handle_create(ack, body, client, logger) -> None:
        ack()
        msg_ts = body["message"]["ts"]
        pending = _PENDING.pop(msg_ts, None)
        if not pending:
            client.chat_postMessage(
                channel=body["channel"]["id"],
                thread_ts=body["message"].get("thread_ts") or msg_ts,
                text="⚠️ Sorry, I lost the context for this report. Please re-post it.",
            )
            return

        slack_user = body["user"]["id"]
        full_description = (
            f"{pending.draft.description}\n\n---\n"
            f"_Reported by <@{slack_user}> via Slack._\n"
            f"_Original report:_\n\n{{quote}}\n{pending.unified_text[:1500]}\n{{quote}}"
        )
        try:
            ticket = create_bug_ticket(
                jira,
                config.atlassian_base_url,
                config.jira_project_key,
                config.jira_issue_type,
                pending.draft.summary,
                full_description,
            )
        except Exception as e:  # noqa: BLE001
            logger.error("create failed: %s", e)
            client.chat_postMessage(
                channel=body["channel"]["id"],
                thread_ts=body["message"].get("thread_ts") or msg_ts,
                text=f"⚠️ Failed to create ticket: {e}",
            )
            return

        new_blocks = build_created_blocks(ticket.key, ticket.url, pending.draft.summary)
        client.chat_update(
            channel=body["channel"]["id"],
            ts=msg_ts,
            blocks=new_blocks,
            text=f"Created {ticket.key}",
        )

    return app


def main() -> int:
    try:
        config = Config.from_env()
        _validate_slack_config(config)
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    app = build_app(config)
    handler = SocketModeHandler(app, config.slack_app_token)
    log.info(
        "bug-triage-slack starting… channel=%s provider=%s model=%s",
        config.slack_channel_id,
        config.llm_provider,
        config.anthropic_model,
    )
    handler.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
