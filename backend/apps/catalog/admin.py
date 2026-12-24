"""Admin for the catalog (Task Plan L13).

Three ideas shape it:

* **Queues, not tables.** "Pending review" and "Uncategorised titles" are their own
  entries in the sidebar, each showing only what needs a decision.
* **Decisions go through ``moderation``.** ``status`` is read-only in every form; it
  changes only by approve and reject, which enforce the status machine.
* **Evidence is not editable.** ``eligibility`` and ``eligibility_evidence`` are
  written by the ingest rules and are read-only here. The human signal is the
  separate Verified badge. Feed text (description, raw payload) is shown escaped.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied
from django.db.models import Model, QuerySet, URLField
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from apps.common.adminutils import ReadOnlyAdmin, plain_text, pretty_json
from apps.ingest.classify import UNCATEGORISED, classify_role

from . import moderation
from .models import Company, Job, PendingJob, Posting, Source, SyncRun, UncategorisedJob

if TYPE_CHECKING:
    _JobAdminBase = admin.ModelAdmin[Job]
    _SourceAdminBase = admin.ModelAdmin[Source]
    _ListFilterBase = admin.SimpleListFilter
else:
    _JobAdminBase = _SourceAdminBase = admin.ModelAdmin
    _ListFilterBase = admin.SimpleListFilter

PROMOTE_REMINDER = (
    "Promoting fixes one job. The real fix is a rule in apps/ingest/classify.py plus the "
    "title in tests/golden_titles.py, or the next job with this title lands here again."
)
OPEN_STATUSES = (Job.Status.PENDING_REVIEW, Job.Status.ACTIVE)


def _username(request: HttpRequest) -> str:
    return request.user.get_username()


# --- sources and companies ------------------------------------------------------------


@admin.register(Source)
class SourceAdmin(_SourceAdminBase):
    list_display = (
        "name",
        "slug",
        "kind",
        "enabled",
        "health",
        "last_success_at",
        "daily_fetch_limit",
        "freshness_limit_hours",
    )
    list_filter = ("enabled", "health", "kind", "runner")
    search_fields = ("name", "slug")
    # Health and the last success are facts recorded by sync runs, not settings.
    readonly_fields = ("health", "last_success_at", "created_at")
    prepopulated_fields = {"slug": ("name",)}

    def formfield_for_dbfield(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        if isinstance(db_field, URLField):
            kwargs["assume_scheme"] = "https"  # a terms link typed without a scheme
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def get_readonly_fields(self, request: HttpRequest, obj: Source | None = None) -> Any:
        fields = tuple(super().get_readonly_fields(request, obj))
        # The slug names the source in cron lines and config files: fixed once created.
        return (*fields, "slug") if obj is not None else fields

    def get_prepopulated_fields(
        self, request: HttpRequest, obj: Source | None = None
    ) -> dict[str, Any]:
        return {} if obj is not None else dict(self.prepopulated_fields)

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False  # disable a source instead; its runs and postings are history


@admin.register(Company)
class CompanyAdmin(ReadOnlyAdmin):
    """Companies are created by the pipeline, which derives ``normalized_name`` (the
    dedupe key) from the name. A hand-made or renamed row would carry a wrong key."""

    list_display = ("name", "normalized_name", "created_at")
    search_fields = ("name", "normalized_name")
    fields = ("name", "normalized_name", "created_at")


# --- jobs --------------------------------------------------------------------------------


class JobForm(forms.ModelForm):  # type: ignore[type-arg]
    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        featured, until = data.get("is_featured"), data.get("featured_until")
        if featured and until is None:
            self.add_error("featured_until", "Set an end date for a featured job.")
        if featured and until is not None and until <= timezone.now():
            self.add_error("featured_until", "The end date must be in the future.")
        if not featured and until is not None:
            self.add_error("featured_until", "Clear the end date, or tick Featured.")
        return data


class _JobAdminCore(_JobAdminBase):
    """What the three job admins share: the form, read-only fields and badge actions."""

    form = JobForm
    search_fields = ("title", "company_name", "slug")
    ordering = ("-posted_at",)
    list_per_page = 50
    list_select_related = ("company",)

    # Everything the ingest pipeline or the moderation rules own is read-only.
    readonly_fields = (
        "slug",
        "status",
        "company",
        "company_name",
        "title",
        "description_text",
        "role_type",
        "track",
        "experience_level",
        "location_type",
        "location_detail",
        "eligibility",
        "eligibility_evidence",
        "classifier_rule",
        "salary_min",
        "salary_max",
        "salary_currency",
        "salary_period",
        "tags",
        "dedup_key",
        "posted_at",
        "expired_at",
        "stripped_at",
        "created_at",
        "updated_at",
        "postings_list",
    )
    fieldsets = (
        (None, {"fields": ("title", "company", "status", "slug")}),
        (
            "Badges you set",
            {
                "fields": ("verified", "is_featured", "featured_until", "closes_at"),
                "description": "Verified is the human badge. It does not change the "
                "eligibility label below, which only the ingest rules write.",
            },
        ),
        (
            "Classification (read-only: fix the rule, not the row)",
            {"fields": ("track", "role_type", "classifier_rule", "experience_level")},
        ),
        (
            "Eligibility (read-only evidence)",
            {"fields": ("eligibility", "eligibility_evidence")},
        ),
        (
            "Location and salary",
            {
                "fields": (
                    "location_type",
                    "location_detail",
                    "salary_min",
                    "salary_max",
                    "salary_currency",
                    "salary_period",
                )
            },
        ),
        ("Description (plain text, shown escaped)", {"fields": ("description_text", "tags")}),
        ("Sources", {"fields": ("postings_list",)}),
        (
            "Record",
            {
                "fields": (
                    "dedup_key",
                    "posted_at",
                    "expired_at",
                    "stripped_at",
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False  # jobs come from the pipeline or an employer submission

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False  # reject or let it expire; the tombstone is kept 12 months

    def save_model(self, request: HttpRequest, obj: Job, form: Any, change: bool) -> None:
        # Only what the form changed. Saving the whole row would write back the status,
        # role and track as they were when the page loaded, undoing a decision or a
        # promotion another moderator made in the meantime.
        edited = [name for name in form.changed_data if name in form.fields]
        if edited:
            obj.save(update_fields=[*edited, "updated_at"])

    def log_change(self, request: HttpRequest, obj: Job, message: Any) -> LogEntry:
        # The queues are proxy models. A row leaves its queue once decided or promoted,
        # so history kept under the proxy would become unreachable: keep it on Job.
        concrete = obj if type(obj) is Job else Job.objects.get(pk=obj.pk)
        return super().log_change(request, concrete, message)

    def history_view(
        self, request: HttpRequest, object_id: str, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        if self.model is not Job:
            return HttpResponseRedirect(reverse("admin:catalog_job_history", args=[object_id]))
        return super().history_view(request, object_id, extra_context)

    @admin.display(description="Description")
    def description_text(self, obj: Job) -> SafeString:
        return plain_text(obj.description)

    @admin.display(description="Rule that fired")
    def classifier_rule(self, obj: Job) -> str:
        return classify_role(obj.title).rule

    @admin.display(description="Postings")
    def postings_list(self, obj: Job) -> SafeString | str:
        rows = [
            (posting.source.name, posting.external_id, posting.apply_url_status)
            for posting in obj.postings.select_related("source")
        ]
        if not rows:
            return "No postings (employer submission or not yet attached)."
        return format_html_join("\n", "<div>{} · {} · apply link {}</div>", rows)

    # -- badge actions --

    def _each(self, request: HttpRequest, queryset: QuerySet[Job], verb: str, change: Any) -> None:
        done = 0
        for job in queryset:
            try:
                change(job)
            except moderation.ModerationError as exc:
                self.message_user(request, str(exc), messages.ERROR)
                continue
            self.log_change(request, job, verb)
            done += 1
        if done:
            self.message_user(request, f"{verb}: {done} job(s).", messages.SUCCESS)

    @admin.action(description="Mark as Verified", permissions=["change"])
    def mark_verified(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._each(
            request, queryset, "Marked verified", lambda j: moderation.set_verified(j.pk, True)
        )

    @admin.action(description="Remove Verified", permissions=["change"])
    def clear_verified(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._each(
            request, queryset, "Removed verified", lambda j: moderation.set_verified(j.pk, False)
        )

    @admin.action(description="Feature for 30 days", permissions=["change"])
    def feature_30_days(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._each(request, queryset, "Featured for 30 days", lambda j: moderation.feature(j.pk))

    @admin.action(description="Remove Featured", permissions=["change"])
    def remove_featured(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._each(request, queryset, "Removed featured", lambda j: moderation.unfeature(j.pk))


@admin.register(Job)
class JobAdmin(_JobAdminCore):
    """Every job, for search and for setting Verified and Featured."""

    list_display = (
        "title",
        "company_name",
        "status",
        "track",
        "role_type",
        "eligibility",
        "verified",
        "is_featured",
        "posted_at",
    )
    list_filter = (
        "status",
        "track",
        "eligibility",
        "verified",
        "is_featured",
        "experience_level",
        "location_type",
        "postings__source",
    )
    date_hierarchy = "posted_at"
    actions = (
        "mark_verified",
        "clear_verified",
        "feature_30_days",
        "remove_featured",
    )


@admin.register(PendingJob)
class PendingJobAdmin(_JobAdminCore):
    """The review queue. Approve or Reject on the row is one click."""

    list_display = (
        "title",
        "company_name",
        "track",
        "role_type",
        "eligibility_with_evidence",
        "sources",
        "posted_at",
        "decide",
    )
    list_filter = ("track", "eligibility", "postings__source")
    ordering = ("posted_at",)  # oldest first: the queue
    actions = ("approve_selected", "reject_selected")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Job]:
        return (
            super()
            .get_queryset(request)
            .filter(status=Job.Status.PENDING_REVIEW)
            .prefetch_related("postings__source")
        )

    @admin.display(description="Eligibility")
    def eligibility_with_evidence(self, obj: Job) -> str:
        label = obj.get_eligibility_display()
        return f"{label}: {obj.eligibility_evidence}" if obj.eligibility_evidence else label

    @admin.display(description="Sources")
    def sources(self, obj: Job) -> str:
        names = sorted({posting.source.name for posting in obj.postings.all()})
        return ", ".join(names) or "Employer"

    @admin.display(description="Decide")
    def decide(self, obj: Job) -> SafeString:
        # Submit buttons of the changelist form: a POST with the CSRF token, no JavaScript.
        return format_html(
            '<button type="submit" name="_approve" value="{0}" class="button">Approve</button> '
            '<button type="submit" name="_reject" value="{0}" class="button">Reject</button>',
            obj.pk,
        )

    def _decide(self, request: HttpRequest, job_ids: list[int], approve: bool) -> None:
        verb = "Approved" if approve else "Rejected"
        decide = moderation.approve if approve else moderation.reject
        done = 0
        for job_id in job_ids:
            try:
                job = decide(job_id, by=_username(request))
            except Job.DoesNotExist:
                self.message_user(request, "That job no longer exists.", messages.ERROR)
                continue
            except moderation.ModerationError as exc:
                self.message_user(request, str(exc), messages.ERROR)
                continue
            self.log_change(request, job, verb)
            done += 1
        if done:
            self.message_user(request, f"{verb} {done} job(s).", messages.SUCCESS)

    def changelist_view(
        self, request: HttpRequest, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        if request.method == "POST":
            if not self.has_view_or_change_permission(request):
                raise PermissionDenied
            for name, approve in (("_approve", True), ("_reject", False)):
                value = request.POST.get(name, "")
                if value.isdigit():
                    if not self.has_change_permission(request):
                        self.message_user(request, "You may not decide jobs.", messages.ERROR)
                    else:
                        self._decide(request, [int(value)], approve)
                    return HttpResponseRedirect(request.get_full_path())
        return super().changelist_view(request, extra_context)

    @admin.action(description="Approve selected jobs", permissions=["change"])
    def approve_selected(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._decide(request, list(queryset.values_list("pk", flat=True)), approve=True)

    @admin.action(description="Reject selected jobs", permissions=["change"])
    def reject_selected(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._decide(request, list(queryset.values_list("pk", flat=True)), approve=False)


class SeenFilter(_ListFilterBase):
    """Defaults to the last 7 days, because the list is a weekly chore."""

    title = "first seen"
    parameter_name = "seen"

    def lookups(self, request: HttpRequest, model_admin: Any) -> list[tuple[str, str]]:
        return [("all", "Any time")]

    def choices(self, changelist: Any) -> Any:
        yield {
            "selected": self.value() is None,
            "query_string": changelist.get_query_string(remove=[self.parameter_name]),
            "display": "Last 7 days",
        }
        yield {
            "selected": self.value() == "all",
            "query_string": changelist.get_query_string({self.parameter_name: "all"}),
            "display": "Any time",
        }

    def queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> QuerySet[Any]:
        if self.value() == "all":
            return queryset
        return queryset.filter(created_at__gte=timezone.now() - timedelta(days=7))


class PromoteForm(forms.ModelForm):  # type: ignore[type-arg]
    role_type = forms.ChoiceField(
        label="Promote to",
        choices=lambda: [
            (UNCATEGORISED, "(leave)"),
            *((r, r) for r in sorted(moderation.ROLE_TRACKS)),
        ],
    )

    class Meta:
        model = UncategorisedJob
        fields = ("role_type",)


@admin.register(UncategorisedJob)
class UncategorisedJobAdmin(_JobAdminCore):
    """Titles no rule recognised. Pick a role in the row and Save to promote one job."""

    list_display = ("title", "company_name", "classifier_rule", "status", "created_at", "role_type")
    list_display_links = ("title",)
    list_editable = ("role_type",)
    list_filter = (SeenFilter, "status", "postings__source")
    ordering = ("-created_at",)
    actions = ("reject_selected",)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Job]:
        return (
            super().get_queryset(request).filter(role_type=UNCATEGORISED, status__in=OPEN_STATUSES)
        )

    def get_changelist_form(self, request: HttpRequest, **kwargs: Any) -> Any:
        return PromoteForm

    def changelist_view(
        self, request: HttpRequest, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        if request.method == "GET":
            self.message_user(request, PROMOTE_REMINDER, messages.WARNING)
        return super().changelist_view(request, extra_context)

    def save_model(self, request: HttpRequest, obj: Job, form: Any, change: bool) -> None:
        if not isinstance(form, PromoteForm):
            # The job's own page: badges and the close date, saved like any other job.
            super().save_model(request, obj, form, change)
            return
        role = form.cleaned_data.get("role_type", UNCATEGORISED)
        if role == UNCATEGORISED or "role_type" not in form.changed_data:
            return  # the row was left alone; nothing else on it is editable here
        try:
            moderation.promote(obj.pk, role)
        except moderation.ModerationError as exc:
            self.message_user(request, str(exc), messages.ERROR)
            return
        self.message_user(
            request,
            f"Promoted '{obj.title}' to {role} ({moderation.ROLE_TRACKS[role]}). "
            f"{PROMOTE_REMINDER}",
            messages.WARNING,
        )

    @admin.action(description="Reject selected (pending review only)", permissions=["change"])
    def reject_selected(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        for job in queryset:
            try:
                moderation.reject(job.pk, by=_username(request))
            except moderation.ModerationError as exc:
                self.message_user(request, str(exc), messages.ERROR)
                continue
            self.log_change(request, job, "Rejected")


# --- postings and runs: written by the pipeline only -------------------------------------


@admin.register(Posting)
class PostingAdmin(ReadOnlyAdmin):
    list_display = ("external_id", "source", "job", "apply_url_status", "last_seen_at", "gone_at")
    list_filter = ("source", "apply_url_status")
    search_fields = ("external_id", "job__title", "job__company_name")
    list_select_related = ("source", "job")
    date_hierarchy = "last_seen_at"
    fields = (
        "job",
        "source",
        "external_id",
        "source_url_text",
        "apply_url_text",
        "apply_url_status",
        "first_seen_at",
        "last_seen_at",
        "missing_runs",
        "gone_at",
        "payload_hash",
        "raw_payload_text",
    )

    # URLs from a feed are shown as text, not as links to click from inside the admin.
    @admin.display(description="Source URL")
    def source_url_text(self, obj: Posting) -> SafeString:
        return plain_text(obj.source_url)

    @admin.display(description="Apply URL")
    def apply_url_text(self, obj: Posting) -> SafeString:
        return plain_text(obj.apply_url)

    @admin.display(description="Raw payload")
    def raw_payload_text(self, obj: Posting) -> SafeString:
        return pretty_json(obj.raw_payload)


@admin.register(SyncRun)
class SyncRunAdmin(ReadOnlyAdmin):
    list_display = (
        "started_at",
        "source",
        "status",
        "complete",
        "anomaly",
        "http_requests",
        "fetched",
        "accepted",
        "rejected",
        "would_expire",
    )
    list_filter = ("source", "status", "complete", "anomaly")
    search_fields = ("run_id", "error")
    date_hierarchy = "started_at"
    list_select_related = ("source",)
    fields = (
        "run_id",
        "source",
        "started_at",
        "finished_at",
        "status",
        "complete",
        "anomaly",
        "accepted_by",
        "http_requests",
        "fetched",
        "accepted",
        "rejected",
        "would_expire",
        "error_text",
    )

    @admin.display(description="Error")
    def error_text(self, obj: SyncRun) -> SafeString:
        return plain_text(obj.error)
