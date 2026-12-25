import csv
import io
from pathlib import Path

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.catalog.management.commands.export_classification_sample import (
    FIELDNAMES,
    reviewed_titles_from_csv,
    rows_to_csv,
    sample_rows,
)
from apps.catalog.models import Company, Job, Posting, Source


def _job(job_id: int, title: str, role_type: str = "Uncategorised") -> Job:
    return Job(
        id=job_id,
        title=title,
        company_name="Example Ltd",
        role_type=role_type,
        track="core",
    )


def test_sample_rows_keeps_unique_normalized_titles() -> None:
    jobs = [
        (_job(1, "DevOps Engineer"), ["remotive"]),
        (_job(2, "devops engineer"), ["weworkremotely"]),
        (_job(3, "Civil Engineer"), ["remotive"]),
    ]
    rows = sample_rows(jobs, 100)
    assert len(rows) == 2
    assert rows[0]["title"] == "DevOps Engineer"
    assert rows[1]["title"] == "Civil Engineer"


def test_sample_rows_stops_at_the_limit() -> None:
    jobs = [(_job(i, f"DevOps Engineer {i}"), ["remotive"]) for i in range(5)]
    rows = sample_rows(jobs, 3)
    assert len(rows) == 3
    assert rows[-1]["title"] == "DevOps Engineer 2"


def test_sample_rows_records_stored_and_current_classification() -> None:
    rows = sample_rows([(_job(7, "Senior SRE", role_type="Uncategorised"), ["remotive"])], 100)
    row = rows[0]
    assert row["job_id"] == "7"
    assert row["stored_role_type"] == "Uncategorised"
    assert row["classifier_role_type"] == "SRE"
    assert row["classifier_track"] == "core"
    assert row["classifier_rule"] == "role:sre"
    assert row["reviewed_role"] == ""


def test_rows_to_csv_writes_header_and_lf_rows() -> None:
    rows = sample_rows([(_job(1, "Platform Engineer"), ["remotive"])], 100)
    text = rows_to_csv(rows)
    assert text.startswith(",".join(FIELDNAMES))
    assert "\r\n" not in text
    parsed = list(csv.DictReader(io.StringIO(text)))
    assert len(parsed) == 1
    assert parsed[0]["classifier_role_type"] == "Platform Engineering"


def test_reviewed_titles_from_csv_extracts_labeled_rows_and_rejects_bad_labels() -> None:
    rows = sample_rows(
        [
            (_job(1, "DevOps Engineer"), ["remotive"]),
            (_job(2, "Civil Engineer"), ["remotive"]),
        ],
        100,
    )
    csv_text = rows_to_csv(rows)
    assert reviewed_titles_from_csv(csv_text) == []

    # Simulate a completed review by filling the last two columns.
    parsed = list(csv.DictReader(io.StringIO(csv_text)))
    parsed[0]["reviewed_role"] = "DevOps Engineer"
    parsed[0]["notes"] = "looks right"
    parsed[1]["reviewed_role"] = "Uncategorised"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    writer.writerows(parsed)
    assert reviewed_titles_from_csv(buffer.getvalue()) == [
        ("DevOps Engineer", "DevOps Engineer"),
        ("Civil Engineer", "Uncategorised"),
    ]

    parsed[0]["reviewed_role"] = "DevOps Developer"
    bad = io.StringIO()
    bad_writer = csv.DictWriter(bad, fieldnames=FIELDNAMES, lineterminator="\n")
    bad_writer.writeheader()
    bad_writer.writerows(parsed)
    with pytest.raises(ValueError, match="unknown reviewed role"):
        reviewed_titles_from_csv(bad.getvalue())


def test_sample_rows_returns_empty_for_non_positive_limit() -> None:
    jobs = [(_job(1, "DevOps Engineer"), ["remotive"])]
    assert sample_rows(jobs, 0) == []
    assert sample_rows(jobs, -1) == []


def test_rows_to_csv_neutralizes_formula_injection() -> None:
    rows = sample_rows([(_job(1, '=HYPERLINK("http://evil.example")'), ["remotive"])], 100)
    text = rows_to_csv(rows)
    parsed = list(csv.DictReader(io.StringIO(text)))
    # Dangerous values are written with a tab prefix so spreadsheets treat them
    # as text instead of executing them as formulas.
    assert parsed[0]["title"] == '\t=HYPERLINK("http://evil.example")'


def test_reviewed_titles_from_csv_strips_utf8_bom() -> None:
    rows = sample_rows([(_job(1, "DevOps Engineer"), ["remotive"])], 100)
    parsed = list(csv.DictReader(io.StringIO(rows_to_csv(rows))))
    parsed[0]["reviewed_role"] = "DevOps Engineer"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    writer.writerows(parsed)
    assert reviewed_titles_from_csv("\ufeff" + buffer.getvalue()) == [
        ("DevOps Engineer", "DevOps Engineer"),
    ]


def test_reviewed_titles_from_csv_strips_formula_tab() -> None:
    rows = sample_rows([(_job(1, '=HYPERLINK("http://evil")'), ["remotive"])], 100)
    parsed = list(csv.DictReader(io.StringIO(rows_to_csv(rows))))
    parsed[0]["reviewed_role"] = "Uncategorised"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    writer.writerows(parsed)
    assert reviewed_titles_from_csv(buffer.getvalue()) == [
        ('=HYPERLINK("http://evil")', "Uncategorised"),
    ]


@pytest.mark.django_db
def test_command_exports_first_unique_titles_from_live_sources(tmp_path: Path) -> None:
    remotive = Source.objects.create(slug="remotive", name="Remotive", kind=Source.Kind.API_JSON)
    wwr = Source.objects.create(
        slug="weworkremotely", name="We Work Remotely", kind=Source.Kind.RSS
    )
    other = Source.objects.create(slug="other", name="Other", kind=Source.Kind.API_JSON)
    company = Company.objects.create(name="Example Ltd", normalized_name="example ltd")

    t1 = timezone.now()
    first = Job.objects.create(
        slug="job-devops-engineer",
        company=company,
        company_name=company.name,
        title="DevOps Engineer",
        role_type="Uncategorised",
        posted_at=t1,
    )
    Posting.objects.create(
        job=first,
        source=remotive,
        external_id="r1",
        apply_url="https://example.test/1",
        first_seen_at=t1,
    )
    second = Job.objects.create(
        slug="job-site-reliability-engineer",
        company=company,
        company_name=company.name,
        title="Site Reliability Engineer",
        role_type="SRE",
        posted_at=t1,
    )
    Posting.objects.create(
        job=second,
        source=wwr,
        external_id="w1",
        apply_url="https://example.test/2",
        first_seen_at=t1,
    )
    third = Job.objects.create(
        slug="job-other-source-role",
        company=company,
        company_name=company.name,
        title="Other Source Role",
        posted_at=t1,
    )
    Posting.objects.create(
        job=third,
        source=other,
        external_id="o1",
        apply_url="https://example.test/3",
        first_seen_at=t1,
    )

    output = tmp_path / "review.csv"
    call_command("export_classification_sample", "--output", str(output), verbosity=0)

    parsed = list(csv.DictReader(output.read_text(encoding="utf-8").splitlines()))
    assert len(parsed) == 2
    assert parsed[0]["title"] == "DevOps Engineer"
    assert parsed[0]["sources"] == "remotive"
    assert parsed[0]["classifier_rule"] == "role:devops"
    assert parsed[1]["title"] == "Site Reliability Engineer"
