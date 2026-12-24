"""Admin for notifications and the email outbox (Task Plan L13). Read-only records,
plus one action: put dead emails back in the queue once the cause is fixed."""

from __future__ import annotations

from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.safestring import SafeString

from apps.common.adminutils import ReadOnlyAdmin, plain_text

from .models import EmailOutbox, Notification


@admin.register(Notification)
class NotificationAdmin(ReadOnlyAdmin):
    list_display = ("period_key", "channel", "kind", "status", "attempts", "created_at", "sent_at")
    list_filter = ("status", "channel", "kind")
    search_fields = ("period_key", "last_error")
    date_hierarchy = "created_at"
    fields = (
        "channel",
        "kind",
        "period_key",
        "topic_id",
        "status",
        "attempts",
        "external_message_id",
        "created_at",
        "sent_at",
        "body_text",
        "last_error_text",
    )

    @admin.display(description="Body")
    def body_text(self, obj: Notification) -> SafeString:
        return plain_text(obj.body)

    @admin.display(description="Last error")
    def last_error_text(self, obj: Notification) -> SafeString:
        return plain_text(obj.last_error)


@admin.register(EmailOutbox)
class EmailOutboxAdmin(ReadOnlyAdmin):
    # The recipient is personal data: on the detail page only, never in the list.
    list_display = ("idempotency_key", "kind", "status", "attempts", "next_attempt_at", "sent_at")
    list_filter = ("status", "kind")
    search_fields = ("idempotency_key", "subject")
    date_hierarchy = "created_at"
    actions = ("queue_again",)
    fields = (
        "idempotency_key",
        "kind",
        "status",
        "attempts",
        "next_attempt_at",
        "created_at",
        "sent_at",
        "to_email",
        "subject",
        "body_text_shown",
        "last_error_text",
    )

    @admin.display(description="Body")
    def body_text_shown(self, obj: EmailOutbox) -> SafeString:
        return plain_text(obj.body_text)

    @admin.display(description="Last error")
    def last_error_text(self, obj: EmailOutbox) -> SafeString:
        return plain_text(obj.last_error)

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        # Needed for the action to be offered; every field is still read-only.
        return request.user.has_perm("notify.change_emailoutbox")

    def get_readonly_fields(self, request: HttpRequest, obj: object = None) -> tuple[str, ...]:
        return self.fields

    @admin.action(description="Queue dead emails again", permissions=["change"])
    def queue_again(self, request: HttpRequest, queryset: QuerySet[EmailOutbox]) -> None:
        dead = queryset.filter(status=EmailOutbox.Status.DEAD)
        skipped = queryset.count() - dead.count()
        requeued = 0
        for row in dead:
            # Conditional update: a row another admin already requeued is not reset twice.
            changed = EmailOutbox.objects.filter(pk=row.pk, status=EmailOutbox.Status.DEAD).update(
                status=EmailOutbox.Status.PENDING, attempts=0, next_attempt_at=timezone.now()
            )
            if changed:
                self.log_change(request, row, "Queued again after dead")
                requeued += 1
            else:
                skipped += 1  # someone else requeued it between the two queries
        if requeued:
            self.message_user(request, f"Queued {requeued} email(s) again.", messages.SUCCESS)
        if skipped:
            self.message_user(
                request,
                f"Left {skipped} email(s) alone: only dead ones can be queued again.",
                messages.WARNING,
            )
