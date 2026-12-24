"""Admin for employer submissions (Task Plan L13). The decision is made on the job in
the "Pending review" queue; this is the record of what the employer sent."""

from __future__ import annotations

from django.contrib import admin
from django.utils.safestring import SafeString

from apps.common.adminutils import ReadOnlyAdmin, plain_text, pretty_json

from .models import Submission


@admin.register(Submission)
class SubmissionAdmin(ReadOnlyAdmin):
    # Contact name and email are personal data: on the detail page only.
    list_display = ("title", "company_name", "status", "flag_count", "created_at", "decided_at")
    list_filter = ("status",)
    search_fields = ("title", "company_name")
    date_hierarchy = "created_at"
    list_select_related = ("job",)
    fields = (
        "status",
        "job",
        "review_flags_text",
        "title",
        "company_name",
        "company_website_text",
        "apply_url_text",
        "description_text",
        "location_type",
        "location_detail",
        "salary_min",
        "salary_max",
        "salary_currency",
        "salary_period",
        "tags",
        "closes_at",
        "contact_name",
        "contact_email",
        "created_at",
        "confirmed_at",
        "decided_at",
        "decided_by",
    )

    @admin.display(description="Flags")
    def flag_count(self, obj: Submission) -> int:
        return len(obj.review_flags or [])

    @admin.display(description="Review flags")
    def review_flags_text(self, obj: Submission) -> SafeString:
        return pretty_json(obj.review_flags)

    @admin.display(description="Description")
    def description_text(self, obj: Submission) -> SafeString:
        return plain_text(obj.description)

    # Employer-supplied URLs are shown as text, not as links to click from the admin.
    @admin.display(description="Company website")
    def company_website_text(self, obj: Submission) -> SafeString:
        return plain_text(obj.company_website)

    @admin.display(description="Apply URL")
    def apply_url_text(self, obj: Submission) -> SafeString:
        return plain_text(obj.apply_url)
