"""Fetch recent SNP bugs and rank similarity to a new report."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import List

from .llm import LLM
from .prompts import SIMILARITY_SYSTEM


@dataclass(frozen=True)
class ExistingBug:
    key: str
    summary: str
    description: str
    status: str = "Unknown"


@dataclass
class SimilarityCandidate:
    key: str
    score: float
    reason: str
    summary: str = ""
    url: str = ""


def fetch_recent_bugs(jira, project_key: str, limit: int) -> List[ExistingBug]:
    """Pull the most recent bugs from a Jira project, regardless of status.

    `jira` is an `atlassian.Jira` client. We don't filter by status here
    because closed bugs are still useful for duplicate detection.
    """
    jql = f"project = {project_key} AND issuetype = Bug ORDER BY created DESC"
    result = jira.jql(jql, limit=limit, fields="summary,description,status")
    out: List[ExistingBug] = []
    for issue in result.get("issues", []):
        f = issue.get("fields", {})
        desc = f.get("description") or ""
        # Description may be a string (Server) or an ADF dict (Cloud);
        # we only need a rough text form for similarity ranking.
        if isinstance(desc, dict):
            desc = json.dumps(desc)
        out.append(
            ExistingBug(
                key=issue["key"],
                summary=f.get("summary", "") or "",
                description=desc[:1500],
                status=(f.get("status") or {}).get("name", "Unknown"),
            )
        )
    return out


def rank_similarity(
    new_bug_text: str, existing_bugs, llm: LLM, base_url: str = ""
) -> List[SimilarityCandidate]:
    """Rank existing bugs by similarity to a new report.

    `existing_bugs` may be List[ExistingBug] or List[dict] (e.g. from a
    fixture file). Returns candidates sorted by score, descending.
    """
    if not existing_bugs:
        return []

    payload = []
    summary_by_key: dict[str, str] = {}
    for b in existing_bugs:
        if isinstance(b, dict):
            payload.append(
                {
                    "key": b["key"],
                    "summary": b.get("summary", ""),
                    "description": (b.get("description") or "")[:1500],
                }
            )
            summary_by_key[b["key"]] = b.get("summary", "")
        else:
            payload.append(
                {
                    "key": b.key,
                    "summary": b.summary,
                    "description": b.description,
                }
            )
            summary_by_key[b.key] = b.summary

    user = (
        f"NEW BUG REPORT:\n{new_bug_text}\n\n"
        f"EXISTING TICKETS:\n{json.dumps(payload, indent=2)}"
    )
    raw = llm.complete(system=SIMILARITY_SYSTEM, user=user)

    # Be lenient: strip code fences if the model added any.
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        # Drop optional 'json' tag on the first line
        if "\n" in cleaned:
            first, rest = cleaned.split("\n", 1)
            if first.strip().lower() in ("json", ""):
                cleaned = rest

    scored = json.loads(cleaned)

    candidates = [
        SimilarityCandidate(
            key=item["key"],
            score=float(item["score"]),
            reason=item.get("reason", ""),
            summary=summary_by_key.get(item["key"], ""),
            url=make_jira_url(base_url, item["key"]) if base_url else "",
        )
        for item in scored
    ]
    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def make_jira_url(base_url: str, key: str) -> str:
    return f"{base_url.rstrip('/')}/browse/{key}"
