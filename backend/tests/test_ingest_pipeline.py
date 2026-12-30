"""Tests for the L08A pipeline stage: validate → normalize → classify → eligibility.

Pure tests: no database, no network. The pipeline stage is intentionally
free of Django so it can run offline and fast.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.ingest.pipeline import (
    ProcessedJob,
    country_or_remote,
    normalize_dedup_component,
    process,
)
from apps.ingest.validate import Rejection, validate_job
from apps.sources.models import NormalizedJob

POSTED_AT = datetime(2026, 12, 17, 8, 53, 56, tzinfo=UTC)


def _job(**overrides: object) -> NormalizedJob:
    data = {
        "external_id": "1",
        "title": "Senior DevOps Engineer",
        "company_name": "Safaricom",
        "location": "Nairobi, Kenya",
        "url": "https://example.com/apply/1",
        "description": "Join our platform team.",
        "posted_at": POSTED_AT,
        "is_remote": True,
        "source_slug": "remotive",
        "tags": ["kubernetes", "terraform"],
        "salary_raw": "$75k - $95k monthly",
    }
    data.update(overrides)
    return NormalizedJob.model_validate(data)


def _raw_job(**overrides: object) -> NormalizedJob:
    """Build a NormalizedJob without Pydantic validation, to exercise
    validate_job's defensive required-field checks."""
    data = {
        "external_id": "1",
        "title": "Senior DevOps Engineer",
        "company_name": "Safaricom",
        "location": "Nairobi, Kenya",
        "url": "https://example.com/apply/1",
        "description": "Join our platform team.",
        "posted_at": POSTED_AT,
        "is_remote": True,
        "source_slug": "remotive",
    }
    data.update(overrides)
    return NormalizedJob.model_construct(**data)  # type: ignore[arg-type]


# ── validation ──────────────────────────────────────────────────────────────


def test_validate_job_passes_valid_record() -> None:
    job = _job()
    assert validate_job(job, "remotive") is job


def test_validate_job_rejects_missing_title() -> None:
    job = _raw_job(title="")
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.source == "remotive"
    assert result.external_id == "1"
    assert result.reason == "missing title"


def test_validate_job_rejects_missing_company() -> None:
    job = _raw_job(company_name="")
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.reason == "missing company_name"


def test_validate_job_rejects_missing_external_id() -> None:
    job = _raw_job(external_id="")
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.reason == "missing external_id"


def test_validate_job_rejects_missing_url() -> None:
    job = _raw_job(url="")
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.reason == "missing url"


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,<script>",
        "ftp://files.example.com/job",
        "mailto:hr@example.com",
        "tel:+1234567890",
    ],
)
def test_validate_job_rejects_non_http_url(url: str) -> None:
    job = _job(url=url)
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert "unsupported URL scheme" in result.reason


def test_validate_job_rejects_malformed_url() -> None:
    job = _job(url="://no-host")
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)


def test_validate_job_rejects_overlong_url() -> None:
    job = _job(url="https://example.com/" + "a" * 3000)
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.reason == "url too long"


def test_validate_job_rejects_non_string_external_id_without_raising() -> None:
    # Bypassed Pydantic: external_id omitted/None must not raise on .strip().
    job = _raw_job(external_id=None)
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.reason == "missing external_id"


def test_validate_job_rejection_reason_excludes_hostile_url() -> None:
    # A hostile/oversized URL must not be interpolated into the rejection reason
    # (and thereby flood logs).
    job = _raw_job(url="javascript:" + "x" * 5000)
    result = validate_job(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.reason == "unsupported URL scheme"
    assert "javascript" not in result.reason


# ── normalization ───────────────────────────────────────────────────────────


def test_normalize_job_strips_html_from_description() -> None:
    from apps.ingest.normalize import normalize_job

    job = _job(description="<p>About <b>us</b></p> <script>alert(1)</script>")
    cleaned = normalize_job(job)
    assert "<" not in cleaned.description
    assert "script" not in cleaned.description
    assert "About us" in cleaned.description


def test_strip_html_helper() -> None:
    from apps.ingest.normalize import strip_html

    # Block boundaries survive as paragraph breaks (FR-J1).
    assert strip_html("<div>About Us</div><p>Hello</p>") == "About Us\nHello"
    assert strip_html("<br>") == ""
    assert strip_html("plain text") == "plain text"
    assert strip_html("") == ""
    assert strip_html("<b>bold</b> and <i>italic</i>") == "bold and italic"


def test_normalize_job_trims_fields() -> None:
    from apps.ingest.normalize import normalize_job

    job = _job(title="  Senior DevOps  ", company_name="  Safaricom  ", location="  Nairobi  ")
    cleaned = normalize_job(job)
    assert cleaned.title == "Senior DevOps"
    assert cleaned.company_name == "Safaricom"
    assert cleaned.location == "Nairobi"


# ── pipeline happy path ─────────────────────────────────────────────────────


def test_process_happy_path_returns_processed_job() -> None:
    result = process(_job(), "remotive")

    assert isinstance(result, ProcessedJob)
    assert result.external_id == "1"
    assert result.title == "Senior DevOps Engineer"
    assert result.company_name == "Safaricom"
    assert result.location == "Nairobi, Kenya"
    assert result.url == "https://example.com/apply/1"
    assert result.description == "Join our platform team."
    assert result.source_slug == "remotive"
    assert result.tags == ["kubernetes", "terraform"]
    assert result.is_remote is True
    assert result.posted_at == POSTED_AT
    # Salary canonicalization: "$75k - $95k" -> 75000/95000 USD monthly
    assert result.salary_min == 75000
    assert result.salary_max == 95000
    assert result.salary_currency == "USD"
    assert result.salary_period == "monthly"


def test_process_happy_path_kenya_is_africa_remote() -> None:
    result = process(_job(location="Nairobi, Kenya", is_remote=True), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.location_type == "africa_remote"


def test_process_location_type_derivation() -> None:
    cases = [
        # (location, is_remote, expected eligibility, expected location_type)
        ("Nairobi, Kenya", True, "open_worldwide", "africa_remote"),
        ("Nairobi, Kenya", False, "africa_based", "africa_onsite"),
        ("Lagos, Nigeria", True, "open_worldwide", "africa_remote"),
        ("Kampala, Uganda", True, "open_worldwide", "africa_remote"),
        ("Cape Town", False, "africa_based", "africa_onsite"),
        ("Worldwide", True, "open_worldwide", "international_remote"),
        ("Remote, anywhere", True, "open_worldwide", "international_remote"),
        ("Berlin, Germany", True, "restricted", "international_remote"),
        ("US residents only", True, "restricted", "international_remote"),
        ("US residents only", False, "restricted", ""),
        ("Remote", True, "unclear", "international_remote"),
        ("", False, "unclear", ""),
    ]
    for location, is_remote, expected_eligibility, expected_location_type in cases:
        result = process(_job(location=location, is_remote=is_remote), "remotive")
        assert isinstance(result, ProcessedJob)
        assert result.eligibility == expected_eligibility, (
            f"location={location!r} is_remote={is_remote}: expected eligibility "
            f"{expected_eligibility!r}, got {result.eligibility!r}"
        )
        assert result.location_type == expected_location_type, (
            f"location={location!r} is_remote={is_remote} "
            f"eligibility={expected_eligibility!r}: expected location_type "
            f"{expected_location_type!r}, got {result.location_type!r}"
        )


def test_process_dedup_key_city_and_country_collide_intentionally() -> None:
    # Nairobi and Kenya must hash the same for the same role/company.
    r_city = process(_job(location="Nairobi, Kenya"), "remotive")
    r_country = process(_job(location="Kenya"), "remotive")
    assert isinstance(r_city, ProcessedJob)
    assert isinstance(r_country, ProcessedJob)
    assert r_city.dedup_key == r_country.dedup_key

    # Distinct non-African countries must not collide.
    r_kenya = process(_job(location="Nairobi, Kenya"), "remotive")
    r_germany = process(_job(location="Berlin, Germany"), "remotive")
    assert isinstance(r_kenya, ProcessedJob)
    assert isinstance(r_germany, ProcessedJob)
    assert r_kenya.dedup_key != r_germany.dedup_key


def test_process_classification_wired() -> None:
    result = process(_job(title="Senior DevOps Engineer"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.role_type == "DevOps Engineer"
    assert result.track == "core"
    assert result.classification_rule.startswith("role:")
    assert result.experience_level == "senior"
    assert result.is_public is True


def test_process_uncategorised_is_not_public() -> None:
    result = process(_job(title="Underwater Basket Weaver"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.role_type == "Uncategorised"
    assert result.track is None
    assert result.is_public is False
    assert result.classification_rule == "default"


def test_process_eligibility_wired() -> None:
    # Kenya + remote -> open worldwide (evidence phrase is lowercased)
    result = process(_job(location="Kenya", is_remote=True), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.eligibility == "open_worldwide"
    assert result.eligibility_evidence == '"kenya" in location'

    # US-only -> restricted (matched phrase is "us")
    result = process(_job(location="US residents only", is_remote=True), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.eligibility == "restricted"
    assert "us" in result.eligibility_evidence
    assert "location" in result.eligibility_evidence


def test_process_experience_levels() -> None:
    junior = process(_job(title="Junior DevOps Engineer"), "remotive")
    senior = process(_job(title="Senior SRE"), "remotive")
    lead = process(_job(title="Tech Lead Platform Engineer"), "remotive")
    unspecified = process(_job(title="Platform Engineer"), "remotive")
    assert isinstance(junior, ProcessedJob)
    assert isinstance(senior, ProcessedJob)
    assert isinstance(lead, ProcessedJob)
    assert isinstance(unspecified, ProcessedJob)
    assert junior.experience_level == "junior"
    assert senior.experience_level == "senior"
    assert lead.experience_level == "lead"
    assert unspecified.experience_level == "unspecified"


def test_process_dedup_key_is_deterministic_and_64_chars() -> None:
    job = _job()
    r1 = process(job, "remotive")
    r2 = process(job, "remotive")
    assert isinstance(r1, ProcessedJob)
    assert isinstance(r2, ProcessedJob)
    assert r1.dedup_key == r2.dedup_key
    assert len(r1.dedup_key) == 64
    assert all(c in "0123456789abcdef" for c in r1.dedup_key)


def test_process_dedup_key_changes_with_company() -> None:
    r1 = process(_job(company_name="Safaricom"), "remotive")
    r2 = process(_job(company_name="OtherCo"), "remotive")
    assert isinstance(r1, ProcessedJob)
    assert isinstance(r2, ProcessedJob)
    assert r1.dedup_key != r2.dedup_key


def test_dedup_component_normalization_is_shared_and_stable() -> None:
    assert normalize_dedup_component("  Senior   DevOps\tEngineer ") == "senior devops engineer"
    assert normalize_dedup_component("Acme  Ltd") == "acme ltd"
    assert normalize_dedup_component("") == ""
    assert country_or_remote("Nairobi, Kenya", True) == "kenya"
    assert country_or_remote("Berlin, Germany", True) == "germany"
    assert country_or_remote("", True) == "remote"
    assert country_or_remote("", False) == "unknown"


# ── salary canonicalization ─────────────────────────────────────────────────


def test_process_salary_single_value() -> None:
    result = process(_job(salary_raw="$1,200,000"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_min == 1_200_000
    assert result.salary_max == 1_200_000
    assert result.salary_currency == "USD"


def test_process_salary_unsupported_period_has_none_period() -> None:
    # Hourly/daily are recognised but unsupported by Job.salary_period.
    result = process(_job(salary_raw="$50 per hour"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_period is None

    result = process(_job(salary_raw="$200 daily"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_period is None


def test_process_salary_annual_period_aliases() -> None:
    # "annually" and "/year" must be recognised as annual (supported period).
    result = process(_job(salary_raw="$75k - $95k annually"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_period == "annual"
    assert result.salary_min == 75000
    assert result.salary_max == 95000

    result = process(_job(salary_raw="$75k /year"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_period == "annual"
    assert result.salary_min == 75000
    assert result.salary_max == 75000


def test_process_salary_case_insensitive_currency() -> None:
    result = process(_job(salary_raw="KSh 75,000 - 95,000"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_currency == "KES"
    assert result.salary_min == 75000
    assert result.salary_max == 95000


def test_process_salary_overflow_never_raises() -> None:
    # Absurd/huge input must not overflow out of process().
    result = process(_job(salary_raw="9" * 400), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_min is None
    assert result.salary_max is None


def test_process_salary_bonus_percentage_does_not_corrupt_bounds() -> None:
    result = process(_job(salary_raw="$75k - $95k + 10% bonus"), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.salary_min == 75000
    assert result.salary_max == 95000


# ── pipeline never raises / hostile input ───────────────────────────────────


def test_process_rejects_hostile_url_never_raises() -> None:
    job = _job(url="javascript:alert(1)")
    result = process(job, "remotive")
    assert isinstance(result, Rejection)
    assert result.source == "remotive"


def test_process_stores_no_html_even_with_script_tags() -> None:
    job = _job(description="<script>alert('xss')</script>Apply here")
    result = process(job, "remotive")
    assert isinstance(result, ProcessedJob)
    assert "<" not in result.description
    assert "script" not in result.description
    assert "Apply here" in result.description


def test_process_rejects_missing_required_fields_never_raises() -> None:
    for field, value in (
        ("title", ""),
        ("company_name", ""),
        ("external_id", ""),
        ("url", ""),
    ):
        result = process(_raw_job(**{field: value}), "remotive")
        assert isinstance(result, Rejection), f"{field!r} should be rejected"


def test_process_eligibility_evidence_is_present() -> None:
    result = process(_job(location="Kenya", is_remote=True), "remotive")
    assert isinstance(result, ProcessedJob)
    assert result.eligibility_evidence
