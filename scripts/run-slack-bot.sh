#!/usr/bin/env bash
# scripts/run-slack-bot.sh — start the Socket Mode listener.
# Reads SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SLACK_CHANNEL_ID from .env.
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

exec python -m bug_triage.slack_app
