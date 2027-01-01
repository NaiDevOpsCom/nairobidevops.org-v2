"""Tests for the source-configuration schema and ``sync_sources`` command (issue #533, L07A)."""

from __future__ import annotations

import importlib
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from django.apps import apps as django_apps
from django.core.management import call_command
from django.core.management.base import CommandError
from pydantic import ValidationError

from apps.catalog.models import Source
from apps.common.netsafe import FetchResult
from apps.sources.schemas import SourceConfig
from config.bootstrap import BASE_DIR

VALID_CONFIG = {
    "slug": "remotive",
    "name": "Remotive",
    "kind": "api_json",
    "runner": "cpanel",
    "schedule": "0 8 * * *",
    "daily_fetch_limit": 4,
    "freshness_limit_hours": 9,
    "urls": ["https://remotive.com/api/remote-jobs"],
    "response_key": "jobs",
    "complete_snapshot": True,
    "attribution": "via Remotive",
}

RSS_CONFIG = {
    "slug": "weworkremotely",
    "name": "We Work Remotely",
    "kind": "rss",
    "runner": "cpanel",
    "schedule": "0 6 * * *",
    "urls": ["https://weworkremotely.com/remote-jobs.rss"],
    "complete_snapshot": False,
}


# ── Schema validation (no database) ───────────────────────────────────────


def test_valid_config_loads() -> None:
    config = SourceConfig.model_validate(VALID_CONFIG)
    assert config.slug == "remotive"
    assert config.kind == "api_json"
    assert config.response_key == "jobs"


def test_rss_config_requires_no_response_key() -> None:
    config = SourceConfig.model_validate(RSS_CONFIG)
    assert config.kind == "rss"
    assert config.complete_snapshot is False


def test_unknown_kind_rejected() -> None:
    bad = dict(VALID_CONFIG, kind="not_a_kind")
    with pytest.raises(ValidationError):
        SourceConfig.model_validate(bad)


def test_missing_required_field_rejected() -> None:
    bad = {k: v for k, v in VALID_CONFIG.items() if k != "urls"}
    with pytest.raises(ValidationError):
        SourceConfig.model_validate(bad)


def test_api_json_without_response_key_rejected() -> None:
    bad = {k: v for k, v in VALID_CONFIG.items() if k != "response_key"}
    with pytest.raises(ValidationError):
        SourceConfig.model_validate(bad)


def test_empty_urls_rejected() -> None:
    bad = dict(VALID_CONFIG, urls=[])
    with pytest.raises(ValidationError):
        SourceConfig.model_validate(bad)


def test_affiliate_flag_requires_explicit_opt_in() -> None:
    with_url = SourceConfig.model_validate(
        {**VALID_CONFIG, "affiliate_url": "https://remotive.com/"}
    )
    assert with_url.model_dump_for_source()["is_affiliate"] is False
    opted_in = SourceConfig.model_validate({**VALID_CONFIG, "affiliate": True})
    assert opted_in.model_dump_for_source()["is_affiliate"] is True


def test_shipped_remotive_config_opts_into_affiliate_flag() -> None:
    raw = yaml.safe_load((BASE_DIR / "sources" / "remotive.yml").read_text(encoding="utf-8"))
    assert SourceConfig.model_validate(raw).affiliate is True


def test_duplicate_slug_detected_across_files(tmp_path: Path) -> None:
    (tmp_path / "a.yml").write_text(
        yaml.safe_dump({**VALID_CONFIG, "slug": "shared"}), encoding="utf-8"
    )
    (tmp_path / "b.yml").write_text(
        yaml.safe_dump({**VALID_CONFIG, "slug": "shared"}), encoding="utf-8"
    )
    configs = []
    seen: dict[str, Path] = {}
    errors: list[str] = []
    for path in sorted(tmp_path.glob("*.yml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        config = SourceConfig.model_validate(raw)
        if config.slug in seen:
            errors.append(
                f"duplicate slug {config.slug!r}: {path.name} and {seen[config.slug].name}"
            )
            continue
        seen[config.slug] = path
        configs.append(config)
    assert len(configs) == 1
    assert any("duplicate slug" in e for e in errors)


# ── sync_sources command (database) ───────────────────────────────────────


def _write_sources(tmp_path: Path, files: dict[str, dict[str, object]]) -> Path:
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    for name, data in files.items():
        (sources_dir / name).write_text(yaml.safe_dump(data), encoding="utf-8")
    return sources_dir


@pytest.mark.django_db
class TestSyncSourcesCommand:
    def test_sync_sources_creates_source_rows(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(tmp_path, {"remotive.yml": VALID_CONFIG})
        call_command("sync_sources", "--sources-dir", str(sources_dir))

        source = Source.objects.get(slug="remotive")
        assert source.name == "Remotive"
        assert source.kind == "api_json"
        assert source.runner == "cpanel"
        assert source.daily_fetch_limit == 4
        assert source.freshness_limit_hours == 9
        assert source.complete_snapshot is True
        assert source.attribution == "via Remotive"
        assert source.is_affiliate is False

    def test_sync_sources_persists_affiliate_opt_in(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(
            tmp_path,
            {"remotive.yml": {**VALID_CONFIG, "affiliate": True}},
        )
        call_command("sync_sources", "--sources-dir", str(sources_dir))
        assert Source.objects.get(slug="remotive").is_affiliate is True

    def test_affiliate_migration_backfills_known_sources(self) -> None:
        migration = importlib.import_module("apps.catalog.migrations.0005_source_affiliate")
        remotive = Source.objects.create(
            slug="remotive", name="Remotive", kind=Source.Kind.API_JSON
        )
        other = Source.objects.create(
            slug="weworkremotely", name="We Work Remotely", kind=Source.Kind.RSS
        )

        migration.mark_known_affiliate_sources(django_apps, None)
        remotive.refresh_from_db()
        other.refresh_from_db()
        assert remotive.is_affiliate is True
        assert other.is_affiliate is False

        migration.unmark_known_affiliate_sources(django_apps, None)
        remotive.refresh_from_db()
        assert remotive.is_affiliate is False

    def test_sync_sources_updates_without_duplicating(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(tmp_path, {"remotive.yml": VALID_CONFIG})
        call_command("sync_sources", "--sources-dir", str(sources_dir))
        call_command("sync_sources", "--sources-dir", str(sources_dir))
        assert Source.objects.filter(slug="remotive").count() == 1

    def test_sync_sources_never_overwrites_health_fields(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(tmp_path, {"remotive.yml": VALID_CONFIG})
        Source.objects.create(
            slug="remotive",
            name="Old Name",
            kind="api_json",
            runner="actions",
            health="degraded",
            last_success_at="2026-01-01T00:00:00Z",
            robots_checked_at="2026-01-01T00:00:00Z",
            robots_result="disallowed",
        )
        call_command("sync_sources", "--sources-dir", str(sources_dir))

        source = Source.objects.get(slug="remotive")
        # Config fields updated...
        assert source.name == "Remotive"
        assert source.daily_fetch_limit == 4
        # ...but health/runtime fields untouched
        assert source.health == "degraded"
        assert str(source.last_success_at) == "2026-01-01 00:00:00+00:00"
        assert str(source.robots_checked_at) == "2026-01-01 00:00:00+00:00"
        assert source.robots_result == "disallowed"

    def test_sync_sources_check_does_not_write(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(tmp_path, {"remotive.yml": VALID_CONFIG})
        assert Source.objects.count() == 0
        call_command("sync_sources", "--check", "--sources-dir", str(sources_dir))
        assert Source.objects.count() == 0

    def test_sync_sources_invalid_yaml_rejected(self, tmp_path: Path) -> None:
        bad = tmp_path / "sources" / "broken.yml"
        bad.parent.mkdir()
        bad.write_text("slug: [not valid yaml: ", encoding="utf-8")
        with pytest.raises(CommandError):
            call_command("sync_sources", "--sources-dir", str(tmp_path / "sources"))

    def test_sync_sources_unknown_kind_rejected(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(
            tmp_path,
            {"bad.yml": dict(VALID_CONFIG, kind="not_a_kind")},
        )
        with pytest.raises(CommandError):
            call_command("sync_sources", "--sources-dir", str(sources_dir))

    def test_sync_sources_duplicate_slug_rejected(self, tmp_path: Path) -> None:
        sources_dir = _write_sources(
            tmp_path,
            {
                "a.yml": {**VALID_CONFIG, "slug": "shared"},
                "b.yml": {**VALID_CONFIG, "slug": "shared"},
            },
        )
        with pytest.raises(CommandError):
            call_command("sync_sources", "--sources-dir", str(sources_dir))

    @patch("apps.sources.management.commands.sync_sources.safe_fetch")
    def test_sync_sources_record_robots(self, mock_safe_fetch: Mock, tmp_path: Path) -> None:
        sources_dir = _write_sources(tmp_path, {"remotive.yml": VALID_CONFIG})
        call_command("sync_sources", "--sources-dir", str(sources_dir))

        mock_safe_fetch.return_value = FetchResult(
            url="https://remotive.com/robots.txt",
            status=200,
            headers={},
            body=b"User-agent: *\nDisallow: /api\n",
            redirects=0,
        )

        call_command("sync_sources", "--record-robots", "--sources-dir", str(sources_dir))

        source = Source.objects.get(slug="remotive")
        assert source.robots_checked_at is not None
        assert source.robots_result == "disallowed"
