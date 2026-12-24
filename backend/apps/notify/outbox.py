"""Email outbox: queue a message, deliver it later with backoff (Task Plan L14C).

Django never sends mail inline. A view calls ``enqueue`` inside its own
transaction; ``send_outbox`` calls ``deliver_due`` from cron. Delivery is
at-least-once: a row is locked while it is sent and marked ``sent`` in the same
transaction, so two senders never deliver the same row, and a crash after the
SMTP server accepted the message but before the commit sends it again.
"""

from __future__ import annotations

import contextlib
import logging
import re
import smtplib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from .models import EmailOutbox

logger = logging.getLogger("outbox")

#: Wait after the 1st, 2nd, ... failed attempt. The attempt after the last wait is final.
BACKOFF: tuple[timedelta, ...] = (
    timedelta(minutes=10),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=6),
    timedelta(hours=24),
)
MAX_ATTEMPTS = len(BACKOFF) + 1
DEFAULT_BATCH = 50
MAX_ERROR_LENGTH = 500
REDACTED = "[recipient]"

_DUE_STATUSES = (EmailOutbox.Status.PENDING, EmailOutbox.Status.FAILED)


class DeliveryError(Exception):
    """A message was not delivered."""


class TemporaryDeliveryError(DeliveryError):
    """Worth another attempt: outage, timeout, throttling, bad credentials."""


class PermanentDeliveryError(DeliveryError):
    """Another attempt cannot succeed: the recipient address is invalid or refused."""


@dataclass(frozen=True)
class OutboundEmail:
    to_email: str
    subject: str
    body_text: str


class Mailer(Protocol):
    """What ``deliver_due`` needs from a mail transport. Tests pass a fake."""

    def send(self, message: OutboundEmail) -> None:
        """Deliver one message, or raise ``TemporaryDeliveryError``/``PermanentDeliveryError``."""

    def close(self) -> None:
        """Release the connection. Safe to call more than once."""


class SmtpMailer:
    """Send through Django's configured email backend (Amazon SES SMTP in production)."""

    def __init__(self) -> None:
        self._connection: Any = None

    def send(self, message: OutboundEmail) -> None:
        if "\n" in message.subject or "\r" in message.subject:
            # Header injection. Checked here so that the ValueError handler below can
            # treat what is left (a malformed sender setting) as our problem.
            raise PermanentDeliveryError("invalid message: line break in the subject")
        if self._connection is None:
            self._connection = get_connection(fail_silently=False)
        try:
            email = EmailMessage(
                subject=message.subject,
                body=message.body_text,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[message.to_email],
                connection=self._connection,
            )
            email.send(fail_silently=False)
        except smtplib.SMTPRecipientsRefused as exc:
            codes = [code for code, _text in exc.recipients.values()]
            if codes and all(500 <= code < 600 for code in codes):
                raise PermanentDeliveryError(f"recipient refused: {codes[0]}") from exc
            self.close()
            raise TemporaryDeliveryError(f"recipient deferred: {codes}") from exc
        except ValueError as exc:
            # The recipient and subject were checked before this point, so a header
            # Django cannot build means DEFAULT_FROM_EMAIL is wrong. That is fixed by
            # a deploy, not by killing every queued message.
            raise TemporaryDeliveryError(f"cannot build the message: {exc}") from exc
        except (smtplib.SMTPException, OSError) as exc:
            # Everything else (connection, auth, sender, throttling) is about us or the
            # server, not this recipient, so it must not kill the row.
            self.close()
            raise TemporaryDeliveryError(f"{type(exc).__name__}: {exc}") from exc

    def close(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            try:
                connection.close()
            except (smtplib.SMTPException, OSError):
                logger.warning("outbox: closing the mail connection failed")


def enqueue(
    *, idempotency_key: str, kind: str, to_email: str, subject: str, body_text: str
) -> tuple[EmailOutbox, bool]:
    """Queue one email. A repeated key returns the existing row and queues nothing.

    Returns ``(row, created)``. Call it inside the transaction that stores the
    thing the email is about, so both are saved or neither is.
    """
    if not idempotency_key:
        raise ValueError("idempotency_key is required")
    return EmailOutbox.objects.get_or_create(
        idempotency_key=idempotency_key,
        defaults={
            "kind": kind,
            "to_email": to_email,
            "subject": subject,
            "body_text": body_text,
        },
    )


def backoff_after(attempts: int) -> timedelta | None:
    """Wait before the next attempt, or None when ``attempts`` was the last one."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if attempts >= MAX_ATTEMPTS:
        return None
    return BACKOFF[attempts - 1]


def _address_forms(to_email: str) -> set[str]:
    """The address as stored and as a mail server may echo it back (IDNA domain)."""
    forms = {to_email}
    local, at, domain = to_email.rpartition("@")
    if at and domain:
        with contextlib.suppress(UnicodeError):
            forms.add(f"{local}@{domain.encode('idna').decode('ascii')}")
    return {form for form in forms if form}


def _clean_error(error: Exception, to_email: str) -> str:
    """Error text safe to store: no recipient address, bounded length."""
    text = str(error)
    for form in _address_forms(to_email):
        text = re.sub(re.escape(form), REDACTED, text, flags=re.IGNORECASE)
    return text[:MAX_ERROR_LENGTH]


def _is_valid_address(address: str) -> bool:
    try:
        validate_email(address)
    except ValidationError:
        return False
    return True


@dataclass
class DeliveryReport:
    sent: int = 0
    retried: int = 0
    dead: int = 0
    skipped: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "sent": self.sent,
            "retried": self.retried,
            "dead": self.dead,
            "skipped": self.skipped,
        }


def _mark_dead(row: EmailOutbox, reason: str) -> None:
    row.status = EmailOutbox.Status.DEAD
    row.last_error = reason
    row.save(update_fields=["status", "attempts", "last_error"])
    # The alert names the row, never the recipient.
    logger.critical(
        "outbox: message dead id=%s kind=%s attempts=%s", row.pk, row.kind, row.attempts
    )


def _deliver_one(
    pk: int, mailer: Mailer, now: datetime, clock: Callable[[], datetime], report: DeliveryReport
) -> None:
    """Attempt one row. ``now`` decides what is due; ``clock`` times what happens to it."""
    with transaction.atomic():
        row = (
            EmailOutbox.objects.select_for_update(skip_locked=True)
            .filter(pk=pk, status__in=_DUE_STATUSES, next_attempt_at__lte=now)
            .first()
        )
        if row is None:
            # Another sender holds it, or already dealt with it.
            report.skipped += 1
            return

        row.attempts += 1
        if not _is_valid_address(row.to_email):
            _mark_dead(row, "invalid or missing recipient address")
            report.dead += 1
            return

        try:
            mailer.send(OutboundEmail(row.to_email, row.subject, row.body_text))
        except PermanentDeliveryError as exc:
            _mark_dead(row, _clean_error(exc, row.to_email))
            report.dead += 1
        except TemporaryDeliveryError as exc:
            wait = backoff_after(row.attempts)
            if wait is None:
                _mark_dead(row, _clean_error(exc, row.to_email))
                report.dead += 1
                return
            row.status = EmailOutbox.Status.FAILED
            row.last_error = _clean_error(exc, row.to_email)
            # From the failure, not from the start of the batch: a batch of slow
            # timeouts can outlast the first wait, and the retry would be due at once.
            row.next_attempt_at = clock() + wait
            row.save(update_fields=["status", "attempts", "last_error", "next_attempt_at"])
            report.retried += 1
        else:
            row.status = EmailOutbox.Status.SENT
            row.sent_at = clock()
            row.last_error = ""
            row.save(update_fields=["status", "attempts", "last_error", "sent_at"])
            report.sent += 1


def deliver_due(
    mailer: Mailer, *, now: datetime | None = None, limit: int = DEFAULT_BATCH
) -> DeliveryReport:
    """Send up to ``limit`` due rows, oldest first, and report what happened.

    One row failing never stops the rest. Only the two delivery errors are
    handled; anything else is a bug and propagates.

    ``now`` fixes the clock for the whole batch (tests). Without it, each row's
    ``sent_at`` or retry time is read when that row is dealt with.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")
    moment = now if now is not None else timezone.now()
    clock: Callable[[], datetime] = (lambda: moment) if now is not None else timezone.now
    due = list(
        EmailOutbox.objects.filter(status__in=_DUE_STATUSES, next_attempt_at__lte=moment)
        .order_by("next_attempt_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    report = DeliveryReport()
    try:
        for pk in due:
            _deliver_one(pk, mailer, moment, clock, report)
    finally:
        mailer.close()
    return report
