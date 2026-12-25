"""Africa-eligibility rules (PRD v4.1, section 6): "will this role hire me from Africa?".

Pure function: no database, no network. Returns a label plus the EVIDENCE (the phrase
that matched and the field it came from), which is stored on the job and shown as a
tooltip, so every label can be audited.

Labels:
  africa_based    employer or office in an African country
  open_worldwide  says worldwide / anywhere / global, or names Africa or an African country
  unclear         no signal, or signals that conflict. THE DEFAULT WHEN UNSURE.
  restricted      names only non-African regions or countries (hidden by default)

Principles:
- Wrongly hiding a role (false Restricted) or wrongly promising one (false Open) both
  break trust, so only explicit evidence moves a job off Unclear.
- The ``location`` field (who may apply) is authoritative; the description is only a
  weaker second opinion, and a conflict between them is Unclear.
- A negation next to an African place ("worldwide except Kenya") is Unclear.

The separate human ``Verified`` badge is not decided here.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum


class Eligibility(StrEnum):
    """Values match ``catalog.Job.Eligibility`` (checked by a test)."""

    AFRICA_BASED = "africa_based"
    OPEN_WORLDWIDE = "open_worldwide"
    UNCLEAR = "unclear"
    RESTRICTED = "restricted"


@dataclass(frozen=True)
class EligibilityInput:
    location: str = ""  # who may apply, e.g. Remotive's candidate_required_location
    title: str = ""
    description: str = ""
    company_location: str = ""  # employer HQ or office, when the source gives one
    is_remote: bool | None = None  # None = unknown


@dataclass(frozen=True)
class EligibilityResult:
    label: Eligibility
    evidence: str  # '"worldwide" in location'; empty when there is no signal

    def __post_init__(self) -> None:
        if len(self.evidence) > 300:  # Job.eligibility_evidence is max_length=300
            object.__setattr__(self, "evidence", self.evidence[:297] + "...")


# ── Vocabulary ────────────────────────────────────────────────────────────────

_AFRICAN_COUNTRIES = [
    "algeria", "angola", "benin", "botswana", "burkina faso", "burundi", "cabo verde",
    "cape verde", "cameroon", "central african republic", "chad", "comoros", "congo",
    "democratic republic of the congo", "drc", "djibouti", "egypt", "equatorial guinea",
    "eritrea", "eswatini", "swaziland", "ethiopia", "gabon", "gambia", "ghana", "guinea",
    "guinea bissau", "ivory coast", "cote d ivoire", "kenya", "lesotho", "liberia", "libya",
    "madagascar", "malawi", "mali", "mauritania", "mauritius", "morocco", "mozambique",
    "namibia", "niger", "nigeria", "rwanda", "sao tome and principe", "senegal", "seychelles",
    "sierra leone", "somalia", "south africa", "south sudan", "sudan", "tanzania", "togo",
    "tunisia", "uganda", "zambia", "zimbabwe", "reunion",
]  # fmt: skip

_AFRICAN_CITIES = [
    "nairobi", "mombasa", "kisumu", "lagos", "abuja", "kano", "ibadan", "port harcourt",
    "accra", "kumasi", "cape town", "johannesburg", "pretoria", "durban", "stellenbosch",
    "cairo", "alexandria", "giza", "casablanca", "rabat", "marrakech", "tangier", "tunis",
    "algiers", "kigali", "kampala", "entebbe", "dar es salaam", "dodoma", "zanzibar",
    "addis ababa", "dakar", "abidjan", "lusaka", "harare", "bulawayo", "maputo", "luanda",
    "windhoek", "gaborone", "lilongwe", "kinshasa", "douala", "yaounde", "khartoum",
    "tripoli", "port louis", "antananarivo", "freetown", "monrovia", "bamako", "ouagadougou",
]  # fmt: skip

# A bare continent or region name (as opposed to a specific country or city)
_AFRICAN_REGIONS = [
    "africa", "african", "pan african", "east africa", "west africa", "north africa",
    "southern africa", "central africa", "sub saharan", "sub saharan africa", "eac", "sadc",
    "ecowas",
]  # fmt: skip

_NON_AFRICAN_RESTRICTED = [
    "usa", "us", "united states", "united states of america", "america", "americas",
    "north america", "south america", "latin america", "latam", "canada", "mexico", "brazil",
    "argentina", "colombia", "chile", "peru", "uk", "united kingdom", "britain", "great britain",
    "england", "scotland", "wales", "ireland", "europe", "european", "eu", "european union",
    "germany", "france", "spain", "portugal", "italy", "netherlands", "belgium", "poland",
    "romania", "ukraine", "sweden", "norway", "denmark", "finland", "switzerland", "austria",
    "czech republic", "czechia", "greece", "apac", "asia", "india", "pakistan", "bangladesh",
    "philippines", "vietnam", "indonesia", "china", "japan", "korea", "south korea",
    "singapore", "papua", "malaysia", "thailand", "australia", "new zealand", "israel", "middle east",
    "uae", "united arab emirates", "saudi arabia", "qatar",
    "us timezones", "us time zones", "us time zone", "us timezone",
]  # fmt: skip

# Regions that CONTAIN Africa but do not name it: neither Restricted nor Open.
_AMBIGUOUS = [
    "emea", "mena", "utc", "gmt", "international", "remote friendly",
    "est", "edt", "pst", "pdt", "cet", "cest", "bst", "eet",
]  # fmt: skip

_WORLDWIDE = [
    "worldwide", "world wide", "global", "globally", "everywhere", "any location",
    "anywhere", "work from anywhere", "remote anywhere", "anywhere in the world",
    "anywhere on earth", "around the world",
]  # fmt: skip

# Words that make "Papua New Guinea" or "Georgia" look African
_FALSE_FRIENDS = re.compile(r"papua new guinea|new guinea")

_NEGATION = r"(?:except|excluding|exclude|excludes|not|outside|ex|no)"
# Filler allowed between a negation and the place ("not available in Nigeria"). A fixed
# set on purpose: "no experience required, Kenya" must not read as an exclusion.
_FILLER = (
    r"(?:available|eligible|open|accepted|considered|hiring|applicants?|candidates?|remote"
    r"|work|working|in|for|from|of|the|to|located|based|residents?)"
)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    text = text.replace("&", " and ")
    text = re.sub(r"(?<=[a-z])\.(?=[a-z]\b)", "", text)  # u.s.a. -> usa
    text = re.sub(r"['.\-]", " ", text)  # d'ivoire, sub-saharan: join words
    # Everything else separates places ("Middle East, Africa" must not read as "east africa")
    text = re.sub(r"[^a-z0-9\s]", " , ", text)
    text = _FALSE_FRIENDS.sub(" papua ", text)  # a restricted token, not an African one
    return re.sub(r"\s+", " ", text).strip()


def _alt(words: list[str]) -> str:
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


def _rx(words: list[str]) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])(?:" + _alt(words) + r")(?![a-z0-9])")


_AFRICA_PLACE = _rx(_AFRICAN_COUNTRIES + _AFRICAN_CITIES + _AFRICAN_REGIONS)
_AFRICA_REGION = _rx(_AFRICAN_REGIONS)
_RESTRICTED_PLACE = _rx(_NON_AFRICAN_RESTRICTED)
_AMBIGUOUS_PLACE = _rx(_AMBIGUOUS)
_WORLDWIDE_RX = re.compile(
    r"(?<![a-z0-9])(?:" + _alt(_WORLDWIDE) + r")(?![a-z0-9])(?!\s+(?:in|within|across|from)\b)"
)
# Separator tolerated between a negation word and the place it negates, so
# "Worldwide except: Kenya" (punctuation between "except" and "Kenya") is still
# recognised as a negation and does not wrongly promise Africa access.
_SEP = r"[,\s]+"
_NEGATED_RESTRICTED = re.compile(
    r"(?<![a-z0-9])"
    + _NEGATION
    + r"(?:"
    + _SEP
    + _FILLER
    + r"){0,3}"
    + _SEP
    + r"(?:"
    + _alt(_NON_AFRICAN_RESTRICTED)
    + r")(?![a-z0-9])"
)
_ANYWHERE_IN_WORLD = re.compile(r"anywhere (?:in|on) the (?:world|earth)")
_REMOTE_WORD = re.compile(
    r"(?<![a-z0-9])(?:remote|remotely|work from home|wfh|distributed)(?![a-z0-9])"
)
_NEGATED_AFRICA = re.compile(
    r"(?<![a-z0-9])"
    + _NEGATION
    + r"(?:"
    + _SEP
    + _FILLER
    + r"){0,3}"
    + _SEP
    + r"(?:"
    + _alt(_AFRICAN_COUNTRIES + _AFRICAN_CITIES + _AFRICAN_REGIONS)
    + r")(?![a-z0-9])"
)

# Description: only EXPLICIT phrases count (a description mentions many things in passing)
_DESC_WORLDWIDE = re.compile(
    r"(?:work from anywhere|anywhere in the world|fully remote (?:and|&) global|remote worldwide"
    r"|worldwide remote|global remote|we(?:'| a)?re hiring (?:globally|worldwide)"
    r"|hiring (?:globally|worldwide)|we hire (?:globally|worldwide))"
)
_DESC_AFRICA = re.compile(
    r"(?:open to|hiring|accepting|seeking|looking for) (?:candidates|applicants|talent|engineers|people)"
    r"(?: based)? (?:in|from) (?:" + _alt(_AFRICAN_COUNTRIES + _AFRICAN_REGIONS) + r")(?![a-z0-9])"
)
_DESC_RESTRICTED = [
    re.compile(
        r"(?:must|should|need to|required to) (?:be|reside|live|work)(?: located| based| residing| living)?"
        r" (?:in|within) (?:the )?(?:" + _alt(_NON_AFRICAN_RESTRICTED) + r")(?![a-z0-9])"
    ),
    re.compile(
        r"(?<![a-z0-9])(?:"
        + _alt(_NON_AFRICAN_RESTRICTED)
        + r") (?:residents|citizens|based candidates|applicants) only"
    ),
    re.compile(r"(?<![a-z0-9])(?:" + _alt(_NON_AFRICAN_RESTRICTED) + r") only(?![a-z0-9])"),
    re.compile(
        r"authori[sz]ed to work in (?:the )?(?:" + _alt(_NON_AFRICAN_RESTRICTED) + r")(?![a-z0-9])"
    ),
]


@dataclass(frozen=True)
class _Signals:
    africa: str | None = None
    africa_is_region: bool = False
    worldwide: str | None = None
    restricted: str | None = None
    ambiguous: str | None = None
    negated_africa: str | None = None
    remote: bool = False


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    return match.group(0) if match else None


def _analyse_field(raw: str) -> _Signals:
    text = _normalize(raw)
    if not text:
        return _Signals()
    text = _ANYWHERE_IN_WORLD.sub("worldwide", text)
    negated_africa = _first(_NEGATED_AFRICA, text)
    # "excluding the US" / "not in Europe" say nothing against Africa: ignore those places
    text = _NEGATED_RESTRICTED.sub(" , ", text)
    africa = _first(_AFRICA_PLACE, text)
    return _Signals(
        africa=africa,
        africa_is_region=bool(africa and _AFRICA_REGION.fullmatch(africa)),
        worldwide=_first(_WORLDWIDE_RX, text),
        restricted=_first(_RESTRICTED_PLACE, text),
        ambiguous=_first(_AMBIGUOUS_PLACE, text),
        negated_africa=negated_africa,
        remote=bool(_REMOTE_WORD.search(text)),
    )


def _ev(phrase: str, field: str) -> str:
    return f'"{phrase}" in {field}'


def evaluate(data: EligibilityInput) -> EligibilityResult:
    """Decide the eligibility label and its evidence. Never raises."""
    loc = _analyse_field(data.location)
    company = _analyse_field(data.company_location)
    title = _analyse_field(data.title)
    desc_text = _normalize(data.description)
    desc_worldwide = _first(_DESC_WORLDWIDE, desc_text)
    desc_africa = _first(_DESC_AFRICA, desc_text)
    desc_restricted = next((m for rx in _DESC_RESTRICTED if (m := _first(rx, desc_text))), None)

    unclear = EligibilityResult(Eligibility.UNCLEAR, "")

    # 1. "worldwide except Kenya": the African place is being excluded
    if loc.negated_africa:
        return EligibilityResult(
            Eligibility.UNCLEAR, _ev(loc.negated_africa, "location") + " (excluded)"
        )

    # 2. Conflicts inside the authoritative field
    if loc.restricted and (loc.worldwide or loc.africa):
        if loc.africa:  # e.g. "USA, Canada, Kenya": Africa is explicitly eligible
            pass
        else:
            return EligibilityResult(
                Eligibility.UNCLEAR,
                f"{_ev(loc.worldwide or '', 'location')} conflicts with {_ev(loc.restricted, 'location')}",
            )

    # 3. Only non-African places named
    if loc.restricted and not (loc.africa or loc.worldwide or loc.ambiguous):
        if desc_worldwide or desc_africa:  # description contradicts the restricted location
            return EligibilityResult(
                Eligibility.UNCLEAR,
                f"{_ev(loc.restricted, 'location')} conflicts with "
                f"{_ev(desc_worldwide or desc_africa or '', 'description')}",
            )
        if company.africa:  # African employer but non-African candidates only: odd, do not guess
            return EligibilityResult(Eligibility.UNCLEAR, _ev(loc.restricted, "location"))
        return EligibilityResult(Eligibility.RESTRICTED, _ev(loc.restricted, "location"))

    # 4. The location names Africa or an African country
    if loc.africa:
        if desc_restricted:  # explicit restrictive description conflicts with African location
            return EligibilityResult(
                Eligibility.UNCLEAR,
                f"{_ev(loc.africa, 'location')} conflicts with {_ev(desc_restricted, 'description')}",
            )
        remote = data.is_remote if data.is_remote is not None else loc.remote
        if remote or loc.africa_is_region:
            return EligibilityResult(Eligibility.OPEN_WORLDWIDE, _ev(loc.africa, "location"))
        return EligibilityResult(Eligibility.AFRICA_BASED, _ev(loc.africa, "location"))

    # 5. The location says worldwide
    if loc.worldwide:
        if desc_restricted:  # location and description disagree
            return EligibilityResult(
                Eligibility.UNCLEAR,
                f"{_ev(loc.worldwide, 'location')} conflicts with {_ev(desc_restricted, 'description')}",
            )
        return EligibilityResult(Eligibility.OPEN_WORLDWIDE, _ev(loc.worldwide, "location"))

    # 6. Employer or office in Africa
    if company.africa:
        if desc_restricted:
            return EligibilityResult(Eligibility.UNCLEAR, _ev(desc_restricted, "description"))
        return EligibilityResult(Eligibility.AFRICA_BASED, _ev(company.africa, "company location"))

    # 7. The title carries the signal ("SRE - Nairobi", "(Worldwide)")
    if title.negated_africa:  # the African place named in the title is excluded
        return EligibilityResult(
            Eligibility.UNCLEAR, _ev(title.negated_africa, "title") + " (excluded)"
        )
    if title.africa:
        remote = data.is_remote if data.is_remote is not None else title.remote
        label = (
            Eligibility.OPEN_WORLDWIDE
            if (remote or title.africa_is_region)
            else Eligibility.AFRICA_BASED
        )
        return EligibilityResult(label, _ev(title.africa, "title"))
    if title.worldwide and not desc_restricted:
        return EligibilityResult(Eligibility.OPEN_WORLDWIDE, _ev(title.worldwide, "title"))

    # 8. Explicit statements in the description (weakest evidence)
    if desc_africa and not desc_restricted:
        return EligibilityResult(Eligibility.OPEN_WORLDWIDE, _ev(desc_africa, "description"))
    if desc_worldwide and not desc_restricted:
        return EligibilityResult(Eligibility.OPEN_WORLDWIDE, _ev(desc_worldwide, "description"))
    if desc_restricted and not (desc_worldwide or desc_africa):
        return EligibilityResult(Eligibility.RESTRICTED, _ev(desc_restricted, "description"))

    return unclear
