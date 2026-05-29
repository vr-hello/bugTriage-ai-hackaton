#!/usr/bin/env bash
# scripts/demo.sh — run 3 representative bug-triage cases.
# Read-only by default: this does NOT write to Jira (that needs --create / --link).
set -e

cd "$(dirname "$0")/.."

if [[ -z "${VIRTUAL_ENV:-}" && -f ".venv/bin/activate" ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

if [[ "$(grep -E '^LLM_PROVIDER=' .env 2>/dev/null | cut -d= -f2)" == "bedrock" ]]; then
    if [[ -z "${AWS_PROFILE:-}" && -z "${AWS_ACCESS_KEY_ID:-}" ]]; then
        echo "⚠️  LLM_PROVIDER=bedrock but no AWS_PROFILE / AWS_ACCESS_KEY_ID set."
        echo "   Run:   aws sso login --profile <your-profile>"
        echo "          export AWS_PROFILE=<your-profile>"
        exit 1
    fi
fi

separator() {
    echo
    echo "=================================================================="
    echo "  $1"
    echo "=================================================================="
}

separator "CASE 1 — SAME problem (expected: matches SNP-285, ~90%+)"
echo "Bug: 'curry curry' search returns 500 — verbatim symptom from SNP-285"
python -m bug_triage.cli \
    "production search returns HTTP 500 when the query is 'curry curry' on tenant hellofresh_us. Internal call to QUS /process is failing."

separator "CASE 2 — SIMILAR problem (expected: matches SNP-303 'Bowl', ~70-90%)"
echo "Bug: 'bowl' returns no results — same root cause as SNP-303, different wording"
python -m bug_triage.cli \
    "customers on hellofresh_us are searching for 'bowl' and getting 0 results, even though the catalog has dozens of products with the word 'bowls' in the title. We saw this in the support channel today."

separator "CASE 3 — NEW problem (expected: no match, drafts a new ticket)"
echo "Bug: Vector embedding collapse — nothing like this in recent SNP history"
python -m bug_triage.cli \
    "after yesterday's 4pm Vector service deploy, KNN recommendations are returning the same top-10 recipes for every customer profile, regardless of dietary preferences. Embeddings appear to have collapsed across all queries. Affecting prod for ~30 min."

echo
echo "=================================================================="
echo "  ✅ Demo complete. Score interpretation:"
echo "     >=0.70  → 'SIMILAR TICKET FOUND' card with --link command"
echo "     <0.70   → 'SUGGESTED NEW TICKET' card with --create command"
echo "  Tune SIMILARITY_THRESHOLD in .env if needed."
echo "=================================================================="
