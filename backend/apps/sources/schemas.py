"""Source configuration schema: one YAML file per source.

The schema mirrors the ``catalog.Source`` row for the fields that describe *how*
to fetch and map a source, and keeps the runtime/health fields (``health``,
``last_success_at``, ``robots_checked_at``, ``robots_result``) out of the YAML
because the loader must never overwrite them.

YAML files live in ``backend/sources/<slug>.yml`` and are loaded by the
``sync_sources`` management command (see ``apps.sources.management``).
Every file is validated against this Pydantic model; an invalid file fails
loudly at load time and in CI before any fetch happens.

System Design v2.1 section 5, Task Plan v3.1 L7 (issue #533).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, HttpUrl, field_validator, model_validator

# Mirror of ``catalog.Source.Kind`` / ``catalog.Source.Runner``. Keeping the
# Literal here lets this module be imported and unit-tested without Django.
KIND_CHOICES: tuple[str, ...] = (
    "api_json",
    "rss",
    "greenhouse",
    "lever",
    "ashby",
    "jsonld",
    "html_selectors",
    "playwright",
)
RUNNER_CHOICES: tuple[str, ...] = ("cpanel", "actions")

_KIND = Literal[KIND_CHOICES]  # type: ignore[valid-type]
_RUNNER = Literal[RUNNER_CHOICES]  # type: ignore[valid-type]

_SLUG_RE = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class AffiliateSettings(BaseModel):
    """Affiliate settings for a source (optional)."""

    url: HttpUrl


# Default anomaly-circuit-breaker thresholds (issue #539, L08D).
# Single shared source of truth: SourceConfig uses these as field defaults and
# sync_source imports them for fallbacks, so there is one authoritative
# definition of the advertised defaults.
DEFAULT_ANOMALY_COUNT_DROP_THRESHOLD = 0.60
DEFAULT_ANOMALY_REJECT_RATIO_THRESHOLD = 0.20
DEFAULT_ANOMALY_MASS_EXPIRY_THRESHOLD = 0.30
DEFAULT_ANOMALY_COUNT_BASELINE_RUNS = 5
DEFAULT_ANOMALY_COUNT_MIN_MEDIAN_JOBS = 10
DEFAULT_ANOMALY_SMALL_SOURCE_MAX_POSTINGS = 10


class SourceConfig(BaseModel):
    """One source's configuration, as stored in ``backend/sources/<slug>.yml``."""

    slug: str
    name: str
    kind: _KIND
    runner: _RUNNER = "cpanel"
    schedule: str
    daily_fetch_limit: int = 24
    freshness_limit_hours: int = 7
    urls: list[HttpUrl]
    response_key: str | None = None
    field_map: dict[str, str] = {}
    complete_snapshot: bool = True
    attribution: str | None = None
    affiliate_url: HttpUrl | None = None
    # Opt-in disclosure flag. Presence of affiliate_url alone does not prove
    # that a source's outbound posting links are monetised.
    affiliate: bool = False
    terms_url: HttpUrl | None = None
    robots_result: str | None = None

    # --- anomaly circuit breaker (issue #539, L08D) -----------------------
    # Per-source tunable thresholds. Values fall back to the module-level
    # DEFAULT_ANOMALY_* constants above when a source row predates its YAML
    # config or a field is omitted.
    anomaly_count_drop_threshold: float = DEFAULT_ANOMALY_COUNT_DROP_THRESHOLD
    anomaly_reject_ratio_threshold: float = DEFAULT_ANOMALY_REJECT_RATIO_THRESHOLD
    anomaly_mass_expiry_threshold: float = DEFAULT_ANOMALY_MASS_EXPIRY_THRESHOLD
    anomaly_count_baseline_runs: int = DEFAULT_ANOMALY_COUNT_BASELINE_RUNS
    anomaly_count_min_median_jobs: int = DEFAULT_ANOMALY_COUNT_MIN_MEDIAN_JOBS
    anomaly_small_source_max_postings: int = DEFAULT_ANOMALY_SMALL_SOURCE_MAX_POSTINGS

    @field_validator("slug")
    @classmethod
    def _validate_slug(cls, value: str) -> str:
        import re

        if not re.fullmatch(_SLUG_RE, value):
            raise ValueError(
                f"slug must be lowercase alphanumeric with single hyphens, got {value!r}"
            )
        return value

    @field_validator("schedule")
    @classmethod
    def _validate_schedule(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("schedule must be a non-empty cron expression")
        return value.strip()

    @field_validator("urls")
    @classmethod
    def _validate_urls(cls, value: list[HttpUrl]) -> list[HttpUrl]:
        if not value:
            raise ValueError("urls must contain at least one URL")
        return value

    @field_validator("daily_fetch_limit", "freshness_limit_hours")
    @classmethod
    def _validate_non_negative(cls, value: int, info: Any) -> int:
        if value < 0:
            field_name = getattr(info, "field_name", "field")
            raise ValueError(f"{field_name} must be >= 0, got {value}")
        return value

    @field_validator(
        "anomaly_count_drop_threshold",
        "anomaly_reject_ratio_threshold",
        "anomaly_mass_expiry_threshold",
    )
    @classmethod
    def _validate_anomaly_ratio(cls, value: float) -> float:
        if not 0 < value <= 1:
            raise ValueError("anomaly ratio threshold must be in (0, 1]")
        return value

    @field_validator(
        "anomaly_count_baseline_runs",
        "anomaly_count_min_median_jobs",
        "anomaly_small_source_max_postings",
    )
    @classmethod
    def _validate_anomaly_count(cls, value: int) -> int:
        if value < 1:
            raise ValueError("anomaly count threshold must be >= 1")
        return value

    @model_validator(mode="after")
    def _require_response_key_for_api_json(self) -> SourceConfig:
        if self.kind == "api_json" and not self.response_key:
            raise ValueError("response_key is required when kind is 'api_json'")
        return self

    def model_dump_for_source(self) -> dict[str, Any]:
        """Return the subset of fields synced onto the ``Source`` row.

        Explicitly excludes runtime/health fields that the loader must never
        overwrite (``health``, ``last_success_at``, ``robots_checked_at``,
        ``robots_result``) and fields that have no DB column (``schedule``,
        ``field_map``, ``affiliate_url``). The explicit ``affiliate`` opt-in is
        persisted as ``is_affiliate``.
        """
        return {
            "name": self.name,
            "kind": self.kind,
            "runner": self.runner,
            "complete_snapshot": self.complete_snapshot,
            "daily_fetch_limit": self.daily_fetch_limit,
            "freshness_limit_hours": self.freshness_limit_hours,
            "is_affiliate": self.affiliate,
            "attribution": self.attribution or "",
            "terms_url": str(self.terms_url) if self.terms_url else "",
        }
