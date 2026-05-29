#!/usr/bin/env bash
# scripts/presenter.sh — slow-paced demo that pauses between cases so you
# can talk over each step. Press Enter to advance.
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

# ANSI helpers
B=$'\033[1m'
G=$'\033[32m'
Y=$'\033[33m'
C=$'\033[36m'
D=$'\033[2m'
N=$'\033[0m'

clear

cat <<EOF
${B}bug-triage-analyzer — live demo${N}
${D}Three cases, same CLI, real Bedrock + real Jira (read-only).${N}

Each case waits for you to press ${B}Enter${N} before running.

Setup recap:
  • LLM:   AWS Bedrock (Sonnet 4.5)
  • Jira:  hellofresh.atlassian.net, project SNP, last 30 bugs
  • Mode:  read-only — no tickets written, no comments posted

EOF
read -rp "Press Enter to begin… "

next() {
    echo
    echo "${D}─────────────────────────────────────────────────────────────${N}"
    read -rp "${D}Press Enter to run the next case…${N} "
}

# ---------- CASE 1 ----------
clear
cat <<EOF
${B}${G}CASE 1 — same problem (verbatim symptom of an existing bug)${N}

${B}Story:${N} a developer pings the channel saying production search is
returning 500 errors for the query "curry curry" on hellofresh_us.
This bug already exists in Jira (SNP-285) but the reporter hasn't seen it.

${B}What we expect:${N} the bot finds SNP-285 with a high match score and
suggests linking the new report rather than creating a duplicate.

${B}Command:${N}
  ${C}python -m bug_triage.cli "production search returns HTTP 500 when
  the query is 'curry curry' on tenant hellofresh_us. Internal call to
  QUS /process is failing."${N}
EOF
read -rp "Press Enter to run… "
echo
python -m bug_triage.cli "production search returns HTTP 500 when the query is 'curry curry' on tenant hellofresh_us. Internal call to QUS /process is failing."
next

# ---------- CASE 2 ----------
clear
cat <<EOF
${B}${Y}CASE 2 — similar problem (different wording, same root cause)${N}

${B}Story:${N} a PM (not the original reporter) says customers are searching
for "bowl" and getting 0 results. SNP-303 already covers this, but it
uses different language. Keyword search wouldn't find it.

${B}What we expect:${N} the bot still recognizes SNP-303 as the duplicate
because it understands the *meaning*, not just the words.

${B}This is the most important case — the value of the bot.${N}

${B}Command:${N}
  ${C}python -m bug_triage.cli "customers on hellofresh_us are searching
  for 'bowl' and getting 0 results, even though the catalog has dozens
  of products with the word 'bowls' in the title."${N}
EOF
read -rp "Press Enter to run… "
echo
python -m bug_triage.cli "customers on hellofresh_us are searching for 'bowl' and getting 0 results, even though the catalog has dozens of products with the word 'bowls' in the title. We saw this in the support channel today."
next

# ---------- CASE 3 ----------
clear
cat <<EOF
${B}${C}CASE 3 — new problem (no duplicate exists)${N}

${B}Story:${N} an SRE reports something we genuinely haven't seen before:
after a Vector deploy, the recommender returns identical top-10 recipes
for every customer. Embedding collapse. Nothing in recent SNP history
matches.

${B}What we expect:${N} no match → bot drafts a structured Jira ticket
with Symptom, Suspected area, Goal, and Next diagnostics. Reporter
clicks "Create" and the ticket goes into Jira with a consistent shape.

${B}Command:${N}
  ${C}python -m bug_triage.cli "after yesterday's 4pm Vector service
  deploy, KNN recommendations are returning the same top-10 recipes
  for every customer profile. Embeddings appear to have collapsed."${N}
EOF
read -rp "Press Enter to run… "
echo
python -m bug_triage.cli "after yesterday's 4pm Vector service deploy, KNN recommendations are returning the same top-10 recipes for every customer profile, regardless of dietary preferences. Embeddings appear to have collapsed across all queries. Affecting prod for ~30 min."
next

# ---------- WRAP ----------
clear
cat <<EOF
${B}${G}✅ Demo complete.${N}

${B}What you saw:${N}
  1. Verbatim duplicate    → matched SNP-285 (high score)
  2. Semantic duplicate    → matched SNP-303 (medium-high score)
  3. Genuinely new bug     → no match, drafted ticket with Goal + diagnostics

${B}Why it matters:${N}
  • Today, every bug becomes a new SNP ticket — manual dedup is zero.
  • This bot intercepts at report time and prevents duplicates.
  • For new bugs, it produces a consistent ticket shape so the on-call
    engineer doesn't lose 30-60 min figuring out which service to look at.

${B}Next steps (optional, if time permits):${N}
  • ${C}python -m bug_triage.cli "..." --create --dry-run${N}
      Shows the exact Jira payload the bot would write (no actual write).
  • ${C}python -m bug_triage.cli "..." --create${N}
      Actually creates the ticket. New SNP-XXX appears in Jira.
  • ${C}python -m bug_triage.cli "..." --link SNP-285${N}
      Posts a comment on SNP-285 linking the duplicate report.

EOF
