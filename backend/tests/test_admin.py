"""The Django admin: registration, the two queues, badges, and what must stay read-only."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import get_script_prefix, reverse
from django.utils import timezone

from apps.catalog import moderation
from apps.catalog.admin import PROMOTE_REMINDER
from apps.catalog.models import (
    Company,
    Job,
    PendingJob,
    Posting,
    Source,
    SyncRun,
    UncategorisedJob,
)
from apps.catalog.moderation import ModerationError
from apps.ingest.classify import ROLE_RULES, UNCATEGORISED, classify_role
from apps.notify.models import EmailOutbox, Notification
from apps.submissions.models import Submission

pytestmark = pytest.mark.django_db

SCRIPT = "<script>alert('feed')</script>"
ESCAPED = "&lt;script&gt;alert(&#x27;feed&#x27;)&lt;/script&gt;"


@pytest.fixture
def owner(client: Client) -> User:
    user = User.objects.create_superuser("owner", password=None)
    client.force_login(user)
    return user


def url(name: str, *args: Any) -> str:
    # reverse() includes the /job mount prefix locally; the test client wants the path
    # Django itself sees, which has none.
    path = reverse(f"admin:{name}", args=args)
    prefix = get_script_prefix().rstrip("/")
    return path[len(prefix) :] if prefix and path.startswith(prefix) else path


def make_job(title: str = "Site Reliability Engineer", **extra: Any) -> Job:
    company, _ = Company.objects.get_or_create(name="Acme", normalized_name="acme")
    values: dict[str, Any] = {
        "company": company,
        "company_name": "Acme",
        "title": title,
        "role_type": "SRE",
        "track": Job.Track.CORE,
        "dedup_key": "k" * 64,
        "posted_at": timezone.now() - timedelta(days=1),
        "eligibility": Job.Eligibility.OPEN_WORLDWIDE,
        "eligibility_evidence": "worldwide (location)",
    }
    values.update(extra)
    return Job.objects.create(**values)


def make_source() -> Source:
    return Source.objects.create(slug="remotive", name="Remotive", kind=Source.Kind.API_JSON)


def messages_of(response: Any) -> list[str]:
    return [str(message) for message in get_messages(response.wsgi_request)]


# --- registration and access ------------------------------------------------------------


def test_every_model_the_issue_names_is_registered() -> None:
    for model in (Source, Company, Job, Posting, SyncRun, Submission, Notification, EmailOutbox):
        assert admin.site.is_registered(model), model.__name__
    assert admin.site.is_registered(PendingJob)
    assert admin.site.is_registered(UncategorisedJob)


def test_every_list_and_detail_page_renders(client: Client, owner: User) -> None:
    source = make_source()
    job = make_job()
    posting = Posting.objects.create(
        job=job, source=source, external_id="r-1", apply_url="https://example.org/apply"
    )
    run = SyncRun.objects.create(source=source, error="boom")
    notification = Notification.objects.create(kind="digest", period_key="2026-12-23")
    email = EmailOutbox.objects.create(
        idempotency_key="submission_confirm:1",
        kind=EmailOutbox.Kind.SUBMISSION_CONFIRM,
        to_email="employer@example.com",
        subject="Received",
        body_text="Thanks",
    )
    submission = Submission.objects.create(
        company_name="Acme",
        contact_name="Priya",
        title="SRE",
        description="text",
        apply_url="https://example.org/apply",
    )
    pages = {
        "catalog_source": source,
        "catalog_company": job.company,
        "catalog_job": job,
        "catalog_pendingjob": job,
        "catalog_posting": posting,
        "catalog_syncrun": run,
        "notify_notification": notification,
        "notify_emailoutbox": email,
        "submissions_submission": submission,
    }
    assert client.get(url("index")).status_code == 200
    for name, row in pages.items():
        assert client.get(url(f"{name}_changelist")).status_code == 200, name
        assert client.get(url(f"{name}_change", row.pk)).status_code == 200, name
    assert client.get(url("catalog_uncategorisedjob_changelist")).status_code == 200


def test_the_admin_needs_a_login(client: Client) -> None:
    response = client.get(url("catalog_pendingjob_changelist"))
    assert response.status_code == 302
    assert "login" in response["Location"]


def test_staff_without_permission_cannot_decide(client: Client) -> None:
    job = make_job()
    staff = User.objects.create_user("helper", password=None, is_staff=True)
    client.force_login(staff)
    response = client.post(url("catalog_pendingjob_changelist"), {"_approve": str(job.pk)})
    assert response.status_code == 403
    job.refresh_from_db()
    assert job.status == Job.Status.PENDING_REVIEW


def test_view_only_staff_see_the_queue_but_cannot_decide(client: Client) -> None:
    job = make_job()
    staff = User.objects.create_user("reader", password=None, is_staff=True)
    staff.user_permissions.add(Permission.objects.get(codename="view_pendingjob"))
    client.force_login(staff)
    assert client.get(url("catalog_pendingjob_changelist")).status_code == 200
    response = client.post(url("catalog_pendingjob_changelist"), {"_approve": str(job.pk)})
    assert "You may not decide jobs." in messages_of(response)
    job.refresh_from_db()
    assert job.status == Job.Status.PENDING_REVIEW


# --- the pending-review queue --------------------------------------------------------------


def test_the_queue_lists_only_pending_jobs_oldest_first(client: Client, owner: User) -> None:
    newer = make_job("Newer pending", posted_at=timezone.now() - timedelta(hours=1))
    older = make_job("Older pending", posted_at=timezone.now() - timedelta(days=3))
    make_job("Already live", status=Job.Status.ACTIVE)
    make_job("Turned down", status=Job.Status.REJECTED)
    response = client.get(url("catalog_pendingjob_changelist"))
    listed = [job.pk for job in response.context["cl"].result_list]
    assert listed == [older.pk, newer.pk]
    html = response.content.decode()
    assert f'name="_approve" value="{older.pk}"' in html
    assert f'name="_reject" value="{older.pk}"' in html
    assert "Open Worldwide: worldwide (location)" in html  # the evidence, beside the label


def test_approve_is_one_click_and_is_logged(client: Client, owner: User) -> None:
    job = make_job()
    response = client.post(url("catalog_pendingjob_changelist"), {"_approve": str(job.pk)})
    assert response.status_code == 302
    job.refresh_from_db()
    assert job.status == Job.Status.ACTIVE
    assert messages_of(response) == ["Approved 1 job(s)."]
    entry = LogEntry.objects.get()
    assert (entry.user, entry.object_id, entry.change_message) == (owner, str(job.pk), "Approved")


def test_reject_is_one_click_and_is_logged(client: Client, owner: User) -> None:
    job = make_job()
    client.post(url("catalog_pendingjob_changelist"), {"_reject": str(job.pk)})
    job.refresh_from_db()
    assert job.status == Job.Status.REJECTED
    assert LogEntry.objects.get().change_message == "Rejected"


def test_the_row_buttons_need_a_csrf_token(owner: User) -> None:
    job = make_job()
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(owner)
    response = strict.post(url("catalog_pendingjob_changelist"), {"_reject": str(job.pk)})
    assert response.status_code == 403
    job.refresh_from_db()
    assert job.status == Job.Status.PENDING_REVIEW


@pytest.mark.parametrize(
    "status", [Job.Status.ACTIVE, Job.Status.EXPIRED, Job.Status.ARCHIVED, Job.Status.REJECTED]
)
def test_reject_is_only_possible_from_pending_review(
    client: Client, owner: User, status: str
) -> None:
    job = make_job(status=status)
    with pytest.raises(ModerationError, match="not pending review"):
        moderation.reject(job.pk, by="owner")
    with pytest.raises(ModerationError, match="not pending review"):
        moderation.approve(job.pk, by="owner")
    # And through the admin: a stale tab posting the button changes nothing.
    response = client.post(url("catalog_pendingjob_changelist"), {"_reject": str(job.pk)})
    job.refresh_from_db()
    assert job.status == status
    assert any("not pending review" in message for message in messages_of(response))
    assert LogEntry.objects.count() == 0


def test_a_decision_on_a_missing_job_is_reported(client: Client, owner: User) -> None:
    response = client.post(url("catalog_pendingjob_changelist"), {"_approve": "999999"})
    assert messages_of(response) == ["That job no longer exists."]


def test_an_uncategorised_job_cannot_be_approved(client: Client, owner: User) -> None:
    job = make_job("Chief Vibes Officer", role_type=UNCATEGORISED)
    response = client.post(url("catalog_pendingjob_changelist"), {"_approve": str(job.pk)})
    job.refresh_from_db()
    assert job.status == Job.Status.PENDING_REVIEW
    assert any("promote it first" in message for message in messages_of(response))


@pytest.mark.parametrize(
    ("action", "expected"),
    [("approve_selected", Job.Status.ACTIVE), ("reject_selected", Job.Status.REJECTED)],
)
def test_bulk_decisions(client: Client, owner: User, action: str, expected: str) -> None:
    jobs = [make_job(f"Platform Engineer {number}") for number in range(3)]
    client.post(
        url("catalog_pendingjob_changelist"),
        {"action": action, "_selected_action": [str(job.pk) for job in jobs], "index": "0"},
    )
    assert set(Job.objects.values_list("status", flat=True)) == {expected}
    assert LogEntry.objects.count() == 3


def test_a_decision_updates_the_employer_submission(client: Client, owner: User) -> None:
    job = make_job()
    submission = Submission.objects.create(
        status=Submission.Status.PENDING_REVIEW,
        company_name="Acme",
        contact_name="Priya",
        title=job.title,
        description="text",
        apply_url="https://example.org/apply",
        job=job,
    )
    client.post(url("catalog_pendingjob_changelist"), {"_approve": str(job.pk)})
    submission.refresh_from_db()
    assert submission.status == Submission.Status.APPROVED
    assert submission.decided_by == "owner"
    assert submission.decided_at is not None


def test_a_rejection_reaches_the_submission_too() -> None:
    job = make_job()
    submission = Submission.objects.create(
        status=Submission.Status.PENDING_REVIEW,
        company_name="Acme",
        contact_name="Priya",
        title=job.title,
        description="text",
        apply_url="https://example.org/apply",
        job=job,
    )
    moderation.reject(job.pk, by="owner")
    submission.refresh_from_db()
    assert submission.status == Submission.Status.REJECTED


# --- the Uncategorised list ----------------------------------------------------------------


def test_the_list_shows_the_rule_that_fired_and_the_reminder(client: Client, owner: User) -> None:
    make_job("Civil Engineer", role_type=UNCATEGORISED)
    make_job("Chief Vibes Officer", role_type=UNCATEGORISED, status=Job.Status.ACTIVE)
    make_job("Site Reliability Engineer")  # categorised: not listed
    make_job("Old Sales Rep", role_type=UNCATEGORISED, status=Job.Status.REJECTED)  # decided
    response = client.get(url("catalog_uncategorisedjob_changelist"))
    titles = {job.title for job in response.context["cl"].result_list}
    assert titles == {"Civil Engineer", "Chief Vibes Officer"}
    html = response.content.decode()
    for title in titles:
        rule = classify_role(title).rule
        assert f'class="field-classifier_rule">{rule}<' in html, title
    assert classify_role("Civil Engineer").rule.startswith("block:")
    assert PROMOTE_REMINDER in messages_of(response)
    assert "classify.py" in PROMOTE_REMINDER
    assert "golden_titles.py" in PROMOTE_REMINDER


def test_the_list_defaults_to_this_week(client: Client, owner: User) -> None:
    make_job("Recent Oddity", role_type=UNCATEGORISED)
    make_job("Old Oddity", role_type=UNCATEGORISED, created_at=timezone.now() - timedelta(days=30))
    week = client.get(url("catalog_uncategorisedjob_changelist"))
    assert {job.title for job in week.context["cl"].result_list} == {"Recent Oddity"}
    everything = client.get(url("catalog_uncategorisedjob_changelist"), {"seen": "all"})
    assert len(everything.context["cl"].result_list) == 2


def promote_post(job: Job, role: str) -> dict[str, str]:
    return {
        "form-TOTAL_FORMS": "1",
        "form-INITIAL_FORMS": "1",
        "form-0-id": str(job.pk),
        "form-0-role_type": role,
        "_save": "Save",
    }


def test_promoting_sets_the_role_and_its_track_and_reminds(client: Client, owner: User) -> None:
    job = make_job("Guardian of Uptime", role_type=UNCATEGORISED, track=Job.Track.CORE)
    _name, track, role, _pattern = next(rule for rule in ROLE_RULES if rule[1].value == "security")
    response = client.post(url("catalog_uncategorisedjob_changelist"), promote_post(job, role))
    assert response.status_code == 302
    job.refresh_from_db()
    assert (job.role_type, job.track) == (role, track.value)
    shown = messages_of(response)
    assert any(message.startswith("Promoted 'Guardian of Uptime'") for message in shown)
    assert any(PROMOTE_REMINDER in message for message in shown)
    assert LogEntry.objects.filter(object_id=str(job.pk)).exists()


def test_leaving_the_row_alone_changes_nothing(client: Client, owner: User) -> None:
    job = make_job("Guardian of Uptime", role_type=UNCATEGORISED)
    before = job.updated_at
    client.post(url("catalog_uncategorisedjob_changelist"), promote_post(job, UNCATEGORISED))
    job.refresh_from_db()
    assert job.role_type == UNCATEGORISED
    assert job.updated_at == before


def test_a_made_up_role_cannot_be_chosen(client: Client, owner: User) -> None:
    job = make_job("Guardian of Uptime", role_type=UNCATEGORISED)
    response = client.post(
        url("catalog_uncategorisedjob_changelist"), promote_post(job, "DevOps Wizard")
    )
    assert response.status_code == 200  # the form is shown again with an error
    job.refresh_from_db()
    assert job.role_type == UNCATEGORISED
    with pytest.raises(ModerationError, match="not a role"):
        moderation.promote(job.pk, "DevOps Wizard")


def test_a_job_with_a_role_cannot_be_promoted_again() -> None:
    job = make_job()
    any_role = next(iter(moderation.ROLE_TRACKS))
    with pytest.raises(ModerationError, match="already"):
        moderation.promote(job.pk, any_role)


def test_every_role_maps_to_a_real_track() -> None:
    assert moderation.ROLE_TRACKS
    assert set(moderation.ROLE_TRACKS.values()) <= set(Job.Track.values)
    assert UNCATEGORISED not in moderation.ROLE_TRACKS


# --- badges ----------------------------------------------------------------------------------


def change_post(**values: str) -> dict[str, str]:
    return {"_save": "Save", **values}


def test_verified_and_featured_are_set_on_the_job_page(client: Client, owner: User) -> None:
    job = make_job(status=Job.Status.ACTIVE)
    until = timezone.now() + timedelta(days=14)
    response = client.post(
        url("catalog_job_change", job.pk),
        change_post(
            verified="on",
            is_featured="on",
            featured_until_0=until.strftime("%Y-%m-%d"),
            featured_until_1=until.strftime("%H:%M:%S"),
        ),
    )
    assert response.status_code == 302, response.context["adminform"].form.errors
    job.refresh_from_db()
    assert job.verified is True
    assert job.is_featured is True
    assert job.featured_until is not None
    assert abs(job.featured_until - until) < timedelta(seconds=2)
    assert "Verified" in LogEntry.objects.get().get_change_message()


@pytest.mark.parametrize(
    ("values", "error"),
    [
        ({"is_featured": "on"}, "Set an end date"),
        (
            {"is_featured": "on", "featured_until_0": "2020-01-01", "featured_until_1": "00:00:00"},
            "must be in the future",
        ),
        ({"featured_until_0": "2099-01-01", "featured_until_1": "00:00:00"}, "tick Featured"),
    ],
)
def test_featured_needs_a_sensible_end_date(
    client: Client, owner: User, values: dict[str, str], error: str
) -> None:
    job = make_job(status=Job.Status.ACTIVE)
    response = client.post(url("catalog_job_change", job.pk), change_post(**values))
    assert response.status_code == 200
    assert error in str(response.context["adminform"].form.errors)
    job.refresh_from_db()
    assert job.is_featured is False
    assert job.featured_until is None


def test_badge_actions(client: Client, owner: User) -> None:
    job = make_job(status=Job.Status.ACTIVE)

    def run(action: str) -> None:
        client.post(
            url("catalog_job_changelist"),
            {"action": action, "_selected_action": [str(job.pk)], "index": "0"},
        )
        job.refresh_from_db()

    run("mark_verified")
    assert job.verified is True
    run("feature_30_days")
    assert job.is_featured is True
    assert job.featured_until is not None
    assert timedelta(days=29) < job.featured_until - timezone.now() <= timedelta(days=30)
    run("remove_featured")
    assert job.is_featured is False
    assert job.featured_until is None
    run("clear_verified")
    assert job.verified is False
    assert LogEntry.objects.count() == 4


def test_featuring_into_the_past_is_refused() -> None:
    job = make_job()
    with pytest.raises(ModerationError, match="future"):
        moderation.feature(job.pk, until=datetime(2020, 1, 1, tzinfo=UTC))


# --- what the admin must not let anyone change -----------------------------------------------


def test_eligibility_evidence_and_status_cannot_be_edited(client: Client, owner: User) -> None:
    job = make_job(status=Job.Status.PENDING_REVIEW)
    response = client.post(
        url("catalog_job_change", job.pk),
        change_post(
            verified="on",
            eligibility="africa_based",
            eligibility_evidence="made up by an admin",
            status="active",
            role_type="DevOps Engineer",
            title="Changed",
            description="Changed",
        ),
    )
    assert response.status_code == 302
    job.refresh_from_db()
    assert job.verified is True  # the one editable field in the post was applied
    assert job.eligibility == Job.Eligibility.OPEN_WORLDWIDE
    assert job.eligibility_evidence == "worldwide (location)"
    assert job.status == Job.Status.PENDING_REVIEW
    assert (job.role_type, job.title, job.description) == ("SRE", "Site Reliability Engineer", "")


def test_verifying_a_job_leaves_its_eligibility_alone(client: Client, owner: User) -> None:
    job = make_job(eligibility=Job.Eligibility.UNCLEAR, eligibility_evidence="")
    moderation.set_verified(job.pk, True)
    job.refresh_from_db()
    assert job.verified is True
    assert (job.eligibility, job.eligibility_evidence) == (Job.Eligibility.UNCLEAR, "")


def test_the_job_form_has_no_input_for_pipeline_fields(client: Client, owner: User) -> None:
    job = make_job()
    form = client.get(url("catalog_job_change", job.pk)).context["adminform"].form
    assert set(form.fields) == {"verified", "is_featured", "featured_until", "closes_at"}


def test_feed_text_is_shown_escaped_never_rendered(client: Client, owner: User) -> None:
    source = make_source()
    job = make_job(description=f"Line one\n{SCRIPT}", title=f"SRE {SCRIPT}")
    posting = Posting.objects.create(
        job=job,
        source=source,
        external_id="r-1",
        apply_url="https://example.org/apply",
        raw_payload={"description": SCRIPT, "nested": {"html": "<img src=x onerror=alert(1)>"}},
    )
    run = SyncRun.objects.create(source=source, error=SCRIPT)
    submission = Submission.objects.create(
        company_name="Acme",
        contact_name="Priya",
        title="SRE",
        description=SCRIPT,
        apply_url="https://example.org/apply",
        review_flags=[SCRIPT],
    )
    notification = Notification.objects.create(
        kind="digest", period_key="2026-12-23", body=SCRIPT, last_error=SCRIPT
    )
    pages = [
        url("catalog_job_change", job.pk),
        url("catalog_pendingjob_changelist"),
        url("catalog_posting_change", posting.pk),
        url("catalog_syncrun_change", run.pk),
        url("submissions_submission_change", submission.pk),
        url("notify_notification_change", notification.pk),
    ]
    for page in pages:
        html = client.get(page).content.decode()
        assert SCRIPT not in html, page
        assert "<img src=x" not in html, page
        assert "&lt;script&gt;" in html, page
    assert ESCAPED in client.get(pages[0]).content.decode()


def test_feed_urls_are_text_not_links(client: Client, owner: User) -> None:
    posting = Posting.objects.create(
        job=make_job(),
        source=make_source(),
        external_id="r-1",
        apply_url="https://evil.example/apply",
        source_url="https://evil.example/listing",
    )
    html = client.get(url("catalog_posting_change", posting.pk)).content.decode()
    assert "https://evil.example/apply" in html
    assert 'href="https://evil.example' not in html


@pytest.mark.parametrize(
    "name",
    [
        "catalog_job",
        "catalog_pendingjob",
        "catalog_uncategorisedjob",
        "catalog_posting",
        "catalog_syncrun",
        "catalog_company",
        "notify_notification",
        "notify_emailoutbox",
        "submissions_submission",
    ],
)
def test_pipeline_tables_cannot_be_added_to_by_hand(client: Client, owner: User, name: str) -> None:
    assert client.get(url(f"{name}_add")).status_code == 403


def test_records_cannot_be_deleted_or_edited_by_hand(client: Client, owner: User) -> None:
    source = make_source()
    job = make_job()
    posting = Posting.objects.create(
        job=job, source=source, external_id="r-1", apply_url="https://example.org/apply"
    )
    run = SyncRun.objects.create(source=source)
    for name, row in (
        ("catalog_job", job),
        ("catalog_posting", posting),
        ("catalog_syncrun", run),
        ("catalog_source", source),
        ("catalog_company", job.company),
    ):
        assert client.post(url(f"{name}_delete", row.pk), {"post": "yes"}).status_code == 403, name
    assert (
        client.post(url("catalog_syncrun_change", run.pk), {"status": "success"}).status_code == 403
    )
    assert (
        client.post(
            url("catalog_posting_change", posting.pk), {"apply_url": "https://evil.example"}
        ).status_code
        == 403
    )
    run.refresh_from_db()
    posting.refresh_from_db()
    assert run.status == SyncRun.Status.FAILED
    assert posting.apply_url == "https://example.org/apply"


def test_source_settings_are_editable_but_health_and_slug_are_not(
    client: Client, owner: User
) -> None:
    source = make_source()
    form = client.get(url("catalog_source_change", source.pk)).context["adminform"].form
    assert {"enabled", "daily_fetch_limit", "freshness_limit_hours"} <= set(form.fields)
    assert not {"health", "last_success_at", "slug"} & set(form.fields)
    add_form = client.get(url("catalog_source_add")).context["adminform"].form
    assert "slug" in add_form.fields  # a new source still needs one


# --- the email outbox --------------------------------------------------------------------------


def make_email(key: str, status: str, **extra: Any) -> EmailOutbox:
    return EmailOutbox.objects.create(
        idempotency_key=key,
        kind=EmailOutbox.Kind.SUBMISSION_CONFIRM,
        to_email="employer@example.com",
        subject="Received",
        body_text="Thanks",
        status=status,
        **extra,
    )


def test_dead_emails_can_be_queued_again(client: Client, owner: User) -> None:
    long_ago = timezone.now() - timedelta(days=3)
    dead = make_email(
        "k:dead", EmailOutbox.Status.DEAD, attempts=6, last_error="550", next_attempt_at=long_ago
    )
    sent = make_email("k:sent", EmailOutbox.Status.SENT, attempts=1, sent_at=long_ago)
    response = client.post(
        url("notify_emailoutbox_changelist"),
        {"action": "queue_again", "_selected_action": [str(dead.pk), str(sent.pk)], "index": "0"},
    )
    dead.refresh_from_db()
    sent.refresh_from_db()
    assert (dead.status, dead.attempts) == (EmailOutbox.Status.PENDING, 0)
    assert dead.next_attempt_at > long_ago
    assert dead.last_error == "550"  # kept, so the reason it died stays on record
    assert sent.status == EmailOutbox.Status.SENT  # never sent twice
    shown = messages_of(response)
    assert "Queued 1 email(s) again." in shown
    assert any("only dead ones" in message for message in shown)
    assert LogEntry.objects.get().object_id == str(dead.pk)


def test_the_dead_queue_is_one_filter_away(client: Client, owner: User) -> None:
    make_email("k:dead", EmailOutbox.Status.DEAD)
    make_email("k:pending", EmailOutbox.Status.PENDING)
    response = client.get(url("notify_emailoutbox_changelist"), {"status__exact": "dead"})
    assert [row.idempotency_key for row in response.context["cl"].result_list] == ["k:dead"]


def test_personal_data_stays_off_the_list_pages(client: Client, owner: User) -> None:
    make_email("k:1", EmailOutbox.Status.PENDING)
    Submission.objects.create(
        company_name="Acme",
        contact_name="Priya Private",
        contact_email="priya@example.com",
        title="SRE",
        description="text",
        apply_url="https://example.org/apply",
    )
    assert (
        "employer@example.com"
        not in client.get(url("notify_emailoutbox_changelist")).content.decode()
    )
    listing = client.get(url("submissions_submission_changelist")).content.decode()
    assert "priya@example.com" not in listing
    assert "Priya Private" not in listing


def test_an_email_cannot_be_edited_even_with_change_permission(client: Client, owner: User) -> None:
    email = make_email("k:1", EmailOutbox.Status.PENDING)
    form = client.get(url("notify_emailoutbox_change", email.pk)).context["adminform"].form
    assert form.fields == {}
    client.post(url("notify_emailoutbox_change", email.pk), {"to_email": "attacker@example.com"})
    email.refresh_from_db()
    assert email.to_email == "employer@example.com"


# --- review follow-ups: permissions, concurrent edits, history ----------------------------


def view_only(client: Client, *codenames: str) -> User:
    staff = User.objects.create_user("reader", password=None, is_staff=True)
    staff.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    client.force_login(staff)
    return staff


@pytest.mark.parametrize(
    ("page", "permission", "action"),
    [
        ("catalog_job", "view_job", "mark_verified"),
        ("catalog_job", "view_job", "clear_verified"),
        ("catalog_job", "view_job", "feature_30_days"),
        ("catalog_job", "view_job", "remove_featured"),
        ("catalog_pendingjob", "view_pendingjob", "approve_selected"),
        ("catalog_pendingjob", "view_pendingjob", "reject_selected"),
        ("catalog_uncategorisedjob", "view_uncategorisedjob", "reject_selected"),
    ],
)
def test_view_only_staff_cannot_run_any_action(
    client: Client, page: str, permission: str, action: str
) -> None:
    job = make_job(
        role_type=UNCATEGORISED if "uncategorised" in page else "SRE",
        verified=True,
        is_featured=True,
        featured_until=timezone.now() + timedelta(days=5),
    )
    before = Job.objects.values().get(pk=job.pk)
    view_only(client, permission)
    assert client.get(url(f"{page}_changelist")).status_code == 200

    client.post(
        url(f"{page}_changelist"),
        {"action": action, "_selected_action": [str(job.pk)], "index": "0"},
    )

    assert Job.objects.values().get(pk=job.pk) == before
    assert LogEntry.objects.count() == 0


def test_view_only_staff_cannot_promote_from_the_list(client: Client) -> None:
    job = make_job(title="Chief Vibes Officer", role_type=UNCATEGORISED)
    view_only(client, "view_uncategorisedjob")
    client.post(url("catalog_uncategorisedjob_changelist"), promote_post(job, "SRE"))
    job.refresh_from_db()
    assert job.role_type == UNCATEGORISED


def test_a_badge_save_writes_only_the_edited_columns(
    client: Client, owner: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = make_job(status=Job.Status.ACTIVE)
    saved: list[Any] = []
    original = Job.save

    def spy(self: Job, *args: Any, **kwargs: Any) -> None:
        saved.append(kwargs.get("update_fields"))
        original(self, *args, **kwargs)

    monkeypatch.setattr(Job, "save", spy)
    client.post(url("catalog_job_change", job.pk), change_post(verified="on"))
    # A whole-row save would write back status, role and track as read at the start of
    # the request, undoing a decision or promotion another moderator committed meanwhile.
    assert saved == [["verified", "updated_at"]]


def test_badges_can_be_set_on_an_uncategorised_jobs_own_page(client: Client, owner: User) -> None:
    job = make_job(title="Chief Vibes Officer", role_type=UNCATEGORISED)
    closes = timezone.now() + timedelta(days=9)
    response = client.post(
        url("catalog_uncategorisedjob_change", job.pk),
        change_post(
            verified="on",
            closes_at_0=closes.strftime("%Y-%m-%d"),
            closes_at_1=closes.strftime("%H:%M:%S"),
        ),
    )
    assert response.status_code == 302, response.context["adminform"].form.errors
    job.refresh_from_db()
    assert job.verified is True
    assert job.closes_at is not None
    assert job.role_type == UNCATEGORISED  # the detail page never promotes


def test_queue_history_is_kept_on_the_job_and_stays_reachable(client: Client, owner: User) -> None:
    promoted = make_job(title="Chief Vibes Officer", role_type=UNCATEGORISED)
    client.post(url("catalog_uncategorisedjob_changelist"), promote_post(promoted, "SRE"))
    rejected = make_job(title="Head of Synergy", role_type=UNCATEGORISED, dedup_key="r" * 64)
    client.post(
        url("catalog_uncategorisedjob_changelist"),
        {"action": "reject_selected", "_selected_action": [str(rejected.pk)], "index": "0"},
    )
    approved = make_job(dedup_key="a" * 64)
    client.post(url("catalog_pendingjob_changelist"), {"_approve": str(approved.pk)})

    entries = LogEntry.objects.all()
    assert {entry.object_id for entry in entries} == {
        str(promoted.pk),
        str(rejected.pk),
        str(approved.pk),
    }
    # All under the concrete Job, none under a queue the row has since left.
    assert set(entries.values_list("content_type__app_label", "content_type__model")) == {
        ("catalog", "job")
    }
    history = client.get(url("catalog_job_history", promoted.pk))
    assert history.status_code == 200
    message = entries.get(object_id=str(promoted.pk)).get_change_message()
    assert message
    assert message in history.content.decode()


@pytest.mark.parametrize("queue", ["catalog_pendingjob", "catalog_uncategorisedjob"])
def test_a_queues_history_link_leads_to_the_jobs_history(
    client: Client, owner: User, queue: str
) -> None:
    job = make_job(role_type=UNCATEGORISED)
    response = client.get(url(f"{queue}_history", job.pk))
    assert response.status_code == 302
    assert response["Location"] == reverse("admin:catalog_job_history", args=[job.pk])


def test_a_company_cannot_be_renamed_away_from_its_dedupe_key(client: Client, owner: User) -> None:
    company = make_job().company
    response = client.post(url("catalog_company_change", company.pk), {"name": "Renamed"})
    assert response.status_code == 403
    company.refresh_from_db()
    assert (company.name, company.normalized_name) == ("Acme", "acme")


def test_an_email_requeued_by_someone_else_is_reported_not_ignored(
    client: Client, owner: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    dead = make_email("k:dead", EmailOutbox.Status.DEAD, attempts=6)
    real_filter = EmailOutbox.objects.filter

    def lose_the_race(*args: Any, **kwargs: Any) -> Any:
        if "pk" in kwargs:  # the conditional update: another admin got there first
            real_filter(pk=kwargs["pk"]).update(status=EmailOutbox.Status.PENDING)
        return real_filter(*args, **kwargs)

    monkeypatch.setattr(EmailOutbox.objects, "filter", lose_the_race)
    response = client.post(
        url("notify_emailoutbox_changelist"),
        {"action": "queue_again", "_selected_action": [str(dead.pk)], "index": "0"},
    )
    shown = messages_of(response)
    assert any("only dead ones" in message for message in shown), shown
    assert not any("Queued" in message for message in shown)
    assert LogEntry.objects.count() == 0
