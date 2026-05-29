# bugTriageAnalyzer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Slack bot that watches a bug-reports channel, analyzes each report (text + screenshots), searches Jira for similar existing tickets, and either suggests linking to an existing one or drafts a new ticket — all as a thread reply with a confirmation button.

**Architecture:** Single Python service running Slack `slack_bolt` in Socket Mode. Pipeline per message: vision-describe (if image) → fetch recent Jira bugs → LLM similarity rank → branch UI (link existing vs draft new). All Jira writes happen only on button click.

**Tech Stack:** Python 3.11, `slack_bolt`, `anthropic` (Claude with vision), `atlassian-python-api`, `pytest`.

---

## Pre-flight: confirm inputs

| Input | Default | How to find |
|---|---|---|
| Slack channel ID | `C0XXXXXXXXX` | Right-click channel → Copy link → last path segment |
| Slack workspace | hellofresh.slack.com | — |
| Jira project + issue type | `SNP` / `Bug` | Confirmed from real Jira data |
| Confluence flow-doc page ID (optional context) | `6479970314` | Confluence URL `…/pages/<ID>/…` |
| Similarity threshold | `0.70` | Tune during demo prep |
| Recent-bugs window | last 30 SNP bugs, status != Closed | Tune in Task 7 |

**API keys needed in `.env`:**
- `SLACK_BOT_TOKEN` (`xoxb-…`)
- `SLACK_APP_TOKEN` (`xapp-…`, for Socket Mode)
- `ANTHROPIC_API_KEY`
- `ATLASSIAN_BASE_URL` (`https://hellofresh.atlassian.net`)
- `ATLASSIAN_USER_EMAIL`
- `ATLASSIAN_API_TOKEN`

---

## File structure

```
bugTriageAnalyzer/
├── README.md
├── PLAN.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── src/
│   └── bug_triage/
│       ├── __init__.py
│       ├── app.py            # Slack Bolt entrypoint (Socket Mode)
│       ├── config.py         # constants + env loading
│       ├── llm.py            # Claude adapter (text + vision)
│       ├── prompts.py        # LLM prompt templates
│       ├── vision.py         # describe Slack screenshots via Claude vision
│       ├── jira_search.py    # fetch recent SNP bugs + similarity rank
│       ├── jira_client.py    # create new ticket OR comment on existing
│       ├── analyzer.py       # compose draft for new tickets
│       ├── blocks.py         # Slack Block Kit builders (two templates)
│       └── confluence.py     # optional flow-doc context fetcher
└── tests/
    ├── __init__.py
    ├── test_jira_search.py
    ├── test_analyzer.py
    ├── test_blocks.py
    └── fixtures/
        ├── recent_bugs.json
        ├── slack_message_text.json
        └── flow_doc_excerpt.md
```

---

## Task 1: Project skeleton + dependencies

**Files:**
- Create: `bugTriageAnalyzer/pyproject.toml`
- Create: `bugTriageAnalyzer/.env.example`
- Create: `bugTriageAnalyzer/.gitignore`
- Create: `bugTriageAnalyzer/src/bug_triage/__init__.py`
- Create: `bugTriageAnalyzer/src/bug_triage/config.py`
- Create: `bugTriageAnalyzer/tests/__init__.py`

- [ ] **Step 1: Create `pyproject.toml`**

```toml
[project]
name = "bug-triage-analyzer"
version = "0.1.0"
description = "Slack bot that triages prod bug reports and dedupes against Jira"
requires-python = ">=3.11"
dependencies = [
    "slack-bolt>=1.20.0",
    "anthropic>=0.40.0",
    "atlassian-python-api>=3.41.0",
    "python-dotenv>=1.0.0",
    "httpx>=0.27.0",
]

[project.optional-dependencies]
dev = ["pytest>=8.0.0", "pytest-mock>=3.12.0"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]
```

- [ ] **Step 2: Create `.env.example`**

```env
# Slack — create app at https://api.slack.com/apps with Socket Mode + bot scopes:
#   chat:write, channels:history, groups:history, files:read, app_mentions:read
SLACK_BOT_TOKEN=xoxb-REPLACE
SLACK_APP_TOKEN=xapp-REPLACE
SLACK_CHANNEL_ID=C0REPLACE

# Anthropic
ANTHROPIC_API_KEY=sk-ant-REPLACE

# Atlassian
ATLASSIAN_BASE_URL=https://hellofresh.atlassian.net
ATLASSIAN_USER_EMAIL=you@hellofresh.com
ATLASSIAN_API_TOKEN=REPLACE

# Targets
JIRA_PROJECT_KEY=SNP
JIRA_ISSUE_TYPE=Bug
SIMILARITY_THRESHOLD=0.70
RECENT_BUGS_LIMIT=30

# Optional: flow-doc context for new-ticket drafts
FLOW_DOC_PAGE_ID=6479970314
```

- [ ] **Step 3: Create `.gitignore`**

```
.env
__pycache__/
*.pyc
.pytest_cache/
.venv/
*.egg-info/
dist/
build/
```

- [ ] **Step 4: Create `src/bug_triage/__init__.py`** (empty)

- [ ] **Step 5: Create `src/bug_triage/config.py`**

```python
"""Centralized config loaded from .env."""
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    slack_bot_token: str
    slack_app_token: str
    slack_channel_id: str
    anthropic_api_key: str
    atlassian_base_url: str
    atlassian_user_email: str
    atlassian_api_token: str
    jira_project_key: str
    jira_issue_type: str
    similarity_threshold: float
    recent_bugs_limit: int
    flow_doc_page_id: str

    @classmethod
    def from_env(cls) -> "Config":
        def req(name: str) -> str:
            val = os.environ.get(name)
            if not val:
                raise RuntimeError(f"Missing required env var: {name}")
            return val

        return cls(
            slack_bot_token=req("SLACK_BOT_TOKEN"),
            slack_app_token=req("SLACK_APP_TOKEN"),
            slack_channel_id=req("SLACK_CHANNEL_ID"),
            anthropic_api_key=req("ANTHROPIC_API_KEY"),
            atlassian_base_url=req("ATLASSIAN_BASE_URL"),
            atlassian_user_email=req("ATLASSIAN_USER_EMAIL"),
            atlassian_api_token=req("ATLASSIAN_API_TOKEN"),
            jira_project_key=os.environ.get("JIRA_PROJECT_KEY", "SNP"),
            jira_issue_type=os.environ.get("JIRA_ISSUE_TYPE", "Bug"),
            similarity_threshold=float(os.environ.get("SIMILARITY_THRESHOLD", "0.70")),
            recent_bugs_limit=int(os.environ.get("RECENT_BUGS_LIMIT", "30")),
            flow_doc_page_id=os.environ.get("FLOW_DOC_PAGE_ID", ""),
        )
```

- [ ] **Step 6: Create `tests/__init__.py`** (empty)

- [ ] **Step 7: Install + commit**

```bash
cd bugTriageAnalyzer
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
git add .
git commit -m "chore: scaffold bug-triage-analyzer project"
```

---

## Task 2: Slack app creation (one-time manual setup)

**Manual config — required before Task 3.**

- [ ] **Step 1: Create the Slack app** — https://api.slack.com/apps → "Create New App" → "From scratch" → name `bug-triage-bot`.

- [ ] **Step 2: Enable Socket Mode** — Settings → Socket Mode → ON. Generate app-level token with scope `connections:write`. Copy as `SLACK_APP_TOKEN`.

- [ ] **Step 3: Bot scopes** — Features → OAuth & Permissions → Bot Token Scopes:
  - `chat:write`
  - `chat:write.public`
  - `channels:history`
  - `groups:history`
  - `files:read` ← **required for screenshot downloads**
  - `app_mentions:read`

- [ ] **Step 4: Subscribe to events** — Features → Event Subscriptions → ON → bot events: `message.channels`.

- [ ] **Step 5: Enable Interactivity** — Features → Interactivity & Shortcuts → ON.

- [ ] **Step 6: Install to workspace** — Settings → Install App. Copy Bot Token (`xoxb-…`) as `SLACK_BOT_TOKEN`.

- [ ] **Step 7: Invite bot to test channel** — `/invite @bug-triage-bot`. Copy channel ID.

- [ ] **Step 8: Populate `.env`**

```bash
cp .env.example .env
# Fill in SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SLACK_CHANNEL_ID
```

---

## Task 3: Hello-world Socket Mode bot

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/app.py`

- [ ] **Step 1: Minimal bot that echoes messages**

```python
"""Slack Bolt entrypoint — Socket Mode."""
import logging
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .config import Config

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def build_app(config: Config) -> App:
    app = App(token=config.slack_bot_token)

    @app.event("message")
    def handle_message(event, say, logger):
        if event.get("subtype") or event.get("bot_id"):
            return
        if event.get("channel") != config.slack_channel_id:
            return
        text = event.get("text", "")
        files = event.get("files", [])
        logger.info(f"received: text={text[:60]!r} files={len(files)}")
        say(text=f"👋 saw: {text[:60]} ({len(files)} files)", thread_ts=event["ts"])

    return app


def main() -> None:
    config = Config.from_env()
    app = build_app(config)
    handler = SocketModeHandler(app, config.slack_app_token)
    log.info("bug-triage-bot starting…")
    handler.start()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run + test in Slack**

```bash
python -m bug_triage.app
```

Post a message with a screenshot in the channel. Expected: bot replies in thread with file count.

- [ ] **Step 3: Commit**

```bash
git add src/bug_triage/app.py
git commit -m "feat: hello-world socket-mode bot with file detection"
```

---

## Task 4: Anthropic Claude adapter (text + vision)

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/llm.py`

- [ ] **Step 1: Write the adapter**

```python
"""Anthropic Claude adapter — supports text and vision."""
import base64
from typing import List, Optional, Protocol

from anthropic import Anthropic

DEFAULT_MODEL = "claude-3-5-sonnet-latest"


class LLM(Protocol):
    def complete(self, system: str, user: str) -> str: ...
    def complete_with_image(self, system: str, user: str,
                            image_bytes: bytes, media_type: str) -> str: ...


class ClaudeLLM:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL) -> None:
        self._client = Anthropic(api_key=api_key)
        self._model = model

    def complete(self, system: str, user: str) -> str:
        resp = self._client.messages.create(
            model=self._model,
            max_tokens=2048,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return _extract_text(resp)

    def complete_with_image(self, system: str, user: str,
                            image_bytes: bytes, media_type: str) -> str:
        b64 = base64.standard_b64encode(image_bytes).decode("ascii")
        resp = self._client.messages.create(
            model=self._model,
            max_tokens=2048,
            system=system,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": media_type, "data": b64}},
                    {"type": "text", "text": user},
                ],
            }],
        )
        return _extract_text(resp)


def _extract_text(resp) -> str:
    return "".join(b.text for b in resp.content if b.type == "text").strip()
```

- [ ] **Step 2: Smoke test**

```bash
python -c "
from bug_triage.config import Config
from bug_triage.llm import ClaudeLLM
c = Config.from_env()
llm = ClaudeLLM(c.anthropic_api_key)
print(llm.complete('You output JSON only.', 'Say {\"hello\": true}'))
"
```

Expected: a JSON line with `hello: true`.

- [ ] **Step 3: Commit**

```bash
git add src/bug_triage/llm.py
git commit -m "feat: claude adapter with vision support"
```

---

## Task 5: Slack screenshot describer

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/prompts.py`
- Create: `bugTriageAnalyzer/src/bug_triage/vision.py`

- [ ] **Step 1: Write the vision prompt**

`src/bug_triage/prompts.py`:

```python
"""LLM prompt templates."""

VISION_SYSTEM = """You analyze screenshots from a search-platform bug-reports
channel. Describe ONLY what is visible. Extract:
- Any error messages (verbatim)
- Search query strings shown
- HTTP status codes / stack traces
- UI elements relevant to the bug (empty result panes, banners, etc.)
- Customer/tenant identifiers if shown (e.g. hellofresh_us)

Return a concise plain-text description (3-6 sentences max). No speculation
about causes — just what's on screen.
"""

SIMILARITY_SYSTEM = """You determine whether a NEW bug report is a duplicate
of any EXISTING Jira tickets.

Score each existing ticket 0.0-1.0 for similarity to the new bug:
- 1.0 = same root cause, near-identical symptoms
- 0.7-0.9 = same area, very likely duplicate
- 0.4-0.6 = related but distinct
- 0.0-0.3 = unrelated

Return ONLY a JSON array, no prose:
[{"key": "SNP-XXX", "score": 0.0, "reason": "one-sentence explanation"}, ...]

Return one entry per existing ticket, in the order given. Do not invent keys.
"""

ANALYZER_SYSTEM = """You are a senior engineer on the MXP Search &
Personalization team. Given a bug report, draft a Jira ticket.

Reference the request-flow context below if helpful, but do NOT invent
service names that aren't there.

Return ONLY a JSON object:
{
  "summary": "one-line title (≤120 chars)",
  "likely_services": ["Discovery"|"QUS"|"Indexer"|"MerchRule"|"Vector"|"AI Assistant"],
  "description": "markdown-formatted description with: ## Symptom, ## Suspected area, ## Next diagnostics"
}

REQUEST-FLOW CONTEXT (may be empty):
{flow_context}
"""
```

- [ ] **Step 2: Write `vision.py`**

`src/bug_triage/vision.py`:

```python
"""Download Slack files and describe screenshots via Claude vision."""
from dataclasses import dataclass
from typing import List, Optional

import httpx

from .llm import LLM
from .prompts import VISION_SYSTEM


@dataclass(frozen=True)
class SlackFile:
    name: str
    url_private: str
    mimetype: str


def extract_image_files(slack_event: dict) -> List[SlackFile]:
    """Pull image attachments out of a Slack message event."""
    files = slack_event.get("files") or []
    out: List[SlackFile] = []
    for f in files:
        mt = f.get("mimetype", "")
        if mt.startswith("image/"):
            out.append(SlackFile(
                name=f.get("name", "unknown"),
                url_private=f["url_private"],
                mimetype=mt,
            ))
    return out


def download_file(slack_file: SlackFile, slack_bot_token: str) -> bytes:
    """Slack private file URLs require Bearer auth with the bot token."""
    resp = httpx.get(
        slack_file.url_private,
        headers={"Authorization": f"Bearer {slack_bot_token}"},
        timeout=30.0,
        follow_redirects=True,
    )
    resp.raise_for_status()
    return resp.content


def describe_image(image_bytes: bytes, media_type: str, llm: LLM,
                   surrounding_text: Optional[str] = None) -> str:
    user_prompt = "Describe this bug-report screenshot."
    if surrounding_text:
        user_prompt += f"\n\nPosted alongside this text: {surrounding_text}"
    return llm.complete_with_image(
        system=VISION_SYSTEM,
        user=user_prompt,
        image_bytes=image_bytes,
        media_type=media_type,
    )
```

- [ ] **Step 3: Smoke test from Slack**

Run `python -m bug_triage.app`, post a screenshot in the channel. Add a quick log line in `app.py` (will be replaced in Task 9) to call `describe_image` and print the result. Verify Claude produces a sensible description.

- [ ] **Step 4: Commit**

```bash
git add src/bug_triage/prompts.py src/bug_triage/vision.py
git commit -m "feat: claude vision describer for slack screenshots"
```

---

## Task 6: Jira similarity search

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/jira_search.py`
- Create: `bugTriageAnalyzer/tests/test_jira_search.py`
- Create: `bugTriageAnalyzer/tests/fixtures/recent_bugs.json`

- [ ] **Step 1: Write the fixture**

`tests/fixtures/recent_bugs.json`:

```json
[
  {"key": "SNP-285", "summary": "Search by 'curry curry' returns 500",
   "description": "Repeated word query causes 500 error on /search."},
  {"key": "SNP-313", "summary": "Inconsistent search results",
   "description": "Same query returns different result sets across calls."},
  {"key": "SNP-439", "summary": "MXP search fails for multi-locale markets",
   "description": "hellofresh_ca returns empty; missing locale suffix on path."}
]
```

- [ ] **Step 2: Write the failing test**

`tests/test_jira_search.py`:

```python
import json
from pathlib import Path
from unittest.mock import MagicMock

from bug_triage.jira_search import (
    SimilarityCandidate,
    rank_similarity,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_rank_similarity_returns_sorted_candidates():
    fake_llm = MagicMock()
    fake_llm.complete.return_value = json.dumps([
        {"key": "SNP-285", "score": 0.92, "reason": "same repeated-word symptom"},
        {"key": "SNP-313", "score": 0.30, "reason": "different symptom"},
        {"key": "SNP-439", "score": 0.10, "reason": "unrelated"},
    ])
    bugs = json.loads((FIXTURES / "recent_bugs.json").read_text())

    result = rank_similarity(
        new_bug_text="prod /search returns 500 for 'curry curry' on hellofresh_us",
        existing_bugs=bugs,
        llm=fake_llm,
    )

    assert isinstance(result, list)
    assert all(isinstance(c, SimilarityCandidate) for c in result)
    assert result[0].key == "SNP-285"
    assert result[0].score == 0.92
    # Sorted descending
    assert [c.score for c in result] == sorted([c.score for c in result], reverse=True)
```

- [ ] **Step 3: Run test — expect failure**

```bash
pytest tests/test_jira_search.py -v
```

Expected: `ModuleNotFoundError: bug_triage.jira_search`.

- [ ] **Step 4: Write `jira_search.py`**

```python
"""Fetch recent SNP bugs and rank similarity to a new report."""
import json
from dataclasses import dataclass
from typing import List

from atlassian import Jira

from .llm import LLM
from .prompts import SIMILARITY_SYSTEM


@dataclass(frozen=True)
class ExistingBug:
    key: str
    summary: str
    description: str
    status: str


@dataclass(frozen=True)
class SimilarityCandidate:
    key: str
    score: float
    reason: str
    summary: str = ""
    url: str = ""


def fetch_recent_bugs(jira: Jira, project_key: str, limit: int) -> List[ExistingBug]:
    jql = (
        f'project = {project_key} AND issuetype = Bug AND status != Closed '
        f'ORDER BY created DESC'
    )
    result = jira.jql(jql, limit=limit, fields="summary,description,status")
    out: List[ExistingBug] = []
    for issue in result.get("issues", []):
        f = issue.get("fields", {})
        out.append(ExistingBug(
            key=issue["key"],
            summary=f.get("summary", "") or "",
            description=(f.get("description") or "")[:1500],  # cap context
            status=(f.get("status") or {}).get("name", "Unknown"),
        ))
    return out


def rank_similarity(new_bug_text: str, existing_bugs, llm: LLM
                    ) -> List[SimilarityCandidate]:
    """existing_bugs is List[ExistingBug] OR List[dict] from fixtures."""
    payload = []
    for b in existing_bugs:
        if isinstance(b, dict):
            payload.append(b)
        else:
            payload.append({
                "key": b.key, "summary": b.summary, "description": b.description,
            })
    user = (
        f"NEW BUG REPORT:\n{new_bug_text}\n\n"
        f"EXISTING TICKETS:\n{json.dumps(payload, indent=2)}"
    )
    raw = llm.complete(system=SIMILARITY_SYSTEM, user=user)
    scored = json.loads(raw)
    # Build a key→summary lookup for nicer output
    summary_by_key = {b["key"] if isinstance(b, dict) else b.key:
                      (b["summary"] if isinstance(b, dict) else b.summary)
                      for b in existing_bugs}
    candidates = [
        SimilarityCandidate(
            key=item["key"],
            score=float(item["score"]),
            reason=item.get("reason", ""),
            summary=summary_by_key.get(item["key"], ""),
        )
        for item in scored
    ]
    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def make_jira_url(base_url: str, key: str) -> str:
    return f"{base_url.rstrip('/')}/browse/{key}"
```

- [ ] **Step 5: Run test — expect pass**

```bash
pytest tests/test_jira_search.py -v
```

Expected: 1 passed.

- [ ] **Step 6: Smoke test against real Jira**

```bash
python -c "
from bug_triage.config import Config
from bug_triage.jira_search import fetch_recent_bugs
from atlassian import Jira
c = Config.from_env()
jira = Jira(url=c.atlassian_base_url, username=c.atlassian_user_email,
            password=c.atlassian_api_token, cloud=True)
bugs = fetch_recent_bugs(jira, c.jira_project_key, c.recent_bugs_limit)
print(f'fetched {len(bugs)} bugs')
for b in bugs[:5]: print(f'  {b.key}: {b.summary[:80]}')
"
```

Expected: prints 30 recent SNP bugs.

- [ ] **Step 7: Commit**

```bash
git add src/bug_triage/jira_search.py tests/test_jira_search.py tests/fixtures/recent_bugs.json
git commit -m "feat: jira similarity search via llm ranker"
```

---

## Task 7: Confluence flow-doc fetcher (optional context)

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/confluence.py`

- [ ] **Step 1: Write the fetcher**

```python
"""Optional — fetch flow doc to enrich new-ticket drafts. Cached at startup."""
import re
from typing import Optional

from atlassian import Confluence


def make_client(base_url: str, email: str, token: str) -> Confluence:
    return Confluence(url=base_url, username=email, password=token, cloud=True)


def fetch_flow_doc(client: Confluence, page_id: str) -> Optional[str]:
    if not page_id:
        return None
    page = client.get_page_by_id(page_id, expand="body.storage")
    html = page["body"]["storage"]["value"]
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text).strip()
    # Cap to keep prompt small
    return text[:6000]
```

- [ ] **Step 2: Commit**

```bash
git add src/bug_triage/confluence.py
git commit -m "feat: optional flow-doc context fetcher"
```

---

## Task 8: Analyzer (drafts a new ticket)

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/analyzer.py`
- Create: `bugTriageAnalyzer/tests/test_analyzer.py`

- [ ] **Step 1: Write the failing test**

`tests/test_analyzer.py`:

```python
from unittest.mock import MagicMock

from bug_triage.analyzer import Draft, draft_new_ticket


def test_draft_new_ticket_returns_structured_draft():
    fake_llm = MagicMock()
    fake_llm.complete.return_value = """
    {
      "summary": "Search returns empty for 'bowl' on hellofresh_us",
      "likely_services": ["QUS", "Discovery"],
      "description": "## Symptom\\nEmpty results for 'bowl'.\\n## Suspected area\\nQUS step 4."
    }
    """
    draft = draft_new_ticket(
        bug_text="prod search returns empty for 'bowl' on hellofresh_us",
        flow_context="QUS runs a 13-step pipeline...",
        llm=fake_llm,
    )

    assert isinstance(draft, Draft)
    assert "bowl" in draft.summary
    assert "QUS" in draft.likely_services
    assert "## Symptom" in draft.description
```

- [ ] **Step 2: Run — expect failure**

```bash
pytest tests/test_analyzer.py -v
```

- [ ] **Step 3: Write `analyzer.py`**

```python
"""Compose a Jira draft for a bug report when no similar ticket exists."""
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
    data = json.loads(raw)
    return Draft(
        summary=data["summary"][:240],
        likely_services=data.get("likely_services", []),
        description=data["description"],
    )
```

- [ ] **Step 4: Run — expect pass**

```bash
pytest tests/test_analyzer.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/bug_triage/analyzer.py tests/test_analyzer.py
git commit -m "feat: analyzer drafts new jira tickets"
```

---

## Task 9: Block Kit builders (two templates)

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/blocks.py`
- Create: `bugTriageAnalyzer/tests/test_blocks.py`

- [ ] **Step 1: Write the failing test**

`tests/test_blocks.py`:

```python
import json

from bug_triage.analyzer import Draft
from bug_triage.blocks import (
    build_similar_blocks,
    build_draft_blocks,
    build_linked_blocks,
    build_created_blocks,
)
from bug_triage.jira_search import SimilarityCandidate


def test_similar_blocks_have_link_and_create_buttons():
    candidate = SimilarityCandidate(
        key="SNP-285", score=0.92,
        reason="same repeated-word symptom",
        summary="Search by 'curry curry' returns 500",
        url="https://hellofresh.atlassian.net/browse/SNP-285",
    )
    draft = Draft(summary="…", likely_services=[], description="…")
    blocks = build_similar_blocks(candidate, draft, original_text="curry curry 500",
                                  trigger_ts="1.0")
    s = json.dumps(blocks)
    assert "SNP-285" in s
    assert "92%" in s
    action_ids = [e["action_id"]
                  for b in blocks if b.get("type") == "actions"
                  for e in b["elements"]]
    assert "link_existing" in action_ids
    assert "create_new" in action_ids


def test_draft_blocks_have_create_button_only():
    draft = Draft(summary="Search empty for 'bowl'",
                  likely_services=["QUS"],
                  description="## Symptom\nEmpty.")
    blocks = build_draft_blocks(draft, original_text="empty for bowl",
                                trigger_ts="1.0")
    s = json.dumps(blocks)
    assert "bowl" in s
    assert "QUS" in s
    action_ids = [e["action_id"]
                  for b in blocks if b.get("type") == "actions"
                  for e in b["elements"]]
    assert action_ids == ["create_new"]


def test_linked_blocks_show_link():
    blocks = build_linked_blocks(
        key="SNP-285", url="https://hellofresh.atlassian.net/browse/SNP-285",
        summary="curry curry 500")
    s = json.dumps(blocks)
    assert "SNP-285" in s
    assert "🔗" in s


def test_created_blocks_show_link():
    blocks = build_created_blocks(
        key="SNP-999", url="https://hellofresh.atlassian.net/browse/SNP-999",
        summary="new bug")
    s = json.dumps(blocks)
    assert "SNP-999" in s
    assert "✅" in s
```

- [ ] **Step 2: Run — expect failure**

- [ ] **Step 3: Write `blocks.py`**

```python
"""Slack Block Kit builders. Two response templates + two confirmation templates."""
import json
from typing import List

from .analyzer import Draft
from .jira_search import SimilarityCandidate


def _draft_payload(draft: Draft, original_text: str, trigger_ts: str) -> str:
    return json.dumps({
        "summary": draft.summary,
        "description": draft.description,
        "original_text": original_text,
        "trigger_ts": trigger_ts,
    })


def _link_payload(candidate: SimilarityCandidate, original_text: str,
                  trigger_ts: str) -> str:
    return json.dumps({
        "key": candidate.key,
        "url": candidate.url,
        "original_text": original_text,
        "trigger_ts": trigger_ts,
    })


def build_similar_blocks(candidate: SimilarityCandidate, draft: Draft,
                         original_text: str, trigger_ts: str) -> List[dict]:
    pct = int(round(candidate.score * 100))
    return [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": "🔎 Looks like a duplicate"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": f"*<{candidate.url}|{candidate.key}>* — {candidate.summary}"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": f"*Match:* {pct}% — _{candidate.reason}_"}},
        {"type": "divider"},
        {"type": "context", "elements": [{"type": "mrkdwn",
                                          "text": "_Link this report to the existing ticket, or create a new one anyway._"}]},
        {
            "type": "actions",
            "elements": [
                {"type": "button",
                 "text": {"type": "plain_text", "text": "🔗 Link to this ticket"},
                 "style": "primary",
                 "action_id": "link_existing",
                 "value": _link_payload(candidate, original_text, trigger_ts)},
                {"type": "button",
                 "text": {"type": "plain_text", "text": "📝 Create new anyway"},
                 "action_id": "create_new",
                 "value": _draft_payload(draft, original_text, trigger_ts)},
            ],
        },
    ]


def build_draft_blocks(draft: Draft, original_text: str, trigger_ts: str) -> List[dict]:
    services = ", ".join(f"`{s}`" for s in draft.likely_services) or "_unknown_"
    return [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": "📝 New bug — no similar found"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": f"*Summary:* {draft.summary}"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": f"*Likely services:* {services}"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": draft.description[:2900]}},
        {"type": "divider"},
        {
            "type": "actions",
            "elements": [
                {"type": "button",
                 "text": {"type": "plain_text", "text": "📝 Create a task"},
                 "style": "primary",
                 "action_id": "create_new",
                 "value": _draft_payload(draft, original_text, trigger_ts)},
            ],
        },
    ]


def build_linked_blocks(key: str, url: str, summary: str) -> List[dict]:
    return [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": "🔗 Linked to existing ticket"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": f"*<{url}|{key}>* — {summary}"}},
    ]


def build_created_blocks(key: str, url: str, summary: str) -> List[dict]:
    return [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": "✅ Jira ticket created"}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": f"*<{url}|{key}>* — {summary}"}},
    ]
```

- [ ] **Step 4: Run — expect pass (4 tests)**

- [ ] **Step 5: Commit**

```bash
git add src/bug_triage/blocks.py tests/test_blocks.py
git commit -m "feat: block kit builders for similar/draft/confirm flows"
```

---

## Task 10: Jira client (create + comment)

**Files:**
- Create: `bugTriageAnalyzer/src/bug_triage/jira_client.py`

- [ ] **Step 1: Write the client**

```python
"""Create a new Jira ticket OR add a comment to an existing one."""
from dataclasses import dataclass

from atlassian import Jira


@dataclass(frozen=True)
class CreatedTicket:
    key: str
    url: str


def make_client(base_url: str, email: str, token: str) -> Jira:
    return Jira(url=base_url, username=email, password=token, cloud=True)


def create_bug_ticket(client: Jira, base_url: str, project_key: str,
                      issue_type: str, summary: str, description: str
                      ) -> CreatedTicket:
    fields = {
        "project": {"key": project_key},
        "issuetype": {"name": issue_type},
        "summary": summary[:240],
        "description": description,
    }
    issue = client.create_issue(fields=fields)
    key = issue["key"]
    return CreatedTicket(key=key, url=f"{base_url.rstrip('/')}/browse/{key}")


def comment_on_ticket(client: Jira, key: str, body: str) -> None:
    client.issue_add_comment(key, body)
```

- [ ] **Step 2: Smoke test (creates a real test ticket — delete after)**

```bash
python -c "
from bug_triage.config import Config
from bug_triage.jira_client import make_client, create_bug_ticket, comment_on_ticket
c = Config.from_env()
client = make_client(c.atlassian_base_url, c.atlassian_user_email, c.atlassian_api_token)
t = create_bug_ticket(client, c.atlassian_base_url, c.jira_project_key, c.jira_issue_type,
                      'TEST: bug-triage smoke test', 'Created by hackathon. Safe to delete.')
print(f'created: {t.key} {t.url}')
comment_on_ticket(client, t.key, 'TEST comment from bug-triage smoke test')
print('comment added')
"
```

Expected: ticket created + comment added. **Delete the ticket after verifying.**

- [ ] **Step 3: Commit**

```bash
git add src/bug_triage/jira_client.py
git commit -m "feat: jira client for create + comment"
```

---

## Task 11: Wire it all together in `app.py`

**Files:**
- Modify: `bugTriageAnalyzer/src/bug_triage/app.py`

- [ ] **Step 1: Replace `app.py` with the full pipeline**

```python
"""Slack Bolt entrypoint — full pipeline.

Per message:
  1. (optional) describe screenshot via Claude vision
  2. compose unified bug text
  3. fetch recent SNP bugs + rank similarity
  4. branch:
       - top score >= threshold → propose link existing
       - else                   → propose create new
  5. on button click → comment-on-existing OR create-new + update message
"""
import json
import logging

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .analyzer import draft_new_ticket
from .blocks import (
    build_created_blocks,
    build_draft_blocks,
    build_linked_blocks,
    build_similar_blocks,
)
from .config import Config
from .confluence import fetch_flow_doc, make_client as make_confluence_client
from .jira_client import comment_on_ticket, create_bug_ticket, make_client as make_jira_client
from .jira_search import fetch_recent_bugs, make_jira_url, rank_similarity
from .llm import ClaudeLLM
from .vision import describe_image, download_file, extract_image_files

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def build_app(config: Config) -> App:
    app = App(token=config.slack_bot_token)
    llm = ClaudeLLM(config.anthropic_api_key)

    confluence = make_confluence_client(
        config.atlassian_base_url, config.atlassian_user_email, config.atlassian_api_token)
    jira = make_jira_client(
        config.atlassian_base_url, config.atlassian_user_email, config.atlassian_api_token)

    flow_context = ""
    if config.flow_doc_page_id:
        try:
            flow_context = fetch_flow_doc(confluence, config.flow_doc_page_id) or ""
            log.info(f"flow doc loaded: {len(flow_context)} chars")
        except Exception as e:
            log.warning(f"flow doc fetch failed (non-fatal): {e}")

    @app.event("message")
    def handle_message(event, say, logger):
        if event.get("subtype") or event.get("bot_id"):
            return
        if event.get("channel") != config.slack_channel_id:
            return
        text = event.get("text", "") or ""
        files = extract_image_files(event)
        if not text.strip() and not files:
            return

        # 1. Describe screenshots
        image_descriptions = []
        for f in files:
            try:
                blob = download_file(f, config.slack_bot_token)
                desc = describe_image(blob, f.mimetype, llm, surrounding_text=text)
                image_descriptions.append(f"[Screenshot: {f.name}]\n{desc}")
            except Exception as e:
                logger.warning(f"failed to describe {f.name}: {e}")

        # 2. Unified bug text
        unified = text.strip()
        if image_descriptions:
            unified = (unified + "\n\n" + "\n\n".join(image_descriptions)).strip()
        if not unified:
            return

        # 3. Similarity search
        try:
            existing = fetch_recent_bugs(jira, config.jira_project_key, config.recent_bugs_limit)
            candidates = rank_similarity(unified, existing, llm) if existing else []
            for c in candidates:
                # Inject URL since rank_similarity doesn't have base_url
                object.__setattr__(c, "url", make_jira_url(config.atlassian_base_url, c.key))
        except Exception as e:
            logger.warning(f"similarity search failed (continuing as new): {e}")
            candidates = []

        top = candidates[0] if candidates else None

        # 4. Always also draft, so "create anyway" works
        try:
            draft = draft_new_ticket(unified, flow_context, llm)
        except Exception as e:
            logger.error(f"draft failed: {e}")
            say(text="⚠️ Failed to analyze this report — please file manually.",
                thread_ts=event["ts"])
            return

        # 5. Branch
        if top and top.score >= config.similarity_threshold:
            blocks = build_similar_blocks(top, draft, unified, event["ts"])
            fallback = f"Looks like {top.key}: {top.summary}"
        else:
            blocks = build_draft_blocks(draft, unified, event["ts"])
            fallback = f"Draft ticket: {draft.summary}"

        say(blocks=blocks, text=fallback, thread_ts=event["ts"])

    @app.action("link_existing")
    def handle_link(ack, body, client, logger):
        ack()
        payload = json.loads(body["actions"][0]["value"])
        key = payload["key"]
        url = payload["url"]
        original_text = payload["original_text"]
        slack_user = body["user"]["id"]

        comment = (
            f"Linked from Slack by <@{slack_user}>:\n\n"
            f"> {original_text[:1500]}"
        )
        try:
            comment_on_ticket(jira, key, comment)
        except Exception as e:
            logger.error(f"comment failed: {e}")
            client.chat_postMessage(
                channel=body["channel"]["id"], thread_ts=body["message"]["thread_ts"],
                text=f"⚠️ Failed to comment on {key}: {e}")
            return

        new_blocks = build_linked_blocks(key=key, url=url, summary="(linked from Slack)")
        client.chat_update(channel=body["channel"]["id"], ts=body["message"]["ts"],
                           blocks=new_blocks, text=f"Linked to {key}")

    @app.action("create_new")
    def handle_create(ack, body, client, logger):
        ack()
        payload = json.loads(body["actions"][0]["value"])
        summary = payload["summary"]
        description = payload["description"]
        slack_user = body["user"]["id"]
        full_description = f"{description}\n\n---\n_Created from Slack by <@{slack_user}>_"

        try:
            ticket = create_bug_ticket(
                jira, config.atlassian_base_url,
                config.jira_project_key, config.jira_issue_type,
                summary, full_description)
        except Exception as e:
            logger.error(f"create failed: {e}")
            client.chat_postMessage(
                channel=body["channel"]["id"], thread_ts=body["message"]["thread_ts"],
                text=f"⚠️ Failed to create ticket: {e}")
            return

        new_blocks = build_created_blocks(key=ticket.key, url=ticket.url, summary=summary)
        client.chat_update(channel=body["channel"]["id"], ts=body["message"]["ts"],
                           blocks=new_blocks, text=f"Created {ticket.key}")

    return app


def main() -> None:
    config = Config.from_env()
    app = build_app(config)
    handler = SocketModeHandler(app, config.slack_app_token)
    log.info("bug-triage-bot starting…")
    handler.start()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run end-to-end**

```bash
python -m bug_triage.app
```

- [ ] **Step 3: Test the duplicate path**

In Slack, post:

> /search returns 500 for query "curry curry" on hellofresh_us — same as a few weeks ago

Expected: bot replies in thread within ~10s with a "🔎 Looks like a duplicate" card pointing at SNP-285 (or the closest match), with both buttons.

Click **🔗 Link to this ticket** → message updates to "🔗 Linked to existing ticket" → verify the comment lands on SNP-285.

- [ ] **Step 4: Test the new-bug path**

Post a clearly novel bug:

> Vector search KNN returns identical results for unrelated recipes after the latest deploy

Expected: "📝 New bug — no similar found" card with the **📝 Create a task** button. Click it → message updates to "✅ Jira ticket created" with `SNP-XXX` link.

- [ ] **Step 5: Test the screenshot path**

Post any screenshot of a search error with text like "this happened in prod just now". Expected: the bot's reply mentions content visible in the screenshot.

- [ ] **Step 6: Commit**

```bash
git add src/bug_triage/app.py
git commit -m "feat: full pipeline — vision + similarity + branching ui"
```

---

## Task 12: Demo prep

- [ ] **Step 1: Pick 3 demo cases**

| Case | Slack message to paste | Expected path |
|---|---|---|
| Duplicate (text) | exact wording of `SNP-285` "Search by 'curry curry' returns 500" | "Looks like a duplicate" → SNP-285 |
| Novel (text) | "Vector search KNN returns identical recipes after deploy yesterday — embeddings issue?" | "New bug — no similar found" |
| Screenshot | screenshot of any 5xx error page + caption "search broken in prod" | bot describes screenshot, finds similar OR drafts new |

- [ ] **Step 2: Tune the threshold**

Run all 3 cases, note the actual similarity scores. If duplicates are scoring <0.70, lower `SIMILARITY_THRESHOLD` in `.env`. If novel bugs are wrongly flagged as duplicates, raise it.

- [ ] **Step 3: Add a `## Demo` section to `README.md`**

```markdown
## Demo

1. **Duplicate detection.** Paste real wording of `SNP-285`. Bot replies with
   "🔎 Looks like a duplicate" + 92% match. Click "Link" → comment lands on
   SNP-285. ~10 seconds end-to-end.
2. **New bug.** Paste a clearly novel bug. Bot replies with "📝 New bug —
   no similar found" + draft. Click "Create" → new SNP ticket created.
3. **Screenshot.** Drag a screenshot of a 5xx error. Bot describes what's on
   screen, finds (or doesn't find) a similar ticket, proposes action.
```

- [ ] **Step 4: Commit**

```bash
git add README.md
git commit -m "docs: demo script with 3 cases"
```

---

## Self-review checklist

Before declaring done:

- [ ] Bot ignores its own messages and messages outside the configured channel.
- [ ] Bot handles text-only, image-only, and text+image messages.
- [ ] Both buttons work and update the original message (no duplicate replies).
- [ ] Comment-on-existing references the original Slack reporter via `<@user>`.
- [ ] Created tickets credit the original Slack reporter in the description.
- [ ] LLM JSON parsing failures don't crash the bot — they post a graceful error in the thread.
- [ ] Similarity threshold is read from env, not hardcoded.
- [ ] No real API calls in unit tests — `MagicMock` LLM and Jira fixtures only.
- [ ] `.env` is in `.gitignore`.

---

## Cut-list (if time runs short)

In order — drop later items first:

1. **Drop the screenshot path.** Text-only is still a great demo. Saves ~45 min.
2. **Drop the "Create new anyway" button on the duplicate card.** Just leave the link button. Slightly less flexible, much simpler block builder.
3. **Drop Confluence flow context.** Pass empty string to the analyzer. Saves Task 7 entirely.
4. **Drop the 2-button branching.** Always draft + always show the create button + add a *"⚠️ Possibly similar to SNP-XXX"* note above when score >= threshold. Simpler block flow, same demo wow.
5. **Drop Slack entirely.** Fall back to a CLI: `python -m bug_triage.cli "<bug text>"`. Worst case but still demo-able.

---

## Stretch goals (only if everything else is rock solid)

- **Reaction trigger:** ignore most messages, only triage when someone reacts `:bug:` to a message. Eliminates classifier needs and false positives.
- **Multi-screenshot:** support multiple images in one message and combine descriptions.
- **Live Discovery probe:** add a tool that the analyzer can call to actually run the failing query against staging Discovery and include the response in the ticket.
- **Embedding-based similarity:** replace the LLM ranker with cached embeddings of all SNP bugs for sub-second search at scale.
- **Auto-label:** apply Jira labels (`likely-qus`, `likely-indexer`, etc.) based on `likely_services`.
