"""Compose a Jira draft for a bug report when no similar ticket exists."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import List, Optional

from .llm import LLM
from .prompts import ANALYZER_SYSTEM


@dataclass(frozen=True)
class Draft:
    summary: str
    likely_services: List[str]
    description: str


def draft_new_ticket(bug_text: str, flow_context: Optional[str], llm: LLM) -> Draft:
    system = ANALYZER_SYSTEM.replace("{flow_context}", flow_context or "(none)")
    raw = llm.complete(system=system, user=bug_text)

    # Be lenient with code fences
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if "\n" in cleaned:
            first, rest = cleaned.split("\n", 1)
            if first.strip().lower() in ("json", ""):
                cleaned = rest

    data = json.loads(cleaned)
    return Draft(
        summary=data["summary"][:240],
        likely_services=data.get("likely_services", []),
        description=data["description"],
    )
