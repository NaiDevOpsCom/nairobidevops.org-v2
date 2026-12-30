"""The L08A pipeline stage: validate → normalize → classify → eligibility.

Consumes a collector's :class:`apps.sources.models.NormalizedJob` and produces a
store-ready :class:`ProcessedJob` (or a :class:`Rejection`). Pure: no database,
no network, no Django. Never raises: every failure is returned as a
``Rejection`` and logged with source and reason.

This is the shared pipeline every source flows through; adding a source never
changes this code (System Design v2.1 §4, PRD v4.1 §7).
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime

from apps.ingest.classify import classify_experience, classify_role
from apps.ingest.eligibility import (
    Eligibility,
    EligibilityInput,
    evaluate,
)
from apps.ingest.normalize import normalize_job
from apps.ingest.validate import Rejection, validate_job
from apps.sources.models import NormalizedJob

logger = logging.getLogger(__name__)

# ── Open decision (documented) -------------------------------------------------
# The issue and project docs require these derivations but do not pin the exact
# rules. The implementations below are best-effort defaults, clearly isolated so
# they can be refined once product confirms the canonical rules:
#   * salary parsing (issue task 2: "canonicalise salary")
#   * location_type derivation (issue task 6)
#   * dedup_key field canonicalization (issue task 7)
# See the module docstring of each helper for the chosen rule.

# ── Salary ---------------------------------------------------------------------
# Salary currency symbols/codes recognised by the best-effort parser.
_CURRENCY_BY_SYMBOL = {
    "$": "USD",
    "usd": "USD",
    "kes": "KES",
    "ksh": "KES",
    "eur": "EUR",
    "\u20ac": "EUR",  # €
    "gbp": "GBP",
    "\u00a3": "GBP",  # £
    "ngn": "NGN",
    "\u20a6": "NGN",  # ₦
    "ghs": "GHS",
    "ugx": "UGX",
    "tzs": "TZS",
    "zar": "ZAR",
}
_CURRENCY_CODES = frozenset(
    {
        "USD",
        "KES",
        "EUR",
        "GBP",
        "NGN",
        "GHS",
        "UGX",
        "TZS",
        "ZAR",
        "AUD",
        "CAD",
        "INR",
    }
)

# Only monthly and annual are supported by ``catalog.Job.salary_period`` and the
# public API contract. Hourly/daily are recognised only so they can be excluded
# rather than stored as an unsupported period.
_PERIOD_RX = re.compile(
    r"\b(monthly|per month|mo\b|annual|annually|per year|year\b|yr\b|yearly|annum|"
    r"hourly|per hour|hr\b|daily|per day)\b|"
    r"/(?:mo|year|yr|hr)\b",
    re.IGNORECASE,
)
_MONTHLY = frozenset({"monthly", "per month", "/mo", "mo"})
_ANNUAL = frozenset({"annual", "annually", "per year", "/year", "/yr", "yr", "yearly", "annum"})
_NUMBER_RX = re.compile(r"(\d+(?:[.,]\d+)?)\s*([kK])\b|(\d+(?:[.,]\d+)?)")

# Sanity bound so absurd feed values cannot overflow or corrupt stored data.
_MAX_SALARY = 10_000_000

# ── Location / dedup -----------------------------------------------------------
# City -> country for a canonical dedup component (major African cities).
_CITY_TO_COUNTRY = {
    "nairobi": "kenya",
    "mombasa": "kenya",
    "kisumu": "kenya",
    "lagos": "nigeria",
    "abuja": "nigeria",
    "kano": "nigeria",
    "ibadan": "nigeria",
    "port harcourt": "nigeria",
    "accra": "ghana",
    "kumasi": "ghana",
    "cape town": "south africa",
    "johannesburg": "south africa",
    "pretoria": "south africa",
    "durban": "south africa",
    "cairo": "egypt",
    "alexandria": "egypt",
    "giza": "egypt",
    "casablanca": "morocco",
    "rabat": "morocco",
    "marrakech": "morocco",
    "tunis": "tunisia",
    "algiers": "algeria",
    "kigali": "rwanda",
    "kampala": "uganda",
    "entebbe": "uganda",
    "dar es salaam": "tanzania",
    "dodoma": "tanzania",
    "zanzibar": "tanzania",
    "addis ababa": "ethiopia",
    "dakar": "senegal",
    "abidjan": "cote d ivoire",
    "lusaka": "zambia",
    "harare": "zimbabwe",
    "bulawayo": "zimbabwe",
    "maputo": "mozambique",
    "luanda": "angola",
    "windhoek": "namibia",
    "gaborone": "botswana",
    "lilongwe": "malawi",
    "kinshasa": "drc",
    "douala": "cameroon",
    "yaounde": "cameroon",
    "khartoum": "sudan",
    "tripoli": "libya",
    "port louis": "mauritius",
    "antananarivo": "madagascar",
    "freetown": "sierra leone",
    "monrovia": "liberia",
    "bamako": "mali",
    "ouagadougou": "burkina faso",
}

# Authoritative African country + city vocabulary (mirrors the eligibility
# module's lists so the pipeline and the eligibility classifier agree).
_AFRICA_COUNTRIES = frozenset(
    {
        "algeria",
        "angola",
        "benin",
        "botswana",
        "burkina faso",
        "burundi",
        "cabo verde",
        "cape verde",
        "cameroon",
        "central african republic",
        "chad",
        "comoros",
        "congo",
        "democratic republic of the congo",
        "drc",
        "djibouti",
        "egypt",
        "equatorial guinea",
        "eritrea",
        "eswatini",
        "swaziland",
        "ethiopia",
        "gabon",
        "gambia",
        "ghana",
        "guinea",
        "guinea bissau",
        "ivory coast",
        "cote d ivoire",
        "kenya",
        "lesotho",
        "liberia",
        "libya",
        "madagascar",
        "malawi",
        "mali",
        "mauritania",
        "mauritius",
        "morocco",
        "mozambique",
        "namibia",
        "niger",
        "nigeria",
        "rwanda",
        "sao tome and principe",
        "sao tome",
        "senegal",
        "seychelles",
        "sierra leone",
        "somalia",
        "south africa",
        "south sudan",
        "sudan",
        "tanzania",
        "togo",
        "tunisia",
        "uganda",
        "zambia",
        "zimbabwe",
        "reunion",
    }
)
_AFRICA_CITIES = frozenset(_CITY_TO_COUNTRY.keys())
# Any recognised African place (country or city).
_AFRICA_PLACES = _AFRICA_COUNTRIES | _AFRICA_CITIES

# Non-African countries (authoritative superset; regions such as "emea" are
# deliberately excluded so unrelated postings do not collide on "unknown").
_NON_AFRICA_COUNTRIES = frozenset(
    {
        "usa",
        "us",
        "united states",
        "united states of america",
        "america",
        "americas",
        "north america",
        "south america",
        "latin america",
        "latam",
        "canada",
        "mexico",
        "brazil",
        "argentina",
        "colombia",
        "chile",
        "peru",
        "uk",
        "united kingdom",
        "britain",
        "great britain",
        "england",
        "scotland",
        "wales",
        "ireland",
        "germany",
        "france",
        "spain",
        "portugal",
        "italy",
        "netherlands",
        "belgium",
        "poland",
        "romania",
        "ukraine",
        "sweden",
        "norway",
        "denmark",
        "finland",
        "switzerland",
        "austria",
        "czech republic",
        "czechia",
        "greece",
        "india",
        "pakistan",
        "bangladesh",
        "philippines",
        "vietnam",
        "indonesia",
        "china",
        "japan",
        "korea",
        "south korea",
        "singapore",
        "malaysia",
        "thailand",
        "australia",
        "new zealand",
        "israel",
        "uae",
        "united arab emirates",
        "saudi arabia",
        "qatar",
    }
)

# All recognised country/city place terms, longest first for substring matching.
_KNOWN_PLACES = frozenset(_AFRICA_PLACES | _NON_AFRICA_COUNTRIES | set(_CITY_TO_COUNTRY.keys()))

_WORLDWIDE_TERMS = frozenset({"worldwide", "global", "anywhere", "international", "remote"})


def normalize_dedup_component(text: str) -> str:
    """Normalize one component of the dedup key (case and whitespace only)."""
    return re.sub(r"\s+", " ", text or "").strip().lower()


def country_or_remote(location: str | None, is_remote: bool) -> str:
    """Canonical 'country-or-remote' component of the dedup key.

    Cities are resolved to their country so ``Nairobi`` and ``Kenya`` hash the
    same; distinct non-African countries stay distinct (they are not all
    collapsed to ``unknown``). Falls back to ``remote`` / ``unknown``.
    """
    loc = (location or "").strip().lower()
    for term in sorted(_KNOWN_PLACES, key=len, reverse=True):
        if term in loc:
            return _CITY_TO_COUNTRY.get(term, term)
    return "remote" if is_remote else "unknown"


def compute_dedup_key(title: str, company: str, location: str | None, is_remote: bool) -> str:
    """``sha256(normalized title | normalized company | country-or-remote)``.

    Matches the documented dedup formula (issue task 7 / System Design §5).
    """
    payload = (
        f"{normalize_dedup_component(title)}|"
        f"{normalize_dedup_component(company)}|"
        f"{country_or_remote(location, is_remote)}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def derive_location_type(location: str | None, eligibility: str, is_remote: bool | None) -> str:
    """Best-effort derivation of ``Job.location_type`` from location + eligibility.

    Values: ``africa_remote``, ``africa_onsite``, ``international_remote``,
    or ``""`` (unknown) when nothing can be inferred.

    Restricted remote jobs are still ``international_remote`` (they are
    restricted by candidate, not by location shape). This is an informed
    default, not a pinned rule (open decision from issue #536).
    """
    remote = bool(is_remote)
    loc = (location or "").strip().lower()
    elig = (eligibility or "").strip()

    is_africa = any(term in loc for term in _AFRICA_PLACES)
    is_worldwide = any(term in loc for term in _WORLDWIDE_TERMS)

    if elig == Eligibility.RESTRICTED:
        return "international_remote" if remote else ""
    if is_africa:
        return "africa_remote" if remote else "africa_onsite"
    if is_worldwide or elig == Eligibility.OPEN_WORLDWIDE:
        return "international_remote" if remote else ""
    return ""


# ── Salary parsing -------------------------------------------------------------


def _parse_number(raw: str) -> int | None:
    """Parse a possibly 'k'-suffixed, comma/period-separated number.

    Returns ``None`` for non-finite, negative, out-of-range or unparseable
    input so callers never see an exception.
    """
    raw = raw.strip().replace(",", "")
    multiplier = 1
    if raw.lower().endswith("k"):
        multiplier = 1_000
        raw = raw[:-1]
    try:
        value = float(raw) * multiplier
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0 or value > _MAX_SALARY:
        return None
    return int(value)


def _parse_salary(salary_raw: str | None) -> tuple[int | None, int | None, str | None, str | None]:
    """Best-effort salary canonicalization.

    Returns ``(salary_min, salary_max, salary_currency, salary_period)``. Any
    component that cannot be confidently determined is ``None``; an unparseable
    salary yields all ``None`` rather than raising.

    Hourly/daily salaries are recognised but not stored: ``Job.salary_period``
    and the public API contract support only ``monthly`` and ``annual``, so an
    unsupported period yields ``period=None``. Bounds are still returned so the
    raw figure is not silently discarded.

    This is an informed default, not a pinned rule (open decision from issue #536).
    """
    if not salary_raw:
        return None, None, None, None

    text = salary_raw.strip()
    if not text:
        return None, None, None, None

    # Period: only monthly/annual are supported; hourly/daily are dropped.
    period = None
    period_match = _PERIOD_RX.search(text)
    if period_match:
        token = period_match.group(0).lower()
        if token in _MONTHLY:
            period = "monthly"
        elif token in _ANNUAL:
            period = "annual"
        # hourly / daily intentionally left as None (unsupported by Job).
        text = _PERIOD_RX.sub(" ", text)

    # Currency: prefer an explicit code, fall back to symbols (case-insensitive).
    currency = None
    upper = text.upper()
    for code in sorted(_CURRENCY_CODES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(code)}\b", upper):
            currency = code
            break
    if currency is None:
        text_lower = text.lower()
        for symbol, code in _CURRENCY_BY_SYMBOL.items():
            if symbol.lower() in text_lower:
                currency = code
                break
    text = re.sub(r"[\$€£₦\u20a9\u20a1\u20b1\u20a4\u20ba\u20bd\u20a2\u20ac\u00a3]", " ", text)
    text = re.sub(
        r"\b(?:USD|KES|EUR|GBP|NGN|GHS|UGX|TZS|ZAR|AUD|CAD|INR)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    # Commas are thousands separators; remove them so "$1,200,000" stays one number.
    text = text.replace(",", "")

    # Numbers: the salary range is the two largest figures, so unrelated bonus
    # percentages and single values don't corrupt the bounds.
    numbers: list[int] = []
    for match in _NUMBER_RX.finditer(text):
        whole, _k_suffix, plain = match.groups()
        value = _parse_number(whole + "k") if whole is not None else _parse_number(plain)
        if value is not None:
            numbers.append(value)

    if not numbers:
        return None, None, currency, period

    numbers.sort(reverse=True)
    if len(numbers) >= 2:
        salary_min, salary_max = numbers[1], numbers[0]
    else:
        salary_min = salary_max = numbers[0]
    return salary_min, salary_max, currency, period


@dataclass(frozen=True)
class ProcessedJob:
    """A normalized job ready for dedupe (L08B) and storage (L08C).

    Mirrors the writable fields of ``catalog.Job`` that the pipeline can
    compute without a database. ``track`` is ``None`` for ``Uncategorised``
    jobs; the L08B dedupe stage maps that to the model default ``core`` while
    ``role_type`` keeps the job out of public listings.
    """

    external_id: str
    title: str
    company_name: str
    location: str | None
    url: str
    description: str
    posted_at: datetime
    is_remote: bool
    source_slug: str
    tags: list[str]
    salary_raw: str | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    salary_period: str | None
    role_type: str
    track: str | None
    classification_rule: str
    experience_level: str
    eligibility: str
    eligibility_evidence: str
    location_type: str
    dedup_key: str
    is_public: bool


def _external_id_of(job: NormalizedJob) -> str:
    """Best-effort external id for rejection logging without raising."""
    value = getattr(job, "external_id", None)
    return value if isinstance(value, str) else ""


def process(job: NormalizedJob, source: str) -> ProcessedJob | Rejection:
    """Run one record through validate → normalize → classify → eligibility.

    Returns a :class:`ProcessedJob` on success, or a :class:`Rejection` when the
    record is invalid. Every failure is logged with source and reason and
    returned as a ``Rejection``; this function never raises.

    Order of execution matters:
      1. validate      - URL scheme, required fields, field caps
      2. normalize     - HTML strip, trim, canonical text
      3. classify      - role_type, track, rule (block list first)
      4. experience    - junior/senior/lead/unspecified
      5. eligibility   - label + stored evidence
      6. derive        - location_type
      7. compute       - dedup_key
    """
    validated = validate_job(job, source)
    if isinstance(validated, Rejection):
        logger.warning(
            "pipeline: rejected record from %s (external_id=%s): %s",
            source,
            _external_id_of(job),
            validated.reason,
        )
        return validated

    try:
        cleaned = normalize_job(validated)

        classification = classify_role(cleaned.title)
        experience_level = classify_experience(cleaned.title)

        eligibility_input = EligibilityInput(
            location=cleaned.location or "",
            title=cleaned.title,
            description=cleaned.description,
            company_location="",  # NormalizedJob carries no company location
            is_remote=cleaned.is_remote,
        )
        eligibility_result = evaluate(eligibility_input)

        location_type = derive_location_type(
            cleaned.location, eligibility_result.label, cleaned.is_remote
        )
        dedup_key = compute_dedup_key(
            cleaned.title, cleaned.company_name, cleaned.location, cleaned.is_remote
        )

        salary_min, salary_max, salary_currency, salary_period = _parse_salary(cleaned.salary_raw)
    except Exception as exc:  # defensive boundary: never let a record escape
        logger.warning(
            "pipeline: failed to process record from %s (external_id=%s): %s",
            source,
            _external_id_of(validated),
            exc,
        )
        return Rejection(source, _external_id_of(validated), "processing error")

    return ProcessedJob(
        external_id=cleaned.external_id,
        title=cleaned.title,
        company_name=cleaned.company_name,
        location=cleaned.location,
        url=cleaned.url,
        description=cleaned.description,
        posted_at=cleaned.posted_at,
        is_remote=cleaned.is_remote,
        source_slug=cleaned.source_slug,
        tags=cleaned.tags,
        salary_raw=cleaned.salary_raw,
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        salary_period=salary_period,
        role_type=classification.role_type,
        track=classification.track.value if classification.track is not None else None,
        classification_rule=classification.rule,
        experience_level=experience_level,
        eligibility=eligibility_result.label.value,
        eligibility_evidence=eligibility_result.evidence,
        location_type=location_type,
        dedup_key=dedup_key,
        is_public=classification.is_public,
    )
