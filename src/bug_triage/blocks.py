"""Slack Block Kit builders.

Four templates:
  - build_similar_blocks: a likely duplicate (Link + Create-anyway buttons)
  - build_draft_blocks: no match found (Create button only)
  - build_linked_blocks: confirmation after Link button was clicked
  - build_created_blocks: confirmation after Create button was clicked
"""

from __future__ import annotations

from typing import List

from .analyzer import Draft
from .jira_search import SimilarityCandidate

# Slack block text limits
_MAX_SECTION_TEXT = 2900  # mrkdwn section text limit is 3000


def _truncate(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[: n - 3] + "..."


def build_similar_blocks(
    candidate: SimilarityCandidate,
    draft: Draft,
    message_ts: str,
) -> List[dict]:
    """Card shown when we found a likely duplicate."""
    pct = int(round(candidate.score * 100))
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "🔎 Looks like a duplicate"},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*<{candidate.url}|{candidate.key}>* — {candidate.summary}",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Match:* {pct}% — _{candidate.reason}_",
            },
        },
        {"type": "divider"},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "_Link this report to the existing ticket, or create a new one anyway._",
                }
            ],
        },
        {
            "type": "actions",
            "block_id": f"actions_{message_ts}",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "🔗 Link to this ticket"},
                    "style": "primary",
                    "action_id": "link_existing",
                    "value": message_ts,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "📝 Create new anyway"},
                    "action_id": "create_new",
                    "value": message_ts,
                },
            ],
        },
    ]


def build_draft_blocks(draft: Draft, message_ts: str) -> List[dict]:
    """Card shown when no match was found."""
    services = ", ".join(f"`{s}`" for s in draft.likely_services) or "_unknown_"
    description = _truncate(draft.description, _MAX_SECTION_TEXT)
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "📝 New bug — no similar found"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Summary:* {draft.summary}"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Likely services:* {services}"},
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": description}},
        {"type": "divider"},
        {
            "type": "actions",
            "block_id": f"actions_{message_ts}",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "📝 Create a task"},
                    "style": "primary",
                    "action_id": "create_new",
                    "value": message_ts,
                }
            ],
        },
    ]


def build_linked_blocks(key: str, url: str, summary: str) -> List[dict]:
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "🔗 Linked to existing ticket"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*<{url}|{key}>* — {summary}"},
        },
    ]


def build_created_blocks(key: str, url: str, summary: str) -> List[dict]:
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "✅ Jira ticket created"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*<{url}|{key}>* — {summary}"},
        },
    ]


def build_error_blocks(message: str) -> List[dict]:
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"⚠️ {message}"},
        }
    ]
