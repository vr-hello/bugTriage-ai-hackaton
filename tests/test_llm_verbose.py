"""Tests for VerboseLLM wrapper and adapter init."""

from __future__ import annotations

import io
import sys
from unittest.mock import MagicMock

from bug_triage.llm import ClaudeLLM, VerboseLLM


def test_verbose_llm_logs_to_stderr_and_returns_inner_result(capsys) -> None:
    inner = MagicMock(spec=ClaudeLLM)
    inner.complete.return_value = '{"ok": true}'

    v = VerboseLLM(inner)
    out = v.complete("you are a bot", "hello")

    assert out == '{"ok": true}'
    inner.complete.assert_called_once_with("you are a bot", "hello")

    err = capsys.readouterr().err
    # Each call has a header and three labeled blocks
    assert "LLM CALL #1" in err
    assert "SYSTEM" in err
    assert "USER" in err
    assert "RESPONSE" in err
    assert "you are a bot" in err
    assert '{"ok": true}' in err


def test_verbose_llm_truncates_long_text(capsys) -> None:
    inner = MagicMock(spec=ClaudeLLM)
    inner.complete.return_value = "short"

    v = VerboseLLM(inner)
    long_user = "x" * 5000
    v.complete("system", long_user)

    err = capsys.readouterr().err
    # The user prompt should be truncated with a marker
    assert "truncated" in err
    # Full long string should NOT appear verbatim
    assert long_user not in err


def test_verbose_llm_increments_call_counter(capsys) -> None:
    inner = MagicMock(spec=ClaudeLLM)
    inner.complete.return_value = "ok"

    v = VerboseLLM(inner)
    v.complete("s", "u1")
    v.complete("s", "u2")

    err = capsys.readouterr().err
    assert "LLM CALL #1" in err
    assert "LLM CALL #2" in err
