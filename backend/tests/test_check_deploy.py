from scripts.check_deploy import EXPECTED, run_deploy_check, unexpected_findings

W005 = "?: (security.W005) You have not set the SECURE_HSTS_INCLUDE_SUBDOMAINS setting to True."
W008 = "?: (security.W008) Your SECURE_SSL_REDIRECT setting is not set to True."
W021 = "?: (security.W021) You have not set the SECURE_HSTS_PRELOAD setting to True."
CLEAN = "System check identified no issues (0 silenced).\n"


def report(*findings: str, total: int | None = None) -> str:
    """Build output shaped like ``manage.py check`` for the given finding lines."""
    count = len(findings) if total is None else total
    plural = "issue" if count == 1 else "issues"
    body = "\n".join(findings)
    return (
        "System check identified some issues:\n\nWARNINGS:\n"
        f"{body}\n\nSystem check identified {count} {plural} (0 silenced).\n"
    )


def test_staged_warnings_and_a_clean_run_are_accepted() -> None:
    assert unexpected_findings(report(W005, W008, W021)) == []
    assert unexpected_findings(report(W008)) == []
    assert unexpected_findings(CLEAN) == []


def test_hint_lines_are_not_findings() -> None:
    with_hint = W005 + "\n\tHINT: Only set this if every subdomain is served over SSL."
    assert unexpected_findings(report(with_hint, W008)) == []


def test_any_other_finding_is_reported() -> None:
    w012 = "?: (security.W012) SESSION_COOKIE_SECURE is not set to True."
    w009 = "?: (security.W009) Your SECRET_KEY has less than 50 characters."
    e001 = "catalog.Job: (models.E001) something is broken"
    assert unexpected_findings(report(W005, w012, w009, e001)) == [w012, w009, e001]


def test_findings_with_unusual_or_missing_ids_are_reported() -> None:
    digits_in_label = "?: (oauth2_provider.W001) An app label with digits in it."
    numeric_only = "?: (4242) A check whose id is only a number."
    no_id = "?: A check that was registered without an id."
    assert unexpected_findings(report(W005, digits_in_label)) == [digits_in_label]
    assert unexpected_findings(report(W005, numeric_only)) == [numeric_only]
    assert unexpected_findings(report(W005, no_id)) == [no_id]


def test_an_expected_id_inside_another_message_does_not_excuse_it() -> None:
    sneaky = "?: (security.W012) Unlike (security.W005) this one matters."
    assert unexpected_findings(report(sneaky)) == [sneaky]


def test_fails_closed_when_the_output_cannot_be_accounted_for() -> None:
    assert unexpected_findings("") != []  # no summary at all
    assert unexpected_findings("Traceback (most recent call last):\n  boom\n") != []
    # Django says 4 issues but only 3 recognisable lines were printed.
    assert unexpected_findings(report(W005, W008, W021, total=4)) != []


def test_production_settings_raise_only_the_staged_warnings() -> None:
    status, output = run_deploy_check()
    assert status == 0, output
    assert unexpected_findings(output) == []
    # Fails when a staged warning is fixed but still listed: drop it from EXPECTED.
    assert {check for check in EXPECTED if f"({check})" in output} == set(EXPECTED)
