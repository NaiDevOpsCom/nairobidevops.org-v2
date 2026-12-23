"""Deliver queued email with backoff. Cron: every 10 minutes (Task Plan L14C).

python manage.py send_outbox [--limit 50]
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import CommandParser

from apps.common.monitored import MonitoredCommand
from apps.notify import outbox


class DeadLettersError(RuntimeError):
    """At least one message went dead in this run and needs a person."""


class Command(MonitoredCommand):
    help = "Send due rows from the email outbox, retrying failures with backoff."
    heartbeat_env = "HC_URL_SEND_OUTBOX"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--limit",
            type=int,
            default=outbox.DEFAULT_BATCH,
            help="Most rows to attempt in one run (default: %(default)s).",
        )

    def make_mailer(self) -> outbox.Mailer:
        return outbox.SmtpMailer()

    def run(self, *args: Any, **options: Any) -> dict[str, Any]:
        report = outbox.deliver_due(self.make_mailer(), limit=options["limit"])
        self.stdout.write(
            f"sent={report.sent} retried={report.retried} "
            f"dead={report.dead} skipped={report.skipped}"
        )
        if report.dead:
            # Every row was still processed. Failing the run is the alert: the
            # dead-man check gets /fail and cron mails the non-zero exit.
            # The counts go in the message because a failed run logs no details.
            raise DeadLettersError(
                f"{report.dead} outbox message(s) went dead "
                f"(sent={report.sent} retried={report.retried} skipped={report.skipped})"
            )
        return report.as_dict()
