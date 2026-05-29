#!/usr/bin/env bash
# scripts/check.sh — verify .env, Jira creds, and Bedrock connectivity
# before running the real demo. Run this once after editing .env.
set -e

cd "$(dirname "$0")/.."

if [[ -z "${VIRTUAL_ENV:-}" && -f ".venv/bin/activate" ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

echo "1/3  Loading config..."
python -c "
from bug_triage.config import Config
c = Config.from_env()
print(f'     provider={c.llm_provider}  model={c.anthropic_model}')
print(f'     aws_region={c.aws_region}  jira_project={c.jira_project_key}  threshold={c.similarity_threshold}')
"

echo "2/3  Checking Jira authentication..."
python -c "
from bug_triage.config import Config
from bug_triage.jira_client import make_client
c = Config.from_env()
j = make_client(c.atlassian_base_url, c.atlassian_user_email, c.atlassian_api_token)
me = j.myself()
print(f'     authenticated as {me[\"emailAddress\"]} ({me.get(\"displayName\", \"\")})')
"

echo "3/3  Checking Bedrock invoke (1 small ping)..."
python -c "
from bug_triage.config import Config
from bug_triage.llm import make_anthropic_client, make_bedrock_client, ClaudeLLM
c = Config.from_env()
client = (
    make_bedrock_client(c.aws_region)
    if c.llm_provider == 'bedrock'
    else make_anthropic_client(c.anthropic_api_key)
)
llm = ClaudeLLM(client=client, model=c.anthropic_model)
out = llm.complete('Reply with exactly the word OK and nothing else.', 'ping')
print(f'     model replied: {out!r}')
"

echo
echo "✅ All checks passed. Run ./scripts/demo.sh to see the 3 cases."
