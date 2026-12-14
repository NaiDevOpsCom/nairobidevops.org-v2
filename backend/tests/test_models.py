"""Schema tests. These need a real MySQL 8 (FULLTEXT, upserts, strict mode)."""

import threading
from datetime import timedelta
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DataError, IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone

from apps.catalog.models import Company, Job, Posting, Source, SyncRun
from apps.catalog.slugs import make_slug
from apps.common.models import RateLimitHit
from apps.common.upsert import increment
from apps.notify.models import EmailOutbox, Notification
from apps.stats.models import DailyStat

pytestmark = pytest.mark.django_db


def make_job(title: str = "Senior SRE", company: Company | None = None, **extra: Any) -> Job:
    company = company or Company.objects.get_or_create(name="Acme", normalized_name="acme")[0]
    return Job.objects.create(
        company=company,
        company_name=company.name,
        title=title,
        dedup_key="k" * 64,
        posted_at=timezone.now(),
        **extra,
    )


def make_source(slug: str = "remotive") -> Source:
    return Source.objects.create(slug=slug, name=slug.title(), kind=Source.Kind.API_JSON)


def test_no_model_changes_are_missing_a_migration() -> None:
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)  # exits non-zero if not


def test_strict_mode_rejects_oversized_values() -> None:
    with pytest.raises(DataError), transaction.atomic():
        make_job(title="x" * 400)  # varchar(300): silently truncated without strict mode


def test_slug_is_generated_once_and_stays_stable() -> None:
    job = make_job("Senior SRE (Remote)")
    original = job.slug
    assert original.startswith("senior-sre-remote-") and len(original.rsplit("-", 1)[1]) == 8
    job.title = "Renamed"
    job.save()
    job.refresh_from_db()
    assert job.slug == original


def test_slug_can_never_be_a_reserved_route_word() -> None:
    for word in ("api", "out", "health", "static", "sitemap.xml"):
        assert make_slug(word) != word
    assert make_slug("!!!").startswith("job-")


def test_defaults_are_the_safe_ones() -> None:
    job = make_job()
    assert job.status == Job.Status.PENDING_REVIEW
    assert job.eligibility == Job.Eligibility.UNCLEAR
    assert job.role_type == "Uncategorised" and job.verified is False


def test_posting_is_unique_per_source_and_external_id() -> None:
    job, source = make_job(), make_source()
    Posting.objects.create(
        job=job, source=source, external_id="42", apply_url="https://e.example/1"
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Posting.objects.create(
            job=job, source=source, external_id="42", apply_url="https://e.example/2"
        )
    other = make_source("weworkremotely")  # same external id on another source is fine
    Posting.objects.create(job=job, source=other, external_id="42", apply_url="https://e.example/3")


def test_sync_run_defaults_to_failed_and_has_a_run_id() -> None:
    run = SyncRun.objects.create(source=make_source())
    assert run.status == SyncRun.Status.FAILED and run.complete is False
    assert len(run.run_id) == 32 and run.anomaly == ""


def test_unique_keys_for_idempotency() -> None:
    Notification.objects.create(kind="digest", period_key="2026-11-22")
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.create(kind="digest", period_key="2026-11-22")
    Notification.objects.create(kind="weekly", period_key="2026-11-22")

    kwargs: dict[str, Any] = {"kind": "submission_confirm", "subject": "s", "body_text": "b"}
    EmailOutbox.objects.create(idempotency_key="submission_confirm:1", **kwargs)
    with pytest.raises(IntegrityError), transaction.atomic():
        EmailOutbox.objects.create(idempotency_key="submission_confirm:1", **kwargs)

    now = timezone.now()
    RateLimitHit.objects.create(scope="submit", key_hash="a" * 64, window_start=now)
    with pytest.raises(IntegrityError), transaction.atomic():
        RateLimitHit.objects.create(scope="submit", key_hash="a" * 64, window_start=now)


def test_listing_indexes_exist_with_the_right_columns() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index), MAX(index_type) "
            "FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() AND table_name = 'catalog_job' GROUP BY index_name"
        )
        indexes = {name: (cols, kind) for name, cols, kind in cursor.fetchall()}
    assert indexes["job_status_posted_idx"][0] == "status,posted_at"
    assert indexes["job_status_track_idx"][0] == "status,track,posted_at"
    assert indexes["job_status_role_idx"][0] == "status,role_type,posted_at"
    assert indexes["job_dedup_key_idx"][0] == "dedup_key"
    assert indexes["job_search_ft"] == ("title,company_name,description", "FULLTEXT")


@pytest.mark.django_db(transaction=True)  # InnoDB FULLTEXT only sees committed rows
def test_fulltext_search_finds_title_company_and_description() -> None:
    make_job("Kubernetes Platform Engineer", description="We run Terraform on AWS.")
    make_job("Account Executive", description="Sell things.")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT title FROM catalog_job "
            "WHERE MATCH(title, company_name, description) AGAINST (%s IN BOOLEAN MODE)",
            ["+terraform"],
        )
        assert [row[0] for row in cursor.fetchall()] == ["Kubernetes Platform Engineer"]
        cursor.execute(
            "SELECT COUNT(*) FROM catalog_job "
            "WHERE MATCH(title, company_name, description) AGAINST (%s IN BOOLEAN MODE)",
            ["+acme"],  # matches the denormalised company_name on both rows
        )
        assert cursor.fetchone() == (2,)


@pytest.mark.django_db(transaction=True)
def test_increment_creates_then_adds() -> None:
    job = make_job()
    today = timezone.localdate()
    increment(DailyStat, {"job_id": job.id, "date": today}, "views")
    increment(DailyStat, {"job_id": job.id, "date": today}, "views", by=4)
    increment(DailyStat, {"job_id": job.id, "date": today}, "apply_clicks")
    stat = DailyStat.objects.get(job=job, date=today)
    assert (stat.views, stat.apply_clicks) == (5, 1)
    increment(DailyStat, {"job_id": job.id, "date": today - timedelta(days=1)}, "views")
    assert DailyStat.objects.filter(job=job).count() == 2


@pytest.mark.django_db(transaction=True)
def test_increment_loses_no_updates_under_concurrency() -> None:
    job = make_job()
    today = timezone.localdate()
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            for _ in range(25):
                increment(DailyStat, {"job_id": job.id, "date": today}, "views")
        except BaseException as exc:
            errors.append(exc)
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert DailyStat.objects.get(job=job, date=today).views == 8 * 25
