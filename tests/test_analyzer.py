"""Tests for new-ticket drafting. LLM is mocked; no real API calls."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from bug_triage.analyzer import Draft, draft_new_ticket


def test_draft_new_ticket_returns_structured_draft() -> None:
    fake_llm = MagicMock()
    fake_llm.complete.return_value = json.dumps(
        {
            "summary": "Search returns empty for 'bowl' on hellofresh_us",
            "likely_services": ["QUS", "Discovery"],
            "description": (
                "## Symptom\nEmpty results for 'bowl'.\n\n"
                "## Suspected area\nQUS step 4 (synonym expansion).\n\n"
                "## Goal\nRestore expected results for 'bowl' query.\n\n"
                "## Next diagnostics\n1. Run failing query against staging.\n"
            ),
        }
    )

    draft = draft_new_ticket(
        bug_text="prod search returns empty for 'bowl' on hellofresh_us",
        flow_context="QUS runs a 13-step pipeline...",
        llm=fake_llm,
    )

    assert isinstance(draft, Draft)
    assert "bowl" in draft.summary
    assert "QUS" in draft.likely_services
    assert "## Symptom" in draft.description
    assert "## Goal" in draft.description


def test_draft_new_ticket_strips_code_fences() -> None:
    fake_llm = MagicMock()
    fake_llm.complete.return_value = (
        "```json\n"
        + json.dumps(
            {
                "summary": "x",
                "likely_services": [],
                "description": "## Symptom\nfoo",
            }
        )
        + "\n```"
    )
    draft = draft_new_ticket("text", None, fake_llm)
    assert draft.summary == "x"


def test_draft_new_ticket_caps_summary_length() -> None:
    fake_llm = MagicMock()
    long_summary = "x" * 300
    fake_llm.complete.return_value = json.dumps(
        {"summary": long_summary, "likely_services": [], "description": "d"}
    )
    draft = draft_new_ticket("text", None, fake_llm)
    assert len(draft.summary) == 240
