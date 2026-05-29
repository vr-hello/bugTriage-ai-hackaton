"""Argparse-level smoke tests for the CLI. No external services hit."""

from __future__ import annotations

import pytest

from bug_triage import cli


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as ei:
        cli.main(["--help"])
    assert ei.value.code == 0
    out = capsys.readouterr().out
    assert "bug-triage" in out
    assert "--create" in out
    assert "--link" in out


def test_create_and_link_are_mutually_exclusive(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as ei:
        cli.main(["something", "--create", "--link", "SNP-1"])
    # argparse error => exit code 2
    assert ei.value.code == 2
    err = capsys.readouterr().err
    assert "mutually exclusive" in err


def test_shell_quote() -> None:
    assert cli._shell_quote("simple") == "simple"
    assert cli._shell_quote("with space") == "'with space'"
    assert cli._shell_quote("") == '""'
    # path-like is fine unquoted
    assert cli._shell_quote("path/to.txt") == "path/to.txt"
