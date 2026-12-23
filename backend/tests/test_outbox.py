"""Email outbox delivery. Needs MySQL: row locks and SKIP LOCKED are the point."""

import logging
import smtplib
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.core import mail
from django.core.management import call_command
from django.db import close_old_connections, connection, transaction

from apps.notify import outbox
from apps.notify.management.commands import send_outbox
from apps.notify.models import EmailOutbox
from apps.notify.outbox import (
    OutboundEmail,
    PermanentDeliveryError,
    SmtpMailer,
    TemporaryDeliveryError,
)

pytestmark = pytest.mark.django_db

NOON = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
RECIPIENT = "employer@example.com"


class FakeMailer:
    """Records what it sent. ``outage`` and ``reject`` force the two failures."""

    def __init__(self) -> None:
        self.sent: list[OutboundEmail] = []
        self.outage = False
        self.reject: set[str] = set()
        self.closed = 0
        self._lock = threading.Lock()

    def send(self, message: OutboundEmail) -> None:
        if self.outage:
            raise TemporaryDeliveryError(f"connection refused while sending to {message.to_email}")
        if message.to_email in self.reject:
            raise PermanentDeliveryError("recipient refused: 550")
        with self._lock:
            self.sent.append(message)

    def close(self) -> None:
        self.closed += 1


def queue(
    key: str = "submission_confirm:1", to_email: str = RECIPIENT, **extra: Any
) -> EmailOutbox:
    values: dict[str, Any] = {
        "idempotency_key": key,
        "kind": EmailOutbox.Kind.SUBMISSION_CONFIRM,
        "to_email": to_email,
        "subject": "We received your job",
        "body_text": "Thank you.",
        "next_attempt_at": NOON - timedelta(minutes=1),
    }
    values.update(extra)
    return EmailOutbox.objects.create(**values)


# --- enqueue ------------------------------------------------------------------------


def test_enqueue_creates_a_pending_row() -> None:
    row, created = outbox.enqueue(
        idempotency_key="submission_confirm:7",
        kind=EmailOutbox.Kind.SUBMISSION_CONFIRM,
        to_email=RECIPIENT,
        subject="Received",
        body_text="Body",
    )
    assert created
    assert row.status == EmailOutbox.Status.PENDING
    assert row.attempts == 0


def test_enqueue_with_a_repeated_key_queues_nothing_new() -> None:
    values = {
        "idempotency_key": "submission_confirm:7",
        "kind": EmailOutbox.Kind.SUBMISSION_CONFIRM,
        "to_email": RECIPIENT,
        "subject": "Received",
        "body_text": "Body",
    }
    first, _ = outbox.enqueue(**values)
    second, created = outbox.enqueue(**{**values, "subject": "A retried request"})
    assert not created
    assert second.pk == first.pk
    assert EmailOutbox.objects.count() == 1
    assert EmailOutbox.objects.get().subject == "Received"


def test_enqueue_refuses_an_empty_key() -> None:
    with pytest.raises(ValueError, match="idempotency_key"):
        outbox.enqueue(
            idempotency_key="",
            kind="submission_confirm",
            to_email=RECIPIENT,
            subject="s",
            body_text="b",
        )


# --- backoff schedule ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("attempts", "expected"),
    [
        (1, timedelta(minutes=10)),
        (2, timedelta(minutes=30)),
        (3, timedelta(hours=2)),
        (4, timedelta(hours=6)),
        (5, timedelta(hours=24)),
        (6, None),
        (7, None),
    ],
)
def test_backoff_schedule(attempts: int, expected: timedelta | None) -> None:
    assert outbox.backoff_after(attempts) == expected


def test_backoff_refuses_zero_attempts() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        outbox.backoff_after(0)


def test_six_attempts_in_total() -> None:
    assert outbox.MAX_ATTEMPTS == 6


# --- delivery -----------------------------------------------------------------------


def test_due_row_is_sent_and_marked() -> None:
    row = queue()
    mailer = FakeMailer()
    report = outbox.deliver_due(mailer, now=NOON)
    row.refresh_from_db()
    assert report.as_dict() == {"sent": 1, "retried": 0, "dead": 0, "skipped": 0}
    assert mailer.sent == [OutboundEmail(RECIPIENT, "We received your job", "Thank you.")]
    assert row.status == EmailOutbox.Status.SENT
    assert row.sent_at == NOON
    assert row.attempts == 1
    assert mailer.closed == 1


def test_row_not_yet_due_is_left_alone() -> None:
    row = queue(next_attempt_at=NOON + timedelta(seconds=1))
    mailer = FakeMailer()
    report = outbox.deliver_due(mailer, now=NOON)
    row.refresh_from_db()
    assert report.sent == 0
    assert mailer.sent == []
    assert row.status == EmailOutbox.Status.PENDING
    assert row.attempts == 0


@pytest.mark.parametrize("status", [EmailOutbox.Status.SENT, EmailOutbox.Status.DEAD])
def test_finished_rows_are_never_sent_again(status: str) -> None:
    queue(status=status)
    mailer = FakeMailer()
    outbox.deliver_due(mailer, now=NOON)
    assert mailer.sent == []


def test_oldest_due_rows_go_first_and_limit_is_respected() -> None:
    queue("k:new", next_attempt_at=NOON - timedelta(minutes=1), subject="new")
    queue("k:old", next_attempt_at=NOON - timedelta(hours=1), subject="old")
    mailer = FakeMailer()
    report = outbox.deliver_due(mailer, now=NOON, limit=1)
    assert report.sent == 1
    assert [message.subject for message in mailer.sent] == ["old"]


def test_limit_must_be_positive() -> None:
    mailer = FakeMailer()
    with pytest.raises(ValueError, match="limit"):
        outbox.deliver_due(mailer, now=NOON, limit=0)


def test_failure_schedules_a_retry_with_backoff() -> None:
    row = queue()
    mailer = FakeMailer()
    mailer.outage = True
    report = outbox.deliver_due(mailer, now=NOON)
    row.refresh_from_db()
    assert report.retried == 1
    assert row.status == EmailOutbox.Status.FAILED
    assert row.attempts == 1
    assert row.next_attempt_at == NOON + timedelta(minutes=10)
    assert "connection refused" in row.last_error


def test_stored_error_never_contains_the_recipient_and_is_bounded() -> None:
    row = queue()

    class Chatty(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            raise TemporaryDeliveryError(f"<{message.to_email}> deferred " + "x" * 2000)

    outbox.deliver_due(Chatty(), now=NOON)
    row.refresh_from_db()
    assert RECIPIENT not in row.last_error
    assert outbox.REDACTED in row.last_error
    assert len(row.last_error) == outbox.MAX_ERROR_LENGTH


def test_one_failing_row_does_not_stop_the_others() -> None:
    bad = queue("k:bad", to_email="gone@example.com", next_attempt_at=NOON - timedelta(hours=2))
    good = queue("k:good")
    mailer = FakeMailer()
    mailer.reject = {"gone@example.com"}
    report = outbox.deliver_due(mailer, now=NOON)
    bad.refresh_from_db()
    good.refresh_from_db()
    assert report.as_dict() == {"sent": 1, "retried": 0, "dead": 1, "skipped": 0}
    assert bad.status == EmailOutbox.Status.DEAD
    assert good.status == EmailOutbox.Status.SENT


def test_outage_then_recovery_delivers_every_message_exactly_once() -> None:
    keys = [f"submission_confirm:{number}" for number in range(5)]
    for key in keys:
        queue(key, subject=key)
    mailer = FakeMailer()

    mailer.outage = True
    moment = NOON
    for wait in (timedelta(minutes=10), timedelta(minutes=30)):
        report = outbox.deliver_due(mailer, now=moment)
        assert report.retried == 5
        # Running again before the backoff has passed attempts nothing.
        assert outbox.deliver_due(mailer, now=moment + wait - timedelta(seconds=1)).retried == 0
        moment += wait
    assert mailer.sent == []

    mailer.outage = False
    report = outbox.deliver_due(mailer, now=moment)
    assert report.sent == 5
    # Later runs find nothing left to do.
    assert outbox.deliver_due(mailer, now=moment + timedelta(days=2)).as_dict() == {
        "sent": 0,
        "retried": 0,
        "dead": 0,
        "skipped": 0,
    }
    assert sorted(message.subject for message in mailer.sent) == keys
    rows = EmailOutbox.objects.all()
    assert {row.status for row in rows} == {EmailOutbox.Status.SENT}
    assert {row.attempts for row in rows} == {3}
    assert {row.last_error for row in rows} == {""}


def test_row_is_dead_after_six_attempts_and_alerts(caplog: pytest.LogCaptureFixture) -> None:
    row = queue()
    mailer = FakeMailer()
    mailer.outage = True
    moment = NOON
    with caplog.at_level(logging.CRITICAL, logger="outbox"):
        for attempt, wait in enumerate(outbox.BACKOFF, start=1):
            assert outbox.deliver_due(mailer, now=moment).retried == 1
            row.refresh_from_db()
            assert row.status == EmailOutbox.Status.FAILED
            assert row.attempts == attempt
            assert row.next_attempt_at == moment + wait
            moment += wait
        assert caplog.records == []
        report = outbox.deliver_due(mailer, now=moment)
    row.refresh_from_db()
    assert report.dead == 1
    assert row.status == EmailOutbox.Status.DEAD
    assert row.attempts == 6
    alerts = [record for record in caplog.records if record.levelno == logging.CRITICAL]
    assert len(alerts) == 1
    assert f"id={row.pk}" in alerts[0].getMessage()
    assert RECIPIENT not in alerts[0].getMessage()
    # Dead is final: nothing retries it, however long we wait.
    mailer.outage = False
    assert outbox.deliver_due(mailer, now=moment + timedelta(days=30)).sent == 0
    assert mailer.sent == []


def test_permanent_rejection_goes_straight_to_dead(caplog: pytest.LogCaptureFixture) -> None:
    row = queue()
    mailer = FakeMailer()
    mailer.reject = {RECIPIENT}
    with caplog.at_level(logging.CRITICAL, logger="outbox"):
        report = outbox.deliver_due(mailer, now=NOON)
    row.refresh_from_db()
    assert report.dead == 1
    assert row.status == EmailOutbox.Status.DEAD
    assert row.attempts == 1
    assert "550" in row.last_error
    assert len(caplog.records) == 1


@pytest.mark.parametrize("address", ["", "not-an-address", "a@b"])
def test_unusable_address_is_dead_without_contacting_the_server(address: str) -> None:
    row = queue(to_email=address)

    class MustNotSend(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            raise AssertionError("the mail server must not be contacted")

    report = outbox.deliver_due(MustNotSend(), now=NOON)
    row.refresh_from_db()
    assert report.dead == 1
    assert row.status == EmailOutbox.Status.DEAD
    assert "recipient" in row.last_error


def test_unexpected_error_propagates_and_leaves_the_row_untouched() -> None:
    row = queue()

    class Broken(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            raise RuntimeError("bug")

    mailer = Broken()
    with pytest.raises(RuntimeError, match="bug"):
        outbox.deliver_due(mailer, now=NOON)
    row.refresh_from_db()
    assert row.status == EmailOutbox.Status.PENDING
    assert row.attempts == 0
    assert mailer.closed == 1


# --- concurrent senders -------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_concurrent_senders_deliver_each_message_once() -> None:
    if connection.vendor != "mysql":
        pytest.skip("row locking needs MySQL")
    total = 12
    for number in range(total):
        queue(f"submission_confirm:{number}", subject=str(number))

    senders = 4
    barrier = threading.Barrier(senders)
    in_send = threading.Event()

    class SlowMailer(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            # Hold the row lock long enough for the other senders to meet it.
            in_send.wait(0.05)
            super().send(message)

    mailer = SlowMailer()
    reports: list[outbox.DeliveryReport] = []
    errors: list[BaseException] = []

    def sender() -> None:
        try:
            barrier.wait(timeout=10)
            reports.append(outbox.deliver_due(mailer, now=NOON))
        except BaseException as exc:  # surfaced below
            errors.append(exc)
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=sender) for _ in range(senders)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert errors == []
    assert len(reports) == senders
    assert sorted(int(message.subject) for message in mailer.sent) == list(range(total))
    # Not asserted: how many rows each sender skipped. A sender that reads the queue
    # after another has committed sees fewer due rows, so that total varies.
    assert sum(report.sent for report in reports) == total
    assert EmailOutbox.objects.filter(status=EmailOutbox.Status.SENT, attempts=1).count() == total


@pytest.mark.django_db(transaction=True)
def test_locked_row_is_skipped_not_waited_for() -> None:
    if connection.vendor != "mysql":
        pytest.skip("row locking needs MySQL")
    row = queue()
    holding = threading.Event()
    release = threading.Event()

    def holder() -> None:
        try:
            with transaction.atomic():
                EmailOutbox.objects.select_for_update().get(pk=row.pk)
                holding.set()
                release.wait(timeout=30)
        finally:
            connection.close()

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert holding.wait(timeout=10)
        mailer = FakeMailer()
        report = outbox.deliver_due(mailer, now=NOON)
        assert report.as_dict() == {"sent": 0, "retried": 0, "dead": 0, "skipped": 1}
        assert mailer.sent == []
    finally:
        release.set()
        thread.join(timeout=30)


# --- SMTP mailer --------------------------------------------------------------------


def test_smtp_mailer_sends_through_the_configured_backend(settings: Any) -> None:
    settings.DEFAULT_FROM_EMAIL = "NDC Jobs <jobs@example.org>"
    mailer = SmtpMailer()
    mailer.send(OutboundEmail(RECIPIENT, "Subject", "Body"))
    mailer.close()
    mailer.close()  # safe twice
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == [RECIPIENT]
    assert message.subject == "Subject"
    assert message.body == "Body"
    assert message.from_email == "NDC Jobs <jobs@example.org>"


class RaisingConnection:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.closed = 0

    def send_messages(self, messages: list[Any]) -> int:
        raise self.error

    def close(self) -> None:
        self.closed += 1


def mailer_raising(monkeypatch: pytest.MonkeyPatch, error: Exception) -> SmtpMailer:
    fake = RaisingConnection(error)
    monkeypatch.setattr(outbox, "get_connection", lambda **kwargs: fake)
    return SmtpMailer()


@pytest.mark.parametrize(
    "error",
    [
        smtplib.SMTPServerDisconnected("gone"),
        smtplib.SMTPAuthenticationError(535, b"bad credentials"),
        smtplib.SMTPSenderRefused(554, b"sender not verified", "jobs@example.org"),
        smtplib.SMTPDataError(454, b"throttled"),
        smtplib.SMTPRecipientsRefused({RECIPIENT: (450, b"mailbox busy")}),
        TimeoutError("timed out"),
        ConnectionRefusedError("refused"),
    ],
)
def test_smtp_mailer_treats_server_and_account_problems_as_temporary(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    mailer = mailer_raising(monkeypatch, error)
    with pytest.raises(TemporaryDeliveryError):
        mailer.send(OutboundEmail(RECIPIENT, "Subject", "Body"))


def test_smtp_mailer_treats_a_refused_recipient_as_permanent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = smtplib.SMTPRecipientsRefused({RECIPIENT: (550, b"no such user")})
    mailer = mailer_raising(monkeypatch, error)
    with pytest.raises(PermanentDeliveryError, match="550"):
        mailer.send(OutboundEmail(RECIPIENT, "Subject", "Body"))


def test_smtp_mailer_refuses_header_injection_permanently() -> None:
    mailer = SmtpMailer()
    with pytest.raises(PermanentDeliveryError):
        mailer.send(OutboundEmail(RECIPIENT, "Subject\nBcc: victim@example.com", "Body"))
    assert mail.outbox == []


def test_smtp_outage_through_the_real_mailer_keeps_the_row(monkeypatch: pytest.MonkeyPatch) -> None:
    row = queue()
    mailer = mailer_raising(monkeypatch, smtplib.SMTPServerDisconnected("gone"))
    report = outbox.deliver_due(mailer, now=NOON)
    row.refresh_from_db()
    assert report.retried == 1
    assert row.status == EmailOutbox.Status.FAILED


# --- command ------------------------------------------------------------------------


def use_mailer(monkeypatch: pytest.MonkeyPatch, mailer: FakeMailer) -> None:
    monkeypatch.setattr(send_outbox.Command, "make_mailer", lambda self: mailer)


def test_command_sends_due_mail(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    row = queue(next_attempt_at=datetime(2020, 1, 1, tzinfo=UTC))
    mailer = FakeMailer()
    use_mailer(monkeypatch, mailer)
    call_command("send_outbox")
    row.refresh_from_db()
    assert row.status == EmailOutbox.Status.SENT
    assert "sent=1 retried=0 dead=0 skipped=0" in capsys.readouterr().out


def test_command_honours_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(3):
        queue(f"k:{number}", next_attempt_at=datetime(2020, 1, 1, tzinfo=UTC))
    mailer = FakeMailer()
    use_mailer(monkeypatch, mailer)
    call_command("send_outbox", "--limit", "2")
    assert len(mailer.sent) == 2


def test_command_survives_an_outage_with_a_zero_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    queue(next_attempt_at=datetime(2020, 1, 1, tzinfo=UTC))
    mailer = FakeMailer()
    mailer.outage = True
    use_mailer(monkeypatch, mailer)
    call_command("send_outbox")  # a retry is normal operation, not a failed run
    assert EmailOutbox.objects.get().status == EmailOutbox.Status.FAILED


def test_command_fails_the_run_when_a_message_goes_dead(monkeypatch: pytest.MonkeyPatch) -> None:
    dead = queue("k:dead", next_attempt_at=datetime(2020, 1, 1, tzinfo=UTC))
    fine = queue(
        "k:fine", to_email="ok@example.com", next_attempt_at=datetime(2020, 1, 2, tzinfo=UTC)
    )
    mailer = FakeMailer()
    mailer.reject = {RECIPIENT}
    use_mailer(monkeypatch, mailer)
    pings: list[str] = []
    monkeypatch.setattr(
        "apps.common.monitored.heartbeat.ping", lambda env, suffix="": pings.append(suffix)
    )
    with pytest.raises(SystemExit) as exit_info:
        call_command("send_outbox")
    assert exit_info.value.code == 1
    assert pings == ["/start", "/fail"]
    dead.refresh_from_db()
    fine.refresh_from_db()
    assert dead.status == EmailOutbox.Status.DEAD
    # The rest of the batch was still delivered and committed.
    assert fine.status == EmailOutbox.Status.SENT


def test_command_uses_the_smtp_mailer_and_its_own_heartbeat() -> None:
    command = send_outbox.Command()
    assert isinstance(command.make_mailer(), SmtpMailer)
    assert command.heartbeat_env == "HC_URL_SEND_OUTBOX"


# --- review follow-ups ------------------------------------------------------------------


def test_a_malformed_sender_setting_is_retried_not_dead_lettered(settings: Any) -> None:
    settings.DEFAULT_FROM_EMAIL = "NDC Jobs <jobs@example.org>\nBcc: x@example.com"
    row = queue()
    with pytest.raises(TemporaryDeliveryError, match="cannot build the message"):
        SmtpMailer().send(OutboundEmail(RECIPIENT, "Subject", "Body"))

    report = outbox.deliver_due(SmtpMailer(), now=NOON)

    row.refresh_from_db()
    assert report.as_dict() == {"sent": 0, "retried": 1, "dead": 0, "skipped": 0}
    assert row.status == EmailOutbox.Status.FAILED  # fixed by a deploy, then sent
    assert mail.outbox == []


def test_a_retry_is_timed_from_the_failure_not_from_the_start_of_the_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = queue("k:1", next_attempt_at=NOON - timedelta(hours=2))
    second = queue("k:2", next_attempt_at=NOON - timedelta(hours=1))
    clock = {"now": NOON}
    monkeypatch.setattr("django.utils.timezone.now", lambda: clock["now"])

    class SlowOutage(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            clock["now"] += timedelta(minutes=15)  # each attempt times out slowly
            raise TemporaryDeliveryError("timed out")

    outbox.deliver_due(SlowOutage())

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.next_attempt_at == NOON + timedelta(minutes=15 + 10)
    assert second.next_attempt_at == NOON + timedelta(minutes=30 + 10)
    # Measured from the batch start, the second would be due at 12:10, before the
    # batch has even finished at 12:30.
    assert second.next_attempt_at > clock["now"]


def test_sent_at_is_the_time_the_message_went_not_the_batch_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = queue()
    clock = {"now": NOON}
    monkeypatch.setattr("django.utils.timezone.now", lambda: clock["now"])

    class Slow(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            clock["now"] += timedelta(minutes=3)
            super().send(message)

    outbox.deliver_due(Slow())
    row.refresh_from_db()
    assert row.sent_at == NOON + timedelta(minutes=3)


@pytest.mark.parametrize(
    "echoed",
    [
        "jefe@xn--bcher-kva.example",  # the IDNA form a mail server works with
        "JEFE@BÜCHER.example",
        "jefe@bücher.example",
    ],
)
def test_the_recipient_is_redacted_in_the_form_the_server_echoes(echoed: str) -> None:
    row = queue(to_email="jefe@bücher.example")

    class Echo(FakeMailer):
        def send(self, message: OutboundEmail) -> None:
            raise TemporaryDeliveryError(f"450 <{echoed}> mailbox busy")

    outbox.deliver_due(Echo(), now=NOON)
    row.refresh_from_db()
    assert row.status == EmailOutbox.Status.FAILED
    assert row.last_error == f"450 <{outbox.REDACTED}> mailbox busy"


def test_the_dead_letter_error_carries_the_batch_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    queue("k:dead", next_attempt_at=datetime(2020, 1, 1, tzinfo=UTC))
    queue("k:fine", to_email="ok@example.com", next_attempt_at=datetime(2020, 1, 2, tzinfo=UTC))
    mailer = FakeMailer()
    mailer.reject = {RECIPIENT}
    use_mailer(monkeypatch, mailer)
    command = send_outbox.Command()
    # A failed run logs no details, so the message is where the counts survive.
    with pytest.raises(
        send_outbox.DeadLettersError, match=r"1 .*dead \(sent=1 retried=0 skipped=0\)"
    ):
        command.run(limit=50)
