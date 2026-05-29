# Demo guide

How to run the bug-triage CLI locally and walk through the 3 demo cases.

## Pre-demo checklist (run 5-10 min before)

```bash
cd bugTriageAnalyzer

# 1. Make sure AWS SSO is fresh (tokens expire after ~1 hour on most setups)
aws sso login --profile "$AWS_PROFILE"

# 2. End-to-end sanity: env loads, Jira auth works, Bedrock invoke works
./scripts/check.sh
```

You should see:

```
1/3  Loading config...
     provider=bedrock  model=eu.anthropic.claude-sonnet-4-5-20250929-v1:0
     aws_region=eu-west-1  jira_project=SNP  threshold=0.7
2/3  Checking Jira authentication...
     authenticated as you@hellofresh.com (Your Name)
3/3  Checking Bedrock invoke (1 small ping)...
     model replied: 'OK'

✅ All checks passed.
```

If anything fails, don't proceed — fix it first. The most common failure is an expired AWS SSO token; re-run `aws sso login` and try again.

## The 3 demo cases

Each case is a real-world bug-report shape, written to exercise a different part of the matcher. The expected outcomes are based on the real SNP bug history.

### Case 1 — SAME problem (verbatim symptom of an existing bug)

**Story.** A developer pings the channel: production search returns 500 errors for the query `'curry curry'` on `hellofresh_us`. This is **already in Jira as SNP-285** but the reporter doesn't know.

**Expectation.** Bot finds SNP-285 with a high score (≥85%) and proposes linking the new report instead of creating a duplicate.

```bash
python -m bug_triage.cli "production search returns HTTP 500 when the query is 'curry curry' on tenant hellofresh_us. Internal call to QUS /process is failing."
```

### Case 2 — SIMILAR problem (different wording, same root cause)

**Story.** A PM (not the original reporter) says customers searching for `'bowl'` are getting 0 results. **SNP-303 already covers this**, but it uses different language ("bad relevancy", "bowls"). A keyword search wouldn't find it.

**Expectation.** The LLM understands meaning, not just keywords. SNP-303 still surfaces with a 70-90% score. **This is the most important demo moment** — it's where the bot earns its keep.

```bash
python -m bug_triage.cli "customers on hellofresh_us are searching for 'bowl' and getting 0 results, even though the catalog has dozens of products with the word 'bowls' in the title. We saw this in the support channel today."
```

### Case 3 — NEW problem (no duplicate exists)

**Story.** An SRE reports a genuinely novel bug: after a Vector deploy, the recommender returns identical top-10 recipes for every customer (embedding collapse). Nothing in recent SNP history matches.

**Expectation.** No score above threshold → bot drafts a structured Jira ticket with `## Symptom`, `## Suspected area`, `## Goal`, `## Next diagnostics`. Reporter hits `--create` → ticket appears in Jira with consistent shape.

```bash
python -m bug_triage.cli "after yesterday's 4pm Vector service deploy, KNN recommendations are returning the same top-10 recipes for every customer profile, regardless of dietary preferences. Embeddings appear to have collapsed across all queries. Affecting prod for ~30 min."
```

## Three runners — pick by situation

| Runner | When to use | What it does |
|---|---|---|
| `./scripts/presenter.sh` | **Live demo with audience** | Pauses between cases; clears screen; "story" framing for each case; press Enter to advance |
| `./scripts/demo.sh` | Practice run, recording a video | Runs all 3 cases back-to-back |
| Direct CLI calls | Tweaking, one-off testing | Maximum control, write your own bug text |

For the actual presentation, use `./scripts/presenter.sh`.

## Optional finale — write to Jira for real

After the 3 read-only cases, demonstrate the full loop:

```bash
# Preview what would be written, no actual Jira call
python -m bug_triage.cli "<your case 3 text>" --create --dry-run

# Actually create the ticket
python -m bug_triage.cli "<your case 3 text>" --create
```

Output ends with:

```
✅ Created SNP-NNN
   https://hellofresh.atlassian.net/browse/SNP-NNN
```

The URL is real — switch to the browser, click it, and show the structured ticket the bot just wrote. Strong finale.

> ⚠️ **Don't `--create` against the real SNP project unless you're ready to delete the test ticket afterwards.** For a safer demo, change `JIRA_PROJECT_KEY` in `.env` to a personal sandbox project for the live run.

## Inspecting LLM I/O when tuning

Add `-v` (or `--verbose`) to any command:

```bash
python -m bug_triage.cli "your text" -v
```

You'll get on stderr:

- `▶ LLM CALL #1 (text)` — full system prompt, full user prompt (truncated at 1200 chars), and the raw JSON response from Bedrock
- `▶ LLM CALL #2 (text)` — same for the drafting call

Plus on stdout:

- All similarity scores (descending) for every candidate, not just top 3
- The draft, even when a duplicate was matched (so you can compare)

Use this when:

- A score comes back unexpectedly low/high and you want to know why
- You're iterating on prompts in `src/bug_triage/prompts.py`
- You want to A/B different models (`ANTHROPIC_MODEL=… python -m bug_triage.cli "…" -v`)

## Live demo tips

1. **Latency is ~8-15s per case.** Don't apologize for it. Say *"the bot is now ranking against the last 30 SNP bugs using Bedrock Sonnet 4.5"*.
2. **Have the Jira project tab open in a browser.** When the bot says "matches SNP-285", switch tabs to show the real SNP-285. Drives home that this is real data.
3. **Resize your terminal first.** ~120 cols, larger font for the audience.
4. **Pre-recorded fallback.** Run `./scripts/demo.sh > demo-recording.txt` once before the demo. If your live demo breaks for any reason, you have the output to walk through.
5. **Talk track.** Three sentences total:
   - **Case 1:** *"Same bug as SNP-285, worded differently. Bot finds it instantly."*
   - **Case 2:** *"This is the interesting one — the LLM understands meaning, not keywords."*
   - **Case 3:** *"Genuinely new bug. Bot drafts a ticket with the structure we want — symptom, suspected service, goal, diagnostics — so the on-call doesn't burn 30 min figuring out where to start."*

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `RuntimeError: could not resolve credentials from session` | AWS SSO token expired | `aws sso login --profile "$AWS_PROFILE"` |
| `BadRequestError: model identifier is invalid` | Model id doesn't exist in current `AWS_REGION` | Align `ANTHROPIC_MODEL` and `AWS_REGION` (see `.env.example`) |
| `Missing required env var: ATLASSIAN_API_TOKEN` | `.env` not loaded or value blank | `cp .env.example .env`, fill in real values |
| Score is below 0.70 on Case 1 (curry-curry) | LLM was conservative this run | Lower `SIMILARITY_THRESHOLD` to 0.50, OR rerun (LLM scores aren't deterministic) |
| Score is above 0.70 on Case 3 (Vector) | False positive | Raise `SIMILARITY_THRESHOLD` to 0.80, OR pick a different "new" case |
| `command not found: python` | Venv not activated | `source .venv/bin/activate` |
