# Architecture

## Goal

Reduce manual bug triage on the SNP team by:

1. **Detecting duplicates** before they become new tickets.
2. **Structuring novel bugs** into a consistent ticket shape (Symptom / Suspected area / Goal / Next diagnostics) so the on-call engineer doesn't burn 30-60 min figuring out which service to look at.

Human-in-the-loop: nothing is written to Jira without explicit user action (`--create` or `--link` on the CLI, button click in Slack).

## High-level pipeline

```mermaid
graph TD
    A[Bug report<br/>text and/or screenshot]:::accent0 --> B{Has image?}
    B -->|yes| C[Claude Vision<br/>describes screenshot]:::accent1
    B -->|no| D[Use text only]
    C --> E[Unified bug text]
    D --> E
    E --> F[Fetch 30 most recent<br/>SNP bugs from Jira]:::accent2
    F --> G[Claude ranks similarity<br/>across all candidates]:::accent2
    E --> H[Claude drafts<br/>a new ticket proposal]:::accent3
    G --> I{Top score >= threshold?}
    I -->|yes| J[Show duplicate card:<br/>Link / Create-anyway]:::accent4
    I -->|no| K[Show draft card:<br/>Create]:::accent5
    J --> L[User chooses Link]
    J --> M[User chooses Create]
    K --> M
    L --> N[Comment on existing ticket]:::accent6
    M --> O[Create new SNP ticket]:::accent7
```

## Module map

```
src/bug_triage/
├── cli.py            # argparse entry point. Three modes:
│                     #   default (analyze + propose)
│                     #   --create (write new ticket)
│                     #   --link SNP-XXX (comment on existing ticket)
│                     # +--verbose: log every LLM I/O to stderr
│
├── slack_app.py      # Slack Bolt entry point (Socket Mode).
│                     # Same pipeline as CLI, different I/O layer.
│
├── config.py         # Frozen dataclass. Loads from .env.
│                     # Validates required vs optional vars per backend.
│
├── llm.py            # Two factories:
│                     #   make_anthropic_client (direct API)
│                     #   make_bedrock_client   (AWS Bedrock)
│                     # ClaudeLLM adapter wraps either.
│                     # VerboseLLM decorator logs all I/O.
│
├── prompts.py        # System prompts for vision / similarity / analyzer.
│
├── vision.py         # describe_image_bytes / describe_image_file.
│                     # Used by both CLI (file path) and Slack (downloaded bytes).
│
├── jira_search.py    # fetch_recent_bugs(jira) -> List[ExistingBug]
│                     # rank_similarity(text, bugs, llm) -> List[SimilarityCandidate]
│
├── analyzer.py       # draft_new_ticket(text, llm) -> Draft
│                     # Returns structured ticket: summary, services, description.
│
├── jira_client.py    # create_bug_ticket / comment_on_ticket.
│                     # Thin wrapper over atlassian-python-api.
│
└── blocks.py         # Slack Block Kit builders.
                      # Four templates: similar / draft / linked / created.
                      # + build_error_blocks for failure paths.
```

## Layered design

```mermaid
graph BT
    subgraph Adapters
        CLI[cli.py]:::accent0
        Slack[slack_app.py]:::accent2
    end
    subgraph Core
        Search[jira_search.py]:::accent3
        Analyzer[analyzer.py]:::accent3
        Vision[vision.py]:::accent3
    end
    subgraph Infra
        LLM[llm.py - ClaudeLLM]:::accent4
        Jira[jira_client.py]:::accent5
        Blocks[blocks.py]:::accent6
    end
    subgraph External
        Bedrock[(AWS Bedrock)]
        Anthropic[(Anthropic API)]
        JiraAPI[(Atlassian)]
        SlackAPI[(Slack)]
    end

    CLI --> Search & Analyzer & Vision
    Slack --> Search & Analyzer & Vision & Blocks
    Search --> LLM
    Analyzer --> LLM
    Vision --> LLM
    LLM --> Bedrock
    LLM --> Anthropic
    Search --> Jira
    Slack --> Jira
    CLI --> Jira
    Jira --> JiraAPI
    Slack -.posts.-> SlackAPI
```

**Key principles:**

- **Core modules don't import from adapters.** `jira_search.py` doesn't know whether it's being called from CLI or Slack.
- **LLM is an interface, not a class.** `ClaudeLLM` and `VerboseLLM` both implement the `LLM` Protocol; tests pass `MagicMock()`.
- **Same pipeline, different render.** CLI prints to terminal; Slack renders Block Kit. Both call the same `rank_similarity(...)` and `draft_new_ticket(...)`.

## Data flow per request

For a single bug report:

| Step | Cost (rough) | Latency (rough) | What it does |
|---|---|---|---|
| 1. Build unified text | $0 | <100ms | If image attached, Claude Vision describes it (~1500 tokens) and merges with text |
| 2. Fetch recent bugs | $0 | 500-1500ms | One Jira REST call: `project = SNP AND issuetype = Bug ORDER BY created DESC LIMIT 30` |
| 3. Similarity ranking | ~$0.01 (Sonnet) | 3-7s | One Claude call. Input ~26K tokens (30 bugs × ~800 chars each + new bug + system prompt). Output ~1K tokens (JSON array of 30 scored entries) |
| 4. Draft proposal | ~$0.005 (Sonnet) | 2-4s | One Claude call. Input ~1K tokens. Output ~500 tokens (JSON object with summary/services/description) |
| 5. Render | $0 | <50ms | Format and print/post |
| **Total** | **~$0.015 per report** | **~8-15s** | |

On Opus 4.7, multiply LLM costs by ~5× and latency by ~2×.

## State management

The CLI is **stateless** — every invocation is independent.

The Slack adapter has one piece of in-process state: a `dict[str, Pending]` keyed by the bot's reply timestamp. When the bot posts a card with buttons, it stashes the draft and the original report there; when a button is clicked, the handler pops the entry, takes the action, and updates the message.

```python
# slack_app.py
@dataclass
class Pending:
    unified_text: str
    draft: Draft
    top_candidate: Optional[SimilarityCandidate]
    reporter_user_id: str

_PENDING: dict[str, Pending] = {}
```

**A process restart loses pending interactions.** If a user clicks a button after a restart, they see "Sorry, I lost the context for this report." Acceptable for a hackathon; would be replaced with Redis or a small SQLite cache for production.

The reason we don't put the data in the Slack button's `value` field: Slack caps `value` at ~2000 chars, and a full draft description plus the original report doesn't fit reliably.

## LLM provider abstraction

```mermaid
graph LR
    Code[ClaudeLLM] --> Client{Anthropic SDK<br/>messages.create}
    Client -->|provider=anthropic| Direct[(api.anthropic.com)]
    Client -->|provider=bedrock| BR[(bedrock-runtime<br/>regional endpoint)]
```

Both backends expose the same `.messages.create(...)` API. The only differences:

- **`Anthropic(api_key=...)`** uses an Anthropic API key; model ids look like `claude-sonnet-4-5`.
- **`AnthropicBedrock(aws_region=...)`** uses AWS credentials (env / SSO / IAM); model ids look like `eu.anthropic.claude-sonnet-4-5-20250929-v1:0` (regional inference profile).

Switching is a single env-var change: `LLM_PROVIDER=anthropic` ↔ `LLM_PROVIDER=bedrock`.

## Why these choices

### Why an LLM ranker instead of embeddings?
We have ~30-50 bugs in the candidate pool. At that scale, sending all candidates to Claude in one call is faster, cheaper, and more accurate than building an embedding index. **At 1000+ candidates** we'd switch to embeddings + a smaller LLM rerank step.

### Why fetch all bugs every time instead of caching?
Latency is dominated by the LLM call (3-7s), not the Jira fetch (500ms-1.5s). Caching adds complexity and creates staleness bugs. We re-fetch every request.

### Why no `status != Closed` filter?
Closed bugs are still useful for duplicate detection — many bugs reoccur or have similar root causes. We rank against all 30 most recent bugs regardless of status.

### Why Socket Mode for Slack?
No public URL needed. Bot makes an outbound websocket to Slack. Easier to run locally for a hackathon; trivial to deploy later (single long-running container).

### Why human-in-the-loop?
Auto-creating tickets is dangerous (false positives become noise). Auto-linking is dangerous (could comment on the wrong ticket). We make the bot propose, the human decides. The 1-click button design keeps the friction near zero.

## Test architecture

```
tests/
├── test_analyzer.py       Pure logic: draft_new_ticket() with MagicMock LLM
├── test_blocks.py         Pure logic: Block Kit JSON shape
├── test_cli.py            argparse-level smoke tests
├── test_jira_search.py    rank_similarity() with MagicMock LLM + JSON fixture
├── test_llm_verbose.py    VerboseLLM wrapper logs to stderr correctly
└── fixtures/
    └── recent_bugs.json   6 real SNP bugs (trimmed), used as ranker input
```

**No test hits Bedrock or Jira.** The LLM is always a `MagicMock`. Fast (<200ms), free, repeatable. End-to-end validation is done manually with `--verbose` against real services (see [demo.md](demo.md)).
