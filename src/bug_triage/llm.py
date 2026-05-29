"""Anthropic Claude adapter — supports text + vision against either the
direct Anthropic API or AWS Bedrock.

Both backends expose the same `.messages.create(...)` surface, so once the
client is built we treat them identically.
"""

from __future__ import annotations

import base64
from typing import Any, Protocol

DEFAULT_DIRECT_MODEL = "claude-sonnet-4-5"
DEFAULT_BEDROCK_MODEL = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"


class LLM(Protocol):
    def complete(self, system: str, user: str) -> str: ...
    def complete_with_image(
        self, system: str, user: str, image_bytes: bytes, media_type: str
    ) -> str: ...


def make_anthropic_client(api_key: str) -> Any:
    """Build a direct-Anthropic client."""
    from anthropic import Anthropic

    return Anthropic(api_key=api_key)


def make_bedrock_client(aws_region: str) -> Any:
    """Build an AWS Bedrock client.

    AWS credentials are picked up from the standard boto3 chain:
    env vars (AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN),
    ~/.aws/credentials, AWS_PROFILE, or an IAM role.
    """
    from anthropic import AnthropicBedrock

    return AnthropicBedrock(aws_region=aws_region)


class ClaudeLLM:
    """LLM adapter usable with either Anthropic or AnthropicBedrock clients."""

    def __init__(self, client: Any, model: str) -> None:
        self._client = client
        self._model = model

    def complete(self, system: str, user: str) -> str:
        resp = self._client.messages.create(
            model=self._model,
            max_tokens=2048,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return _extract_text(resp)

    def complete_with_image(
        self, system: str, user: str, image_bytes: bytes, media_type: str
    ) -> str:
        b64 = base64.standard_b64encode(image_bytes).decode("ascii")
        resp = self._client.messages.create(
            model=self._model,
            max_tokens=2048,
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": b64,
                            },
                        },
                        {"type": "text", "text": user},
                    ],
                }
            ],
        )
        return _extract_text(resp)


def _extract_text(resp) -> str:
    return "".join(b.text for b in resp.content if b.type == "text").strip()


class VerboseLLM:
    """Decorator that logs every LLM call/response to stderr.

    Wrap an existing ClaudeLLM with this when you want to see the raw
    prompts the bot is sending and the raw JSON Claude returns. Useful
    when iterating on prompts or debugging unexpected scores.
    """

    def __init__(self, inner: "ClaudeLLM") -> None:
        self._inner = inner
        self._call_no = 0

    def _print(self, label: str, text: str, max_chars: int = 1200) -> None:
        import sys

        sep = "─" * 70
        if len(text) > max_chars:
            shown = (
                text[:max_chars]
                + f"\n… [truncated, {len(text) - max_chars} more chars]"
            )
        else:
            shown = text
        print(f"\n{sep}\n{label}\n{sep}\n{shown}", file=sys.stderr)

    def complete(self, system: str, user: str) -> str:
        import sys

        self._call_no += 1
        n = self._call_no
        print(f"\n▶ LLM CALL #{n} (text)", file=sys.stderr)
        self._print(f"#{n} SYSTEM", system)
        self._print(f"#{n} USER", user)
        result = self._inner.complete(system, user)
        self._print(f"#{n} RESPONSE", result)
        return result

    def complete_with_image(
        self, system: str, user: str, image_bytes: bytes, media_type: str
    ) -> str:
        import sys

        self._call_no += 1
        n = self._call_no
        print(
            f"\n▶ LLM CALL #{n} (vision, {len(image_bytes)} bytes, {media_type})",
            file=sys.stderr,
        )
        self._print(f"#{n} SYSTEM", system)
        self._print(f"#{n} USER", user)
        result = self._inner.complete_with_image(system, user, image_bytes, media_type)
        self._print(f"#{n} RESPONSE", result)
        return result
