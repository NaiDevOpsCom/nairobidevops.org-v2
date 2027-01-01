"""Validation and normalisation for the public jobs API query string (issue #542).

Pure module: no database access. The view validates before any cache lookup or
query, so a malformed request can never share a cache entry with a valid one.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.http import HttpRequest

TRACKS = frozenset({"core", "security", "software", "data_ai", "product", "qa"})
ELIGIBILITIES = frozenset({"africa_based", "open_worldwide", "unclear", "restricted"})
LOCATION_TYPES = frozenset({"africa_remote", "africa_onsite", "international_remote"})
EXPERIENCES = frozenset({"junior", "senior", "lead", "unspecified"})
POSTED_WITHIN = frozenset({"24h", "7d", "30d"})
# salary_desc is kept for the unchanged launch frontend and is removed with L15.
SORTS = frozenset({"newest", "closing_soon", "salary_desc", "relevance"})

DEFAULT_VISIBLE = frozenset({"africa_based", "open_worldwide", "unclear"})
MAX_PER_PAGE = 50
DEFAULT_PER_PAGE = 20
MAX_PAGE = 200
MAX_Q = 100
MAX_LIST = 10
MAX_ROLE_LENGTH = 60


class BadRequest(ValueError):
    """A query parameter the API must reject with HTTP 400."""


@dataclass(frozen=True)
class ListingQuery:
    q: str
    tracks: tuple[str, ...]
    roles: tuple[str, ...]
    locations: tuple[str, ...]
    eligibilities: tuple[str, ...]
    experience: str | None
    posted_within: str | None
    sort: str
    page: int
    per_page: int

    def cache_params(self) -> dict[str, str]:
        """Effective values for the shared listing cache key."""
        return {
            "q": self.q,
            "track": ",".join(self.tracks),
            "role_type": ",".join(self.roles),
            "location_type": ",".join(self.locations),
            "eligibility": ",".join(self.eligibilities),
            "experience": self.experience or "",
            "posted_within": self.posted_within or "",
            "sort": self.sort,
            "page": str(self.page),
            "per_page": str(self.per_page),
        }


def _csv(request: HttpRequest, name: str, allowed: frozenset[str] | None) -> tuple[str, ...]:
    raw = request.GET.get(name, "")
    values = [value.strip() for value in raw.split(",") if value.strip()]
    if len(values) > MAX_LIST:
        raise BadRequest(f"{name}: at most {MAX_LIST} values")
    if allowed is not None:
        bad = [value for value in values if value not in allowed]
        if bad:
            raise BadRequest(f"{name}: unknown value {bad[0]!r}")
    else:
        too_long = [value for value in values if len(value) > MAX_ROLE_LENGTH]
        if too_long:
            raise BadRequest(f"{name}: values must be at most {MAX_ROLE_LENGTH} characters")
    return tuple(values)


def _single(request: HttpRequest, name: str, allowed: frozenset[str]) -> str | None:
    raw = request.GET.get(name)
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    if value not in allowed:
        raise BadRequest(f"{name}: unknown value {value!r}")
    return value


def _int(request: HttpRequest, name: str, default: int) -> int:
    raw = request.GET.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise BadRequest(f"{name}: must be an integer") from exc


def parse_listing_query(request: HttpRequest) -> ListingQuery:
    q = request.GET.get("q", "").strip()[:MAX_Q]
    tracks = _csv(request, "track", TRACKS)
    roles = _csv(request, "role_type", None)
    locations = _csv(request, "location_type", LOCATION_TYPES)
    eligibilities = _csv(request, "eligibility", ELIGIBILITIES)
    experience = _single(request, "experience", EXPERIENCES)
    posted_within = _single(request, "posted_within", POSTED_WITHIN)
    sort = request.GET.get("sort", "newest")
    if sort not in SORTS:
        raise BadRequest(f"sort: unknown value {sort!r}")
    page = min(max(_int(request, "page", 1), 1), MAX_PAGE)
    per_page = min(
        max(_int(request, "per_page", DEFAULT_PER_PAGE), 1),
        MAX_PER_PAGE,
    )
    return ListingQuery(
        q=q,
        tracks=tracks,
        roles=roles,
        locations=locations,
        eligibilities=eligibilities,
        experience=experience,
        posted_within=posted_within,
        sort=sort,
        page=page,
        per_page=per_page,
    )
