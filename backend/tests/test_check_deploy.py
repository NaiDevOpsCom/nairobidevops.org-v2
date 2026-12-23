from scripts.check_deploy import EXPECTED, run_deploy_check, unexpected_findings

STAGED = """\
System check identified some issues:

WARNINGS:
?: (security.W005) You have not set the SECURE_HSTS_INCLUDE_SUBDOMAINS setting to True.
?: (security.W008) Your SECURE_SSL_REDIRECT setting is not set to True.
?: (security.W021) You have not set the SECURE_HSTS_PRELOAD setting to True.

System check identified 3 issues (0 silenced).
"""


def test_staged_warnings_are_accepted() -> None:
    assert unexpected_findings(STAGED) == []
    assert unexpected_findings("System check identified no issues (0 silenced).") == []


def test_any_other_finding_is_reported_once_and_sorted() -> None:
    output = (
        STAGED
        + "?: (security.W012) SESSION_COOKIE_SECURE is not set to True.\n"
        + "?: (security.W009) Your SECRET_KEY has less than 50 characters.\n"
        + "?: (security.W012) SESSION_COOKIE_SECURE is not set to True.\n"
        + "catalog.Job: (models.E001) something is broken\n"
    )
    assert unexpected_findings(output) == ["models.E001", "security.W009", "security.W012"]


def test_production_settings_raise_only_the_staged_warnings() -> None:
    status, output = run_deploy_check()
    assert status == 0, output
    assert unexpected_findings(output) == []
    # Fails when a staged warning is fixed but still listed: drop it from EXPECTED.
    assert {check for check in EXPECTED if f"({check})" in output} == set(EXPECTED)
