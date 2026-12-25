"""Export the first unique titles with their classification for hand review.

PRD FR-K6 and Task Plan L05B: the first 100 labelled real jobs are hand-reviewed
and become the golden test set. Run this after the first live Remotive and We
Work Remotely syncs::

    python manage.py export_classification_sample --output /tmp/review.csv

The CSV has both the ``stored`` role/track (what the job was ingested with) and
the ``classifier_*`` columns (what ``classify_role`` returns *now*, including the
rule that fired). Differences show drift after rule changes. Fill in
``reviewed_role`` and ``notes`` by hand, then add every title with its reviewed
label to ``tests/golden_titles.py`` BEFORE changing any classifier rule.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db.models import Min, Prefetch

from apps.catalog.models import Job, Posting
from apps.ingest.classify import ROLE_RULES, UNCATEGORISED, classify_role, normalize_title

DEFAULT_SOURCES = ("remotive", "weworkremotely")
VALID_REVIEWED_ROLES = frozenset({UNCATEGORISED, *(role for _, _, role, _ in ROLE_RULES)})

# Characters that make a spreadsheet app treat a cell as a formula (OWASP
# formula-injection set). Prefixing the cell with a tab forces text
# interpretation without changing the visible value.
_FORMULA_PREFIXES = frozenset("=+@-\t\r\n")


def _sanitize_cell(value: str) -> str:
    """Neutralize spreadsheet formula-injection in an exported cell."""
    if isinstance(value, str) and value[:1] in _FORMULA_PREFIXES:
        return "\t" + value
    return value


FIELDNAMES = (
    "job_id",
    "title",
    "company_name",
    "sources",
    "created_at",
    "stored_role_type",
    "stored_track",
    "classifier_role_type",
    "classifier_track",
    "classifier_rule",
    "reviewed_role",
    "notes",
)


def sample_rows(
    jobs_with_sources: Iterable[tuple[Job, list[str]]], limit: int
) -> list[dict[str, str]]:
    """Build review rows, keeping the first ``limit`` unique normalized titles."""
    if limit < 1:
        return []
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for job, sources in jobs_with_sources:
        key = normalize_title(job.title)
        if not key or key in seen:
            continue
        seen.add(key)
        result = classify_role(job.title)
        rows.append(
            {
                "job_id": str(job.pk or ""),
                "title": job.title,
                "company_name": job.company_name,
                "sources": ",".join(sources),
                "created_at": job.created_at.isoformat() if job.created_at else "",
                "stored_role_type": job.role_type,
                "stored_track": job.track or "",
                "classifier_role_type": result.role_type,
                "classifier_track": result.track.value if result.track else "",
                "classifier_rule": result.rule,
                "reviewed_role": "",
                "notes": "",
            }
        )
        if len(rows) >= limit:
            break
    return rows


def rows_to_csv(rows: list[dict[str, str]]) -> str:
    """Serialize review rows to CSV with LF line endings."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _sanitize_cell(value) for key, value in row.items()})
    return buffer.getvalue()


def reviewed_titles_from_csv(csv_text: str) -> list[tuple[str, str]]:
    """Extract ``(title, reviewed_role)`` golden pairs from a completed review CSV.

    Rows without a ``reviewed_role`` are ignored; an unrecognised role raises
    ``ValueError`` so a typo can never enter ``tests/golden_titles.py``.
    """
    pairs: list[tuple[str, str]] = []
    # Spreadsheet tools often save UTF-8 with a leading BOM; strip it so the
    # first column is parsed correctly.
    if csv_text.startswith("\ufeff"):
        csv_text = csv_text[1:]
    for row in csv.DictReader(io.StringIO(csv_text)):
        title = (row.get("title") or "").strip().lstrip("\t")
        label = (row.get("reviewed_role") or "").strip()
        if not label:
            continue
        if not title:
            raise ValueError("Reviewed row has no title")
        if label not in VALID_REVIEWED_ROLES:
            raise ValueError(f"{title!r} has an unknown reviewed role {label!r}")
        pairs.append((title, label))
    return pairs


class Command(BaseCommand):
    help = "Export the first unique job titles and their classification for review (L05B)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--limit",
            type=int,
            default=100,
            help="Number of unique titles to export (default: 100).",
        )
        parser.add_argument(
            "--output",
            default="",
            help="Write CSV to this path instead of stdout.",
        )
        parser.add_argument(
            "--source",
            action="append",
            dest="sources",
            default=[],
            help="Source slug to include; repeatable (default: remotive, weworkremotely).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        limit: int = options["limit"]
        if limit < 1:
            raise CommandError("--limit must be a positive integer")
        sources: list[str] = options["sources"] or list(DEFAULT_SOURCES)
        source_set = set(sources)

        postings = Prefetch("postings", queryset=Posting.objects.select_related("source"))
        queryset = (
            Job.objects.filter(postings__source__slug__in=sources)
            .annotate(first_seen=Min("postings__first_seen_at"))
            .order_by("first_seen", "id")
            .prefetch_related(postings)
        )

        def jobs_with_sources() -> Iterable[tuple[Job, list[str]]]:
            # Iterate the ordered queryset in bounded batches so we never materialise
            # the whole table; sample_rows stops consuming once ``limit`` unique titles
            # are collected.
            for job in queryset.iterator(chunk_size=100):
                yield (
                    job,
                    sorted(
                        {
                            posting.source.slug
                            for posting in job.postings.all()
                            if posting.source.slug in source_set
                        }
                    ),
                )

        rows = sample_rows(jobs_with_sources(), limit)
        text = rows_to_csv(rows)
        output: str = options["output"]
        if output:
            Path(output).write_text(text, encoding="utf-8")
        else:
            self.stdout.write(text, ending="")
        self.stderr.write(f"Exported {len(rows)} unique titles")
