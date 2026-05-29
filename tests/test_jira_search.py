"""Tests for similarity ranking. LLM is mocked; no real API calls."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from bug_triage.jira_search import (
    SimilarityCandidate,
    make_jira_url,
    rank_similarity,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load_bugs() -> list[dict]:
    return json.loads((FIXTURES / "recent_bugs.json").read_text())


def test_rank_similarity_returns_sorted_candidates() -> None:
    fake_llm = MagicMock()
    fake_llm.complete.return_value = json.dumps(
        [
            {"key": "SNP-285", "score": 0.92, "reason": "same repeated-word symptom"},
            {"key": "SNP-303", "score": 0.30, "reason": "different symptom"},
            {"key": "SNP-307", "score": 0.10, "reason": "unrelated CPU spike"},
            {"key": "SNP-313", "score": 0.20, "reason": "unrelated reranking"},
            {"key": "SNP-374", "score": 0.40, "reason": "tangentially related"},
            {"key": "SNP-439", "score": 0.05, "reason": "unrelated"},
        ]
    )

    result = rank_similarity(
        new_bug_text="prod /search returns 500 for 'curry curry' on hellofresh_us",
        existing_bugs=_load_bugs(),
        llm=fake_llm,
        base_url="https://hellofresh.atlassian.net",
    )

    assert all(isinstance(c, SimilarityCandidate) for c in result)
    assert result[0].key == "SNP-285"
    assert result[0].score == 0.92
    # Sorted descending
    scores = [c.score for c in result]
    assert scores == sorted(scores, reverse=True)
    # URL injected
    assert result[0].url == "https://hellofresh.atlassian.net/browse/SNP-285"
    # Summary lookup populated from fixture
    assert "curry curry" in result[0].summary


def test_rank_similarity_strips_code_fences() -> None:
    fake_llm = MagicMock()
    fake_llm.complete.return_value = (
        '```json\n[{"key": "SNP-285", "score": 0.5, "reason": "x"}]\n```'
    )
    result = rank_similarity(
        new_bug_text="anything",
        existing_bugs=[{"key": "SNP-285", "summary": "s", "description": "d"}],
        llm=fake_llm,
    )
    assert len(result) == 1
    assert result[0].key == "SNP-285"


def test_rank_similarity_handles_empty_existing() -> None:
    fake_llm = MagicMock()
    result = rank_similarity("anything", [], fake_llm)
    assert result == []
    fake_llm.complete.assert_not_called()


def test_make_jira_url() -> None:
    assert (
        make_jira_url("https://hellofresh.atlassian.net/", "SNP-1")
        == "https://hellofresh.atlassian.net/browse/SNP-1"
    )
    assert (
        make_jira_url("https://hellofresh.atlassian.net", "SNP-1")
        == "https://hellofresh.atlassian.net/browse/SNP-1"
    )
