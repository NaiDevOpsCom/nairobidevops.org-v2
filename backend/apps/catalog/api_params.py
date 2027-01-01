"""Validation and normalisation for the public jobs API query string (issue #542).

Pure module: no database access. The view validates before any cache lookup or
query, so a malformed request can never share a cache entry with a valid one.
"""

from __future__ import annotations

import re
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
UNCATEGORISED = "Uncategorised"
MAX_PER_PAGE = 50
DEFAULT_PER_PAGE = 20
MAX_PAGE = 200
MAX_Q = 100
MAX_LIST = 10
MAX_ROLE_LENGTH = 60

_INTEGER_RE = re.compile(r"[+-]?[0-9]+")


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


def _csv_values(request: HttpRequest, name: str) -> list[str]:
    """Split a comma-separated parameter and enforce its cardinality cap."""
    raw = request.GET.get(name, "")
    values = [value.strip() for value in raw.split(",") if value.strip()]
    if len(values) > MAX_LIST:
        raise BadRequest(f"{name}: at most {MAX_LIST} values")
    return values


def _enum_csv(request: HttpRequest, name: str, allowed: frozenset[str]) -> tuple[str, ...]:
    values = _csv_values(request, name)
    bad = [value for value in values if value not in allowed]
    if bad:
        raise BadRequest(f"{name}: unknown value {bad[0]!r}")
    return tuple(values)


def _role_csv(request: HttpRequest) -> tuple[str, ...]:
    values = _csv_values(request, "role_type")
    for value in values:
        if value == UNCATEGORISED:
            raise BadRequest(f"role_type: {UNCATEGORISED!r} is not a public filter value")
        if len(value) > MAX_ROLE_LENGTH:
            raise BadRequest(f"role_type: values must be at most {MAX_ROLE_LENGTH} characters")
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


def _clamped_int(
    request: HttpRequest,
    name: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    """Parse a bounded positive integer without converting unbounded digit strings."""
    raw = request.GET.get(name)
    if raw is None or raw == "":
        return default
    text = raw.strip()
    if _INTEGER_RE.fullmatch(text) is None:
        raise BadRequest(f"{name}: must be an integer")
    if text.startswith("-"):
        return minimum
    digits = text.lstrip("+").lstrip("0") or "0"
    upper = str(maximum)
    if len(digits) > len(upper) or (len(digits) == len(upper) and digits > upper):
        return maximum
    return max(int(digits), minimum)


def parse_listing_query(request: HttpRequest) -> ListingQuery:
    q = request.GET.get("q", "").strip()[:MAX_Q]
    tracks = _enum_csv(request, "track", TRACKS)
    roles = _role_csv(request)
    locations = _enum_csv(request, "location_type", LOCATION_TYPES)
    eligibilities = _enum_csv(request, "eligibility", ELIGIBILITIES)
    experience = _single(request, "experience", EXPERIENCES)
    posted_within = _single(request, "posted_within", POSTED_WITHIN)
    sort = request.GET.get("sort", "newest")
    if sort not in SORTS:
        raise BadRequest(f"sort: unknown value {sort!r}")
    page = _clamped_int(request, "page", 1, minimum=1, maximum=MAX_PAGE)
    per_page = _clamped_int(
        request,
        "per_page",
        DEFAULT_PER_PAGE,
        minimum=1,
        maximum=MAX_PER_PAGE,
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
