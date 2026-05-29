"""Tests for Block Kit builders. No Slack/LLM/Jira calls."""

from __future__ import annotations

import json

from bug_triage.analyzer import Draft
from bug_triage.blocks import (
    build_created_blocks,
    build_draft_blocks,
    build_error_blocks,
    build_linked_blocks,
    build_similar_blocks,
)
from bug_triage.jira_search import SimilarityCandidate


def _action_ids(blocks: list[dict]) -> list[str]:
    return [
        e["action_id"]
        for b in blocks
        if b.get("type") == "actions"
        for e in b["elements"]
    ]


def _dump(blocks: list[dict]) -> str:
    """json.dumps with ensure_ascii=False so emoji survive the round-trip."""
    return json.dumps(blocks, ensure_ascii=False)


def test_similar_blocks_have_link_and_create_buttons() -> None:
    candidate = SimilarityCandidate(
        key="SNP-285",
        score=0.92,
        reason="same repeated-word symptom",
        summary="Search by 'curry curry' returns 500",
        url="https://hellofresh.atlassian.net/browse/SNP-285",
    )
    draft = Draft(summary="x", likely_services=[], description="d")
    blocks = build_similar_blocks(candidate, draft, message_ts="1.0")
    s = _dump(blocks)
    assert "SNP-285" in s
    assert "92%" in s
    assert "curry curry" in s
    assert _action_ids(blocks) == ["link_existing", "create_new"]


def test_draft_blocks_have_create_button_only() -> None:
    draft = Draft(
        summary="Search empty for 'bowl'",
        likely_services=["QUS", "Discovery"],
        description="## Symptom\nEmpty.\n\n## Goal\nFix it.",
    )
    blocks = build_draft_blocks(draft, message_ts="1.0")
    s = _dump(blocks)
    assert "bowl" in s
    assert "QUS" in s
    assert "## Goal" in s
    assert _action_ids(blocks) == ["create_new"]


def test_draft_blocks_truncates_long_description() -> None:
    draft = Draft(
        summary="x",
        likely_services=[],
        description="A" * 5000,  # exceeds Slack section limit
    )
    blocks = build_draft_blocks(draft, message_ts="1.0")
    # No section text exceeds 3000 chars (Slack mrkdwn block limit)
    for b in blocks:
        if b.get("type") == "section":
            assert len(b["text"]["text"]) <= 3000


def test_linked_blocks_show_link() -> None:
    blocks = build_linked_blocks(
        key="SNP-285",
        url="https://hellofresh.atlassian.net/browse/SNP-285",
        summary="curry curry 500",
    )
    s = _dump(blocks)
    assert "SNP-285" in s
    assert "🔗" in s


def test_created_blocks_show_link() -> None:
    blocks = build_created_blocks(
        key="SNP-999",
        url="https://hellofresh.atlassian.net/browse/SNP-999",
        summary="new bug",
    )
    s = _dump(blocks)
    assert "SNP-999" in s
    assert "✅" in s


def test_error_blocks_render() -> None:
    blocks = build_error_blocks("something broke")
    s = _dump(blocks)
    assert "⚠" in s
    assert "something broke" in s


def test_button_value_carries_message_ts() -> None:
    """Button value is the message_ts (key into the in-memory pending cache)."""
    candidate = SimilarityCandidate(
        key="SNP-1", score=0.9, reason="r", summary="s", url="u"
    )
    draft = Draft(summary="x", likely_services=[], description="d")
    blocks = build_similar_blocks(candidate, draft, message_ts="1234.5678")
    actions_block = next(b for b in blocks if b.get("type") == "actions")
    values = [e["value"] for e in actions_block["elements"]]
    assert all(v == "1234.5678" for v in values)
