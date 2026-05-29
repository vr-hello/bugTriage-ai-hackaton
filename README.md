# bugTriageAnalyzer

CLI that triages prod bug reports for the **Search & Personalization (SNP)**
team. Given a free-text bug description (and optionally a screenshot), it:

1. Pulls the most recent SNP bugs from Jira.
2. Uses Claude to rank similarity against existing tickets.
3. **Either** points you at a likely duplicate (with link to comment-link
   onto it), **or** drafts a new ticket with `## Symptom`, `## Suspected
   area`, `## Goal`, and `## Next diagnostics` — ready to create.

Human-in-the-loop: nothing is written to Jira unless you pass `--create` or
`--link`. Add `--dry-run` to either to preview without writing.

## Why

- ~18 SNP Jira bugs over the last 90 days follow the same shape:
  *"search query X doesn't return expected result Y on tenant Z"*. Several
  are near-duplicates of earlier tickets the reporter didn't know existed.
  Manual de-duplication is currently zero.
- Each bug also costs an engineer 30-60 minutes of triage to figure out
  which of our 6 services is at fault (Discovery / QUS / Indexer /
  MerchRule / Vector / AI Assistant).

## Setup

```bash
cd bugTriageAnalyzer
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Fill in ANTHROPIC_API_KEY, ATLASSIAN_USER_EMAIL, ATLASSIAN_API_TOKEN
```

### Using AWS Bedrock instead of the direct Anthropic API

Set `LLM_PROVIDER=bedrock` in `.env`. The CLI will use `AnthropicBedrock`,
which picks up AWS credentials from the standard boto3 chain (env vars,
`~/.aws/credentials`, `AWS_PROFILE`, or an IAM role) — you do **not** put
AWS keys in `.env`.

```env
LLM_PROVIDER=bedrock
AWS_REGION=us-east-1
# Default Bedrock model is the Sonnet 4.5 cross-region inference profile.
# Override if your account uses a different model id:
# ANTHROPIC_MODEL=us.anthropic.claude-sonnet-4-5-20250929-v1:0
```

Then authenticate however you normally do, e.g.:

```bash
export AWS_PROFILE=your-profile        # or `aws sso login --profile ...`
python -m bug_triage.cli "..."
```

List Bedrock models available in your account:

```bash
aws bedrock list-foundation-models --region us-east-1 \
  --query 'modelSummaries[?contains(modelId, `anthropic.claude`)].modelId'
```

Run unit tests (no API calls; LLM and Jira are mocked):

```bash
pytest -v
```

## CLI demo

### 1. Default mode — analyze and propose

```bash
python -m bug_triage.cli "search returns 500 for 'curry curry' on hellofresh_us"
```

Output (when a similar ticket exists):

```
🔎 SIMILAR TICKET FOUND: SNP-285  (92% match)

  Title: Search by "curry curry" returns 500
  URL:   https://hellofresh.atlassian.net/browse/SNP-285
  Why:   Same repeated-word symptom hitting QUS /process

  Other candidates considered:
    - SNP-374  (40%)  Query takes a very long time to complete
    - SNP-303  (30%)  "Bowl" is not returning results

  To link this report as a comment on SNP-285, run:
    python -m bug_triage.cli '...' --link SNP-285

  Or create a new ticket anyway (probably a duplicate):
    python -m bug_triage.cli '...' --create
```

Output (when nothing similar — note Goal section):

```
📝 NO SIMILAR TICKETS FOUND. SUGGESTED NEW TICKET:

  Summary:         Vector search KNN returns identical recipes after deploy
  Likely services: Vector, AI Assistant

  Description:
    ## Symptom
    KNN search returns the same top-k recipes for unrelated queries
    after the latest deploy.

    ## Suspected area
    Vector service — likely an embedding-collapse or model-loading bug
    in the post-deploy artifact.

    ## Goal
    KNN diversity restored: top-k for distinct queries differ by at least
    50% on a baseline test set.

    ## Next diagnostics
    1. Diff embeddings produced by previous and current deploy.
    2. Check model checksum on running pods.
    3. Roll back and re-test on staging.

  To create this ticket in Jira, run:
    python -m bug_triage.cli '...' --create
```

### 2. With a screenshot

```bash
python -m bug_triage.cli "search broken in prod" --image ~/Desktop/error.png
```

The screenshot is described via Claude vision, then merged with the text
before similarity ranking and drafting.

### 3. Actually create the ticket

```bash
# Preview without writing
python -m bug_triage.cli "..." --create --dry-run

# Write to Jira
python -m bug_triage.cli "..." --create
```

### 4. Link onto an existing ticket

```bash
python -m bug_triage.cli "saw the same thing again today" --link SNP-285
```

## Tuning

Set `SIMILARITY_THRESHOLD` in `.env` (default `0.70`). If your demo's true
duplicates score below it, lower it; if novel bugs are wrongly flagged as
duplicates, raise it.

## Architecture

```
bugTriageAnalyzer/
├── src/bug_triage/
│   ├── cli.py            # argparse entrypoint + output formatting
│   ├── config.py         # .env loading
│   ├── llm.py            # Claude adapter (text + vision)
│   ├── prompts.py        # LLM prompt templates
│   ├── vision.py         # describe local image files
│   ├── jira_search.py    # fetch recent bugs + LLM similarity ranker
│   ├── analyzer.py       # draft new ticket (Symptom/Area/Goal/Next)
│   └── jira_client.py    # create + comment
└── tests/
    ├── test_jira_search.py    # ranker tests, MagicMock LLM
    ├── test_analyzer.py       # draft tests, MagicMock LLM
    ├── test_cli.py            # argparse smoke tests
    └── fixtures/
        └── recent_bugs.json   # 6 real SNP bugs (shape only)
```

## Status

Phase A (CLI) — ✅ done. See `PLAN.md` for the original Slack-bot plan;
Phase B (Slack frontend) is optional and not implemented.

## Documentation

- [`docs/demo.md`](docs/demo.md) — the 3 demo cases, how to run them, live-demo tips.
- [`docs/architecture.md`](docs/architecture.md) — module map, data flow, design choices.
- [`docs/integration.md`](docs/integration.md) — every credential the bot needs, how to publish to Slack, deployment notes.
- [`docs/slack-setup.md`](docs/slack-setup.md) — step-by-step Slack app creation.
- [`CLAUDE.md`](CLAUDE.md) — conventions and gotchas for AI agents working on this code.
