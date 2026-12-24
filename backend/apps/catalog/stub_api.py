# ruff: noqa: E501
"""TEMPORARY stub of the public job API, serving fixed seed data.

Implements the contract in docs/jobs-api-contract.md (filters, caps, shapes) so the
frontend can be built before models, collectors and the pipeline exist. Task Plan
L11 replaces this module with the real database-backed API; delete it then.

Dev helper: with DEBUG on, ``?_stub=503`` returns a 503 and ``?_stub=degraded``
marks a source degraded, so the frontend's failure paths can be exercised.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.ingest.classify import classify_experience

TRACKS = {"core", "security", "software", "data_ai", "product", "qa"}
ELIGIBILITIES = {"africa_based", "open_worldwide", "unclear", "restricted"}
LOCATION_TYPES = {"africa_remote", "africa_onsite", "international_remote"}
EXPERIENCES = {"junior", "senior", "lead", "unspecified"}
POSTED_WITHIN = {"24h", "7d", "30d"}
POSTED_WITHIN_DELTAS = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}
SORTS = {"newest", "closing_soon", "salary_desc", "relevance"}
DEFAULT_VISIBLE = {"africa_based", "open_worldwide", "unclear"}  # restricted is opt-in

MAX_PER_PAGE = 50
DEFAULT_PER_PAGE = 20
MAX_PAGE = 200
MAX_Q = 100
MAX_LIST = 10

SOURCES = [
    ("remotive", "Remotive"),
    ("weworkremotely", "We Work Remotely"),
    ("employer", "Employer"),
]


class BadRequest(ValueError):
    pass


# (id, title, company, role_type, track, location_type, location_detail, eligibility,
#  evidence, verified, (salary_min, salary_max, currency, period), tags, source,
#  hours_ago, closes_in_days, featured, apply_url)
# experience_level is derived from the title via apps.ingest.classify.classify_experience.
_SEED: list[tuple[Any, ...]] = [
    (
        1,
        "Senior DevOps Engineer",
        "Safaricom",
        "DevOps Engineer",
        "core",
        "africa_onsite",
        "Nairobi, Kenya",
        "africa_based",
        "Office in Kenya (location)",
        True,
        (350000, 480000, "KES", "monthly"),
        ["Kubernetes", "Terraform", "AWS"],
        "Employer",
        5,
        20,
        True,
        "https://example.com/apply/1",
    ),
    (
        2,
        "Site Reliability Engineer",
        "Andela",
        "SRE",
        "core",
        "africa_remote",
        "Remote, Africa",
        "africa_based",
        "Names Africa (location)",
        True,
        (4000, 6500, "USD", "monthly"),
        ["Go", "Prometheus", "GCP"],
        "Employer",
        20,
        3,
        False,
        "https://example.com/apply/2",
    ),
    (
        3,
        "Platform Engineer",
        "Remote-First Co",
        "Platform Engineering",
        "core",
        "international_remote",
        "Worldwide",
        "open_worldwide",
        "Says 'worldwide' (location)",
        False,
        (90000, 130000, "USD", "annual"),
        ["Kubernetes", "ArgoCD"],
        "Remotive",
        30,
        None,
        False,
        "https://example.com/apply/3",
    ),
    (
        4,
        "Cloud Architect",
        "Cellulant",
        "Cloud Architect",
        "core",
        "africa_onsite",
        "Lagos, Nigeria",
        "africa_based",
        "Office in Nigeria (location)",
        False,
        (None, None, "USD", None),
        ["Azure", "Networking"],
        "Employer",
        50,
        12,
        False,
        "https://example.com/apply/4",
    ),
    (
        5,
        "Cloud Security Engineer",
        "SecureCo",
        "Security",
        "security",
        "international_remote",
        "Anywhere",
        "open_worldwide",
        "Says 'anywhere' (location)",
        False,
        (110000, 150000, "USD", "annual"),
        ["AWS", "IAM", "SIEM"],
        "We Work Remotely",
        8,
        None,
        False,
        "https://example.com/apply/5",
    ),
    (
        6,
        "Backend Engineer (Python)",
        "PayLink",
        "Backend Engineer",
        "software",
        "africa_remote",
        "Remote, East Africa",
        "africa_based",
        "Names East Africa (location)",
        False,
        (2500, 4000, "USD", "monthly"),
        ["Python", "Django", "MySQL"],
        "Employer",
        70,
        30,
        False,
        "https://example.com/apply/6",
    ),
    (
        7,
        "Frontend Engineer (React)",
        "StudioNine",
        "Frontend Engineer",
        "software",
        "international_remote",
        "Remote",
        "unclear",
        None,
        False,
        (None, 6000, "EUR", "monthly"),
        ["React", "TypeScript"],
        "Remotive",
        96,
        None,
        False,
        "https://example.com/apply/7",
    ),
    (
        8,
        "MLOps Engineer",
        "DataBridge",
        "Backend Engineer",
        "data_ai",
        "international_remote",
        "Worldwide",
        "open_worldwide",
        "Says 'worldwide' (location)",
        False,
        (120000, None, "USD", "annual"),
        ["MLflow", "Kubernetes", "Python"],
        "We Work Remotely",
        120,
        None,
        False,
        "https://example.com/apply/8",
    ),
    (
        9,
        "QA Automation Engineer",
        "Jacaranda Health",
        "Backend Engineer",
        "qa",
        "africa_onsite",
        "Nairobi, Kenya",
        "africa_based",
        "Office in Kenya (location)",
        True,
        (150000, 220000, "KES", "monthly"),
        ["Cypress", "Playwright"],
        "Employer",
        150,
        6,
        False,
        "https://example.com/apply/9",
    ),
    (
        10,
        "Technical Product Manager",
        "Fintech Labs",
        "Backend Engineer",
        "product",
        "international_remote",
        "Remote",
        "unclear",
        None,
        False,
        (None, None, "USD", None),
        ["API", "Payments"],
        "Remotive",
        200,
        None,
        False,
        "https://example.com/apply/10",
    ),
    (
        11,
        "DevOps Engineer",
        "US-Only Corp",
        "DevOps Engineer",
        "core",
        "international_remote",
        "US residents only",
        "restricted",
        "Names only the US (location)",
        False,
        (100000, 140000, "USD", "annual"),
        ["AWS", "CI/CD"],
        "Remotive",
        40,
        None,
        False,
        "https://example.com/apply/11",
    ),
    (
        12,
        "Sysadmin",
        "Kenya Revenue Services",
        "Sysadmin",
        "core",
        "africa_onsite",
        "Mombasa, Kenya",
        "africa_based",
        "Office in Kenya (location)",
        False,
        (None, None, "KES", None),
        ["Linux", "Bash"],
        "Employer",
        300,
        0,
        False,
        "https://example.com/apply/12",
    ),
    (
        13,
        "Marketing Manager",
        "Hidden Role Ltd",
        "Uncategorised",
        "core",
        "international_remote",
        "Remote",
        "unclear",
        None,
        False,
        (None, None, "USD", None),
        [],
        "Remotive",
        10,
        None,
        False,
        "https://example.com/apply/13",
    ),
]


def _build(now: datetime) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for row in _SEED:
        (
            jid,
            title,
            company,
            role,
            track,
            loc,
            detail,
            elig,
            evidence,
            verified,
            salary,
            tags,
            source,
            hours_ago,
            closes_in,
            featured,
            apply_url,
        ) = row
        smin, smax, cur, period = salary
        jobs.append(
            {
                "id": jid,
                "slug": f"{title.lower().replace(' ', '-').replace('(', '').replace(')', '')}-{jid}",
                "page_path": None,  # filled below
                "apply_path": f"/job/out/{jid}",
                "is_affiliate": source == "Remotive",
                "title": title,
                "company": company,
                "role_type": role,
                "experience_level": classify_experience(title),
                "track": track,
                "location_type": loc,
                "location_detail": detail,
                "eligibility": elig,
                "eligibility_evidence": evidence,
                "verified": verified,
                "salary_min": smin,
                "salary_max": smax,
                "salary_currency": cur,
                "salary_period": period,
                "tags": tags,
                "source": source,
                "posted_at": (now - timedelta(hours=hours_ago)).isoformat(),
                "closes_at": (now + timedelta(days=closes_in)).isoformat()
                if closes_in is not None
                else None,
                "days_remaining": closes_in,
                "is_featured": featured,
                "_apply_url": apply_url,
            }
        )
    for job in jobs:
        job["page_path"] = f"/job/{job['slug']}"
    return jobs


def _csv(request: HttpRequest, name: str, allowed: set[str]) -> list[str]:
    raw = request.GET.get(name, "")
    values = [v.strip() for v in raw.split(",") if v.strip()]
    if len(values) > MAX_LIST:
        raise BadRequest(f"{name}: at most {MAX_LIST} values")
    bad = [v for v in values if allowed and v not in allowed]
    if bad:
        raise BadRequest(f"{name}: unknown value {bad[0]!r}")
    return values


def _single(request: HttpRequest, name: str, allowed: set[str]) -> str | None:
    """Validate a single-valued enum query param. Empty/absent means no filter."""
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


def _salary_key(job: dict[str, Any]) -> int:
    return job["salary_max"] or job["salary_min"] or -1


def _facets(visible: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    facets: dict[str, dict[str, int]] = {
        "track": {},
        "eligibility": {},
        "location_type": {},
        "role_type": {},
    }
    for job in visible:
        for facet in facets:
            facets[facet][job[facet]] = facets[facet].get(job[facet], 0) + 1
    return facets


@require_GET
def jobs(request: HttpRequest) -> JsonResponse:
    if settings.DEBUG and request.GET.get("_stub") == "503":
        return JsonResponse({"error": "stub: forced 503"}, status=503)
    try:
        q = request.GET.get("q", "").strip()[:MAX_Q].lower()
        tracks = _csv(request, "track", TRACKS)
        roles = _csv(request, "role_type", set())
        locs = _csv(request, "location_type", LOCATION_TYPES)
        eligs = _csv(request, "eligibility", ELIGIBILITIES)
        experience = _single(request, "experience", EXPERIENCES)
        posted_within = _single(request, "posted_within", POSTED_WITHIN)
        sort = request.GET.get("sort", "newest")
        if sort not in SORTS:
            raise BadRequest(f"sort: unknown value {sort!r}")
        page = min(max(_int(request, "page", 1), 1), MAX_PAGE)
        per_page = min(max(_int(request, "per_page", DEFAULT_PER_PAGE), 1), MAX_PER_PAGE)
    except BadRequest as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    now = timezone.now()
    # Uncategorised is never public. Restricted is hidden unless asked for.
    visible = [j for j in _build(now) if j["role_type"] != "Uncategorised"]
    allowed_elig = set(eligs) if eligs else DEFAULT_VISIBLE
    pool = [j for j in visible if j["eligibility"] in allowed_elig]
    default_pool = [j for j in visible if j["eligibility"] in DEFAULT_VISIBLE]

    def matches(job: dict[str, Any]) -> bool:
        if tracks and job["track"] not in tracks:
            return False
        if roles and job["role_type"] not in roles:
            return False
        if locs and job["location_type"] not in locs:
            return False
        if q:
            haystack = " ".join([job["title"], job["company"], *job["tags"]]).lower()
            return q in haystack
        return True

    matched = [j for j in pool if matches(j)]
    if experience is not None:
        matched = [j for j in matched if j["experience_level"] == experience]
    if posted_within is not None:
        cutoff = (now - POSTED_WITHIN_DELTAS[posted_within]).isoformat()
        matched = [j for j in matched if j["posted_at"] >= cutoff]

    if sort == "relevance" and q:

        def relevance(job: dict[str, Any]) -> int:
            score = 0
            if q in job["title"].lower():
                score += 3
            if q in job["company"].lower():
                score += 2
            if any(q in tag.lower() for tag in job["tags"]):
                score += 1
            return score

        # Higher score first; ties fall back to newest.
        matched.sort(key=lambda j: (relevance(j), j["posted_at"]), reverse=True)
    elif sort == "closing_soon":
        matched.sort(key=lambda j: (j["closes_at"] is None, j["closes_at"] or "", j["posted_at"]))
    elif sort == "salary_desc":
        matched.sort(key=_salary_key, reverse=True)
    else:
        matched.sort(key=lambda j: j["posted_at"], reverse=True)

    total = len(matched)
    total_pages = max((total + per_page - 1) // per_page, 1) if total else 0
    start = (page - 1) * per_page
    items = [
        {k: v for k, v in j.items() if not k.startswith("_")}
        for j in matched[start : start + per_page]
    ]

    degraded = settings.DEBUG and request.GET.get("_stub") == "degraded"
    response = JsonResponse(
        {
            "jobs": items,
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": total_pages,
            "stats": {
                "open_count": len(default_pool),
                "closing_this_week": sum(
                    1
                    for j in default_pool
                    if j["days_remaining"] is not None and j["days_remaining"] <= 7
                ),
                "last_synced_at": (now - timedelta(hours=2)).isoformat(),
            },
            "facets": _facets(default_pool),
            "source_status": [
                {
                    "slug": slug,
                    "name": name,
                    "status": "degraded" if degraded and slug == "weworkremotely" else "ok",
                    "last_success_at": (now - timedelta(hours=2)).isoformat(),
                }
                for slug, name in SOURCES
            ],
        }
    )
    response["Cache-Control"] = "no-store"
    return response


@require_GET
def out(request: HttpRequest, job_id: int) -> HttpResponse:
    """Tracked redirect stub. Takes an id, never a URL; only redirects to http(s)."""
    for job in _build(timezone.now()):
        if job["id"] == job_id and job["_apply_url"].startswith(("https://", "http://")):
            response = HttpResponseRedirect(job["_apply_url"])
            response["Cache-Control"] = "no-store"
            return response
    return HttpResponse("Not found", status=404)
