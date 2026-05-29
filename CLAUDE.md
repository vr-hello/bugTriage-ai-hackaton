# CLAUDE.md — guide for AI agents working on this repo

This file is for AI coding agents (Claude Code, Codex, Cursor, Zed agent, etc.)
working on the bug-triage-analyzer codebase. Humans, see `README.md`.

## What this project is

A CLI + Slack bot that triages production bug reports for the HelloFresh
**Search & Personalization (SNP)** team. For each report it:

1. Fetches the 30 most recent SNP bugs from Jira.
2. Asks Claude to rank similarity against the new report.
3. Either points at a likely duplicate, or drafts a structured new ticket
   (Symptom / Suspected area / Goal / Next diagnostics).
4. Waits for explicit human action (`--create` / `--link` on CLI, button
   click in Slack) before writing to Jira. **Human-in-the-loop is non-negotiable.**

Built as a hackathon project. Quality bar: production-shaped code, hackathon-shaped scope.

## Repository layout

```
bugTriageAnalyzer/
├── src/bug_triage/         All Python source. Core modules don't import adapters.
├── tests/                  pytest. LLM and Jira are always mocked. <200ms total.
├── scripts/                Bash helpers (check, demo, presenter, run-slack-bot).
├── docs/                   Markdown docs. Start with README.md, then docs/architecture.md.
├── slack-app-manifest.yaml For Slack app creation (paste into Slack admin UI).
├── .env.example            Required env vars. Real .env is gitignored.
└── pyproject.toml          Deps: anthropic[bedrock], atlassian-python-api, slack-bolt, dotenv.
```

For module-level breakdown, see [`docs/architecture.md`](docs/architecture.md).

## Conventions

- **Python 3.11+.** `from __future__ import annotations` everywhere.
- **Frozen dataclasses** for value objects (`Config`, `Draft`, `ExistingBug`, etc.).
- **`Protocol` for the LLM interface.** `ClaudeLLM` and `VerboseLLM` both implement it; tests pass `MagicMock`.
- **Adapters are thin.** Business logic lives in `jira_search.py`, `analyzer.py`, `vision.py`. CLI and Slack are render layers.
- **No global mutable state.** Exception: the in-memory pending-interactions cache in `slack_app.py` (`_PENDING: dict`); explicitly noted as hackathon trade-off.
- **Errors surface to the user.** The CLI catches and prints `❌ TypeName: message`. The Slack adapter posts an error block. We don't swallow exceptions silently.
- **Lenient JSON parsing.** LLM responses occasionally come wrapped in code fences; `rank_similarity` and `draft_new_ticket` strip them defensively.
- **Comments explain *why*, not *what*.** Don't add `# increment counter` style comments.

## Don't do these things

1. **Don't write to Jira without explicit user action.** No "auto-create on high confidence". The whole point of the bot is to keep a human in the loop.
2. **Don't add real-network calls to tests.** Tests must remain fast (<1s total) and free. Use `MagicMock` for LLM, fixture JSON for Jira.
3. **Don't commit `.env`** or anything containing real tokens. `.gitignore` already excludes it; verify before committing.
4. **Don't change the LLM Protocol** without updating both `ClaudeLLM` and `VerboseLLM`. Both must stay in sync.
5. **Don't introduce a database** without strong justification. The current scope doesn't need persistence beyond an in-process dict.
6. **Don't expand scope** to "auto-link similar tickets in the background" or "weekly digest of duplicates" without user confirmation. That's mission creep.

## When making changes

### Workflow

1. **Read** `docs/architecture.md` to understand the layering.
2. **Read** the existing test for the module you're modifying.
3. **Add or update tests first** when the change is testable (new logic, new branch, bug fix).
4. **Make the smallest change that solves the problem.** Avoid drive-by refactors.
5. **Run `pytest`** before declaring done. Must be 100% passing.
6. **Run `python -m bug_triage.cli "<text>" -v`** for a quick end-to-end smoke when you've changed prompts, ranking, or drafting.

### Where to add things

| You want to… | File |
|---|---|
| Change a prompt | `src/bug_triage/prompts.py` |
| Add a new CLI flag | `src/bug_triage/cli.py` `_build_parser()` |
| Tune the similarity threshold | `.env` (`SIMILARITY_THRESHOLD`), not code |
| Support a new LLM provider | New factory in `src/bug_triage/llm.py`, plumb through `Config.from_env` |
| Change Slack card layout | `src/bug_triage/blocks.py` |
| Add a new Slack interaction | New `@app.action(...)` handler in `src/bug_triage/slack_app.py` |
| Add an automated test for a regression | New test fn in `tests/test_<module>.py`, follow existing patterns |
| Pull richer Jira fields (labels, assignee, comments) | `fetch_recent_bugs` in `jira_search.py` |

## Running things

```bash
# Install
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env       # then edit

# Tests
pytest                      # all
pytest -v                   # with names
pytest tests/test_jira_search.py -v   # one file
pytest -k similarity        # by keyword

# Sanity check (env, Jira auth, Bedrock invoke)
./scripts/check.sh

# Live run
python -m bug_triage.cli "your bug text"           # default: analyze + propose
python -m bug_triage.cli "your bug text" -v        # verbose: full LLM I/O on stderr
python -m bug_triage.cli "your bug text" --create --dry-run   # preview write
python -m bug_triage.cli "your bug text" --create  # actually write
python -m bug_triage.cli "your bug text" --link SNP-XXX        # comment on existing

# Demo
./scripts/demo.sh           # automated, all 3 cases back-to-back
./scripts/presenter.sh      # paced for live demo, presses-to-advance

# Slack
./scripts/run-slack-bot.sh  # Socket Mode listener
```

## Common pitfalls

- **AWS SSO tokens expire fast** (default 1h). Symptom: `RuntimeError: could not resolve credentials from session`. Fix: `aws sso login --profile $AWS_PROFILE`.
- **Bedrock model id ↔ region mismatch.** `eu.anthropic.…` only works in EU regions; `us.anthropic.…` only in US. Symptom: `BadRequestError: model identifier is invalid`.
- **macOS has `python3` not `python`.** Activate the venv (`source .venv/bin/activate`) so `python` resolves to the venv's binary.
- **`json.dumps()` escapes emoji.** Use `ensure_ascii=False` in tests when checking emoji presence in serialized blocks.
- **Slack button `value` field caps at ~2000 chars.** Don't try to stuff a full draft description into it; use the in-process cache instead (already done in `slack_app.py`).
- **Description format on Jira Cloud** may need ADF format on some tenants. The current code sends plain text; if creation fails with an ADF complaint, wrap the description.

## Testing philosophy

- **Tests cover logic around the LLM, not the LLM itself.** We don't validate that "this prompt produces this answer" — that's an integration concern. We validate that *given* an LLM response, the code parses, sorts, threshold-compares, and renders correctly.
- **Fixtures are real data, trimmed.** `tests/fixtures/recent_bugs.json` is 6 actual SNP bugs with descriptions truncated.
- **End-to-end LLM behavior is validated manually with `--verbose`.** Cheaper than running real Bedrock calls in CI.
- **Slack handlers are not fully unit-tested.** They're glue with Slack-specific event objects; mocking the full event shape is high-effort and low-value. The block builders, however, are fully tested in `test_blocks.py`.

## If you're stuck

- **What's the project for?** → `README.md` and `docs/demo.md`.
- **Where does X live?** → `docs/architecture.md` module map.
- **How do I deploy / publish to Slack?** → `docs/integration.md` and `docs/slack-setup.md`.
- **What does the LLM actually see?** → run with `-v` and read stderr.
- **Why does my test fail?** → `pytest -v --tb=long` for full traceback.

## A note on style

The codebase favors **clarity and pragmatism over cleverness**. If you're tempted to add a metaclass, a `@property`-laden builder, or a 5-level inheritance hierarchy: don't. The current code is ~1000 lines across 9 modules. Keep it that way unless adding something that pays for its own complexity.
