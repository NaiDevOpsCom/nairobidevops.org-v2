import os
import secrets
import subprocess
import sys
from pathlib import Path

from django.core.checks import ERROR, WARNING, CheckMessage

from scripts.check_deploy import unexpected_issues

BACKEND_DIR = Path(__file__).resolve().parent.parent


def message(level: int, issue_id: str) -> CheckMessage:
    return CheckMessage(level, "test issue", id=issue_id)


def controlled_env(tmp_path: Path) -> dict[str, str]:
    """Return a predictable environment isolated from the developer's env files."""
    env = os.environ.copy()
    for name in (
        "DJANGO_ENV",
        "DJANGO_SECRET_KEY",
        "DJANGO_SETTINGS_MODULE",
        "ALLOWED_HOSTS",
        "FORCE_SCRIPT_NAME",
        "RATELIMIT_MASTER_SECRET",
    ):
        env.pop(name, None)
    env["ENV_FILE"] = str(tmp_path / "missing.env")
    return env


def run_check_deploy(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/check_deploy.py"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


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


def test_check_deploy_script_passes_with_production_settings(tmp_path: Path) -> None:
    result = run_check_deploy(controlled_env(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "deploy check: only documented deliberate warnings" in result.stdout


def test_check_deploy_uses_secret_key_from_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / "deploy.env"
    env_file.write_text(f"DJANGO_SECRET_KEY={secrets.token_urlsafe(48)}\n", encoding="utf-8")
    env = controlled_env(tmp_path)
    env["ENV_FILE"] = str(env_file)
    result = run_check_deploy(env)
    assert result.returncode == 0, result.stdout + result.stderr


def test_check_deploy_rejects_weak_secret_key_from_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / "deploy.env"
    env_file.write_text("DJANGO_SECRET_KEY=short-weak-key\n", encoding="utf-8")
    env = controlled_env(tmp_path)
    env["ENV_FILE"] = str(env_file)
    result = run_check_deploy(env)
    assert result.returncode != 0, result.stdout
    assert "security.W009" in result.stderr


def test_check_deploy_runs_without_a_rate_limit_secret(tmp_path: Path) -> None:
    # CI has no secrets. Production settings raise without this one, which used to
    # crash the script before it could report anything.
    env = controlled_env(tmp_path)
    assert "RATELIMIT_MASTER_SECRET" not in env
    result = run_check_deploy(env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RuntimeError" not in result.stderr


def test_check_deploy_keeps_a_configured_rate_limit_secret(tmp_path: Path) -> None:
    env_file = tmp_path / "deploy.env"
    env_file.write_text(
        f"DJANGO_SECRET_KEY={secrets.token_urlsafe(48)}\n"
        f"RATELIMIT_MASTER_SECRET={secrets.token_urlsafe(48)}\n",
        encoding="utf-8",
    )
    env = controlled_env(tmp_path)
    env["ENV_FILE"] = str(env_file)
    result = run_check_deploy(env)
    assert result.returncode == 0, result.stdout + result.stderr
