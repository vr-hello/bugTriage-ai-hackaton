"""Centralized config loaded from .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    # LLM backend: "anthropic" (direct) or "bedrock" (AWS).
    llm_provider: str
    anthropic_model: str

    # Direct-provider creds (only required when llm_provider == "anthropic")
    anthropic_api_key: str

    # Bedrock settings (only used when llm_provider == "bedrock").
    # AWS credentials themselves come from the standard boto3 chain
    # (env vars, ~/.aws/credentials, IAM role, etc.) — not from .env.
    aws_region: str

    # Atlassian
    atlassian_base_url: str
    atlassian_user_email: str
    atlassian_api_token: str
    jira_project_key: str
    jira_issue_type: str

    # Tuning
    similarity_threshold: float
    recent_bugs_limit: int
    flow_doc_page_id: str

    # Slack (only required when running the slack_app listener)
    slack_bot_token: str
    slack_app_token: str
    slack_channel_id: str
    # If non-empty, the bot only triggers on messages containing
    # at least one of these keywords (case-insensitive). Empty = trigger on all.
    slack_trigger_keywords: tuple[str, ...]

    @classmethod
    def from_env(cls) -> "Config":
        def req(name: str) -> str:
            val = os.environ.get(name)
            if not val:
                raise RuntimeError(
                    f"Missing required env var: {name}. "
                    f"Copy .env.example to .env and fill it in."
                )
            return val

        provider = os.environ.get("LLM_PROVIDER", "anthropic").strip().lower()
        if provider not in ("anthropic", "bedrock"):
            raise RuntimeError(
                f"LLM_PROVIDER must be 'anthropic' or 'bedrock', got {provider!r}."
            )

        # Default model differs per provider.
        default_model = (
            "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
            if provider == "bedrock"
            else "claude-sonnet-4-5"
        )

        # API key only required for the direct provider.
        api_key = (
            req("ANTHROPIC_API_KEY")
            if provider == "anthropic"
            else os.environ.get("ANTHROPIC_API_KEY", "")
        )

        return cls(
            llm_provider=provider,
            anthropic_model=os.environ.get("ANTHROPIC_MODEL", default_model),
            anthropic_api_key=api_key,
            aws_region=os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1",
            atlassian_base_url=req("ATLASSIAN_BASE_URL"),
            atlassian_user_email=req("ATLASSIAN_USER_EMAIL"),
            atlassian_api_token=req("ATLASSIAN_API_TOKEN"),
            jira_project_key=os.environ.get("JIRA_PROJECT_KEY", "SNP"),
            jira_issue_type=os.environ.get("JIRA_ISSUE_TYPE", "Bug"),
            similarity_threshold=float(os.environ.get("SIMILARITY_THRESHOLD", "0.70")),
            recent_bugs_limit=int(os.environ.get("RECENT_BUGS_LIMIT", "30")),
            flow_doc_page_id=os.environ.get("FLOW_DOC_PAGE_ID", ""),
            slack_bot_token=os.environ.get("SLACK_BOT_TOKEN", ""),
            slack_app_token=os.environ.get("SLACK_APP_TOKEN", ""),
            slack_channel_id=os.environ.get("SLACK_CHANNEL_ID", ""),
            slack_trigger_keywords=tuple(
                kw.strip().lower()
                for kw in os.environ.get("SLACK_TRIGGER_KEYWORDS", "").split(",")
                if kw.strip()
            ),
        )
