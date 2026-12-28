"""``sync_sources``: load ``backend/sources/<slug>.yml`` into the ``Source`` table.

Adding a source needs only a YAML file: this command reads every
``backend/sources/*.yml``, validates it against
:class:`apps.sources.schemas.SourceConfig`, and upserts the matching
``catalog.Source`` row. Runtime/health fields (``health``,
``last_success_at``, ``robots_checked_at``, ``robots_result``) are never
overwritten by a normal run.

Usage::

    python manage.py sync_sources          # validate + upsert all sources
    python manage.py sync_sources --check  # CI dry-run: validate only, no writes
    python manage.py sync_sources --record-robots  # also record robots.txt checks

System Design v2.1 section 5, Task Plan v3.1 L7 (issue #533).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils import timezone
from pydantic import HttpUrl

from apps.catalog.models import Source
from apps.common.netsafe import FetchError, safe_fetch
from apps.sources.schemas import SourceConfig

DEFAULT_SOURCES_DIR_NAME = "sources"


class Command(BaseCommand):
    help = "Sync backend/sources/*.yml into the catalog.Source table (L07A)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--check",
            action="store_true",
            help="Dry-run for CI: validate every file and report, but write nothing.",
        )
        parser.add_argument(
            "--record-robots",
            action="store_true",
            help="After syncing, fetch each source's robots.txt and record the "
            "result and check time on the Source row (health fields only).",
        )
        parser.add_argument(
            "--sources-dir",
            default="",
            help="Directory containing source YAML files (default: <BASE_DIR>/sources).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        check: bool = options["check"]
        record_robots: bool = options["record_robots"]
        sources_dir: str = options["sources_dir"] or ""
        base = Path(sources_dir) if sources_dir else None
        sources_dir_path = base if base and base.is_dir() else None
        if sources_dir_path is None:
            from config.bootstrap import BASE_DIR

            sources_dir_path = BASE_DIR / DEFAULT_SOURCES_DIR_NAME

        yaml_files = sorted(p for p in sources_dir_path.glob("*.yml") if p.is_file()) + sorted(
            p for p in sources_dir_path.glob("*.yaml") if p.is_file()
        )

        if not yaml_files:
            self.stdout.write(
                self.style.WARNING(f"No source YAML files found in {sources_dir_path}")
            )
            return

        configs: list[tuple[Path, SourceConfig]] = []
        errors: list[str] = []
        seen_slugs: dict[str, Path] = {}

        for path in yaml_files:
            try:
                raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"{path.name}: cannot read file: {exc}")
                continue
            except yaml.YAMLError as exc:
                errors.append(f"{path.name}: invalid YAML: {exc}")
                continue
            if not isinstance(raw, dict):
                errors.append(f"{path.name}: top level must be a mapping, got {type(raw).__name__}")
                continue
            try:
                config = SourceConfig.model_validate(raw)
            except Exception as exc:  # pydantic.ValidationError and friends
                errors.append(f"{path.name}: {exc}")
                continue
            if config.slug in seen_slugs:
                errors.append(
                    f"duplicate slug {config.slug!r}: "
                    f"{path.name} and {seen_slugs[config.slug].name}"
                )
                continue
            seen_slugs[config.slug] = path
            configs.append((path, config))

        if errors:
            for err in errors:
                self.stderr.write(self.style.ERROR(err))
            raise CommandError(f"{len(errors)} source config error(s); no writes performed.")

        if check:
            self.stdout.write(
                self.style.SUCCESS(
                    f"{len(configs)} source config(s) valid, dry-run complete (no writes)."
                )
            )
            return

        synced = 0
        # Wrap the upserts in a single transaction so a database failure partway
        # through cannot leave some sources committed while others are not.
        # Per-source status lines are buffered and written only after the
        # transaction commits successfully, so a rollback never leaves output
        # claiming rows were created when they were not.
        messages: list[str] = []
        with transaction.atomic():
            for _path, config in configs:
                defaults = config.model_dump_for_source()
                _, created = Source.objects.update_or_create(
                    slug=config.slug,
                    defaults=defaults,
                )
                synced += 1
                verb = "created" if created else "updated"
                messages.append(
                    f"source {config.slug}: {verb} "
                    f"(kind={config.kind}, runner={config.runner}, "
                    f"limit={config.daily_fetch_limit}/day)"
                )
        for message in messages:
            self.stdout.write(message)

        if record_robots:
            self._record_robots(configs)

        self.stdout.write(self.style.SUCCESS(f"synced {synced} source(s) from {sources_dir_path}"))

    # --- robots.txt recording -------------------------------------------

    def _record_robots(self, configs: list[tuple[Path, SourceConfig]]) -> None:
        """Fetch each source's robots.txt and record the check on its row.

        Never fails the command: a network problem is recorded as an error
        string so the source row still reflects that a check was attempted.
        """
        now = timezone.now()
        for _path, config in configs:
            source = Source.objects.filter(slug=config.slug).first()
            if source is None:
                continue
            result = self._check_robots(config.urls[0])
            source.robots_checked_at = now
            source.robots_result = result
            source.save(update_fields=["robots_checked_at", "robots_result"])
            self.stdout.write(f"robots {config.slug}: {result}")

    @staticmethod
    def _check_robots(url: HttpUrl) -> str:
        """Fetch ``url``'s robots.txt via :func:`netsafe.safe_fetch`.

        Returns ``allowed``, ``disallowed``, ``not found (N)`` or an error
        string. Never raises: :class:`FetchError` is caught and reported.
        """
        parsed = urlparse(str(url))
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        try:
            result = safe_fetch(robots_url)
        except FetchError as exc:
            return f"error: {exc}"
        if result.status >= 400:
            return f"not found ({result.status})"
        body = result.body.decode("utf-8", errors="replace") or ""
        path = parsed.path or "/"
        disallowed = any(
            line.strip().lower().startswith("disallow:")
            and path.startswith(line.strip().split(":", 1)[1].strip() or "/")
            for line in body.splitlines()
        )
        return "disallowed" if disallowed else "allowed"
