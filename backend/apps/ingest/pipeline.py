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

_PERIOD_RX = re.compile(
    r"\b(monthly|per month|/mo|mo\b|annual|per year|/yr|yr\b|yearly|annum|"
    r"hourly|per hour|/hr|hr\b|daily|per day)\b",
    re.IGNORECASE,
)
_NUMBER_RX = re.compile(r"(\d+(?:[.,]\d+)?)\s*([kK])\b|(\d+(?:[.,]\d+)?)")

# African countries / cities / regions used for a best-effort location_type
# derivation. Modest on purpose: this is a heuristic, not a gazetteer.
_AFRICA_TERMS = frozenset(
    {
        # countries
        "algeria",
        "angola",
        "benin",
        "botswana",
        "burkina",
        "burundi",
        "cabo verde",
        "cape verde",
        "cameroon",
        "chad",
        "comoros",
        "congo",
        "drc",
        "djibouti",
        "egypt",
        "eritrea",
        "eswatini",
        "ethiopia",
        "gabon",
        "gambia",
        "ghana",
        "guinea",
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
        # major cities
        "nairobi",
        "mombasa",
        "lagos",
        "abuja",
        "cairo",
        "cape town",
        "johannesburg",
        "dakar",
        "accra",
        "kigali",
        "addis ababa",
        "casablanca",
        # regions / continent
        "africa",
        "east africa",
        "west africa",
        "north africa",
        "southern africa",
        "central africa",
        "sub-saharan",
        "sub saharan",
    }
)

_WORLDWIDE_TERMS = frozenset({"worldwide", "global", "anywhere", "international", "remote"})


def _norm_key(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _country_or_remote(location: str | None, is_remote: bool) -> str:
    """Best-effort 'country-or-remote' component of the dedup key."""
    loc = (location or "").strip().lower()
    for term in sorted(_AFRICA_TERMS, key=len, reverse=True):
        if term in loc:
            return term
    return "remote" if is_remote else "unknown"


def compute_dedup_key(title: str, company: str, location: str | None, is_remote: bool) -> str:
    """``sha256(normalized title | normalized company | country-or-remote)``.

    Matches the documented dedup formula (issue task 7 / System Design §5).
    """
    payload = f"{_norm_key(title)}|{_norm_key(company)}|{_country_or_remote(location, is_remote)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def derive_location_type(location: str | None, eligibility: str, is_remote: bool | None) -> str:
    """Best-effort derivation of ``Job.location_type`` from location + eligibility.

    Values: ``africa_remote``, ``africa_onsite``, ``international_remote``,
    or ``""`` (unknown) when nothing can be inferred.

    This is an informed default, not a pinned rule (open decision from issue #536).
    """
    remote = bool(is_remote)
    loc = (location or "").strip().lower()
    elig = (eligibility or "").strip()

    if elig == Eligibility.RESTRICTED:
        return ""

    is_africa = any(term in loc for term in _AFRICA_TERMS)
    is_worldwide = any(term in loc for term in _WORLDWIDE_TERMS)

    if is_africa:
        return "africa_remote" if remote else "africa_onsite"
    if is_worldwide or elig == Eligibility.OPEN_WORLDWIDE:
        return "international_remote" if remote else ""
    return ""


def _parse_number(raw: str) -> int | None:
    """Parse a possibly 'k'-suffixed, comma/period-separated number."""
    raw = raw.strip().replace(",", "")
    multiplier = 1
    if raw.lower().endswith("k"):
        multiplier = 1_000
        raw = raw[:-1]
    try:
        return int(float(raw) * multiplier)
    except ValueError:
        return None


def _parse_salary(salary_raw: str | None) -> tuple[int | None, int | None, str | None, str | None]:
    """Best-effort salary canonicalization.

    Returns ``(salary_min, salary_max, salary_currency, salary_period)``. Any
    component that cannot be confidently determined is ``None``; an unparseable
    salary yields all ``None`` rather than raising.

    This is an informed default, not a pinned rule (open decision from issue #536).
    """
    if not salary_raw:
        return None, None, None, None

    text = salary_raw.strip()
    if not text:
        return None, None, None, None

    # Period.
    period_match = _PERIOD_RX.search(text)
    period = None
    if period_match:
        token = period_match.group(0).lower()
        if token in {"monthly", "per month", "/mo", "mo"}:
            period = "monthly"
        elif token in {"annual", "per year", "/yr", "yr", "yearly", "annum"}:
            period = "annual"
        elif token in {"hourly", "per hour", "/hr", "hr"}:
            period = "hourly"
        elif token in {"daily", "per day"}:
            period = "daily"
        text = _PERIOD_RX.sub(" ", text)

    # Currency: prefer an explicit code, fall back to symbols.
    currency = None
    upper = text.upper()
    for code in sorted(_CURRENCY_CODES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(code)}\b", upper):
            currency = code
            break
    if currency is None:
        for symbol, code in _CURRENCY_BY_SYMBOL.items():
            if symbol in text:
                currency = code
                break
    text = re.sub(r"[\$€£₦\u20a9\u20a1\u20b1\u20a4\u20ba\u20bd\u20a2\u20ac\u00a3]", " ", text)
    text = re.sub(
        r"\b(?:USD|KES|EUR|GBP|NGN|GHS|UGX|TZS|ZAR|AUD|CAD|INR)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )

    # Numbers.
    numbers: list[int] = []
    for match in _NUMBER_RX.finditer(text):
        whole, _k_suffix, plain = match.groups()
        value = _parse_number(whole + "k") if whole is not None else _parse_number(plain)
        if value is not None:
            numbers.append(value)

    if not numbers:
        return None, None, currency, period

    numbers.sort()
    salary_min = numbers[0]
    salary_max = numbers[-1] if len(numbers) > 1 else numbers[0]
    return salary_min, salary_max, currency, period


@dataclass(frozen=True)
class ProcessedJob:
    """A normalized job ready for dedupe (L08B) and storage (L08C).

    Mirrors the writable fields of ``catalog.Job`` that the pipeline can
    compute without a database. ``track`` is ``None`` for ``Uncategorised``
    jobs; L08C decides how to persist that because ``Job.track`` is
    non-nullable (default ``core``).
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
            validated.external_id,
            validated.reason,
        )
        return validated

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
