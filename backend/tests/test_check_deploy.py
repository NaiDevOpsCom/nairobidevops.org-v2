import subprocess
import sys
from pathlib import Path

from django.core.checks import ERROR, WARNING, CheckMessage

from scripts.check_deploy import unexpected_issues

BACKEND_DIR = Path(__file__).resolve().parent.parent


def message(level: int, issue_id: str) -> CheckMessage:
    return CheckMessage(level, "test issue", id=issue_id)


def test_documented_deploy_warnings_are_allowed() -> None:
    messages = [
        message(WARNING, "security.W005"),
        message(WARNING, "security.W021"),
        message(WARNING, "security.W008"),
    ]
    assert unexpected_issues(messages, placeholder_key=False) == []


def test_placeholder_secret_key_allows_w009_only_when_used() -> None:
    w009 = [message(WARNING, "security.W009")]
    assert unexpected_issues(w009, placeholder_key=True) == []
    assert unexpected_issues(w009, placeholder_key=False) == w009


def test_unknown_or_error_messages_fail_the_gate() -> None:
    unknown = message(WARNING, "security.W020")
    error = message(ERROR, "security.W005")
    assert unexpected_issues([unknown, error], placeholder_key=True) == [unknown, error]


def test_check_deploy_script_passes_with_production_settings() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/check_deploy.py"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "deploy check: only documented deliberate warnings" in result.stdout
