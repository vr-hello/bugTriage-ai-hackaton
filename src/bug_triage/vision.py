"""Describe screenshots via Claude vision.

Two entry points:
  - describe_image_bytes(...)  — when bytes are already in memory (e.g. Slack)
  - describe_image_file(...)   — when reading from a local file (e.g. CLI)
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Optional

from .llm import LLM
from .prompts import VISION_SYSTEM

SUPPORTED_MEDIA_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def _guess_media_type(path: Path) -> str:
    mt, _ = mimetypes.guess_type(str(path))
    if mt and mt in SUPPORTED_MEDIA_TYPES:
        return mt
    ext = path.suffix.lower()
    mapping = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
    }
    if ext in mapping:
        return mapping[ext]
    raise ValueError(
        f"Unsupported image type for {path}. Supported: png, jpg, jpeg, gif, webp."
    )


def describe_image_bytes(
    image_bytes: bytes,
    media_type: str,
    llm: LLM,
    surrounding_text: Optional[str] = None,
) -> str:
    """Send bytes directly to Claude. Caller validates media_type."""
    if media_type not in SUPPORTED_MEDIA_TYPES:
        raise ValueError(
            f"Unsupported media_type: {media_type}. Expected one of {SUPPORTED_MEDIA_TYPES}."
        )
    user_prompt = "Describe this bug-report screenshot."
    if surrounding_text:
        user_prompt += f"\n\nPosted alongside this text: {surrounding_text}"
    return llm.complete_with_image(
        system=VISION_SYSTEM,
        user=user_prompt,
        image_bytes=image_bytes,
        media_type=media_type,
    )


def describe_image_file(
    path: str | Path, llm: LLM, surrounding_text: Optional[str] = None
) -> str:
    """Read a local image file and describe it."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Image file not found: {p}")
    return describe_image_bytes(
        p.read_bytes(), _guess_media_type(p), llm, surrounding_text
    )
