import pytest

from apps.catalog.models import Job
from apps.ingest.eligibility import Eligibility, EligibilityInput, EligibilityResult, evaluate

AB, OW, UN, RE = (
    Eligibility.AFRICA_BASED,
    Eligibility.OPEN_WORLDWIDE,
    Eligibility.UNCLEAR,
    Eligibility.RESTRICTED,
)


def label(**fields: object) -> Eligibility:
    return evaluate(EligibilityInput(**fields)).label  # type: ignore[arg-type]


# (location, is_remote, expected). Remotive jobs are all remote, so is_remote=True there.
LOCATION_CASES = [
    # worldwide wording
    ("Worldwide", True, OW),
    ("Anywhere", True, OW),
    ("Remote - Anywhere in the world", True, OW),
    ("Global", True, OW),
    ("Work from anywhere", None, OW),
    ("WORLDWIDE", None, OW),
    # names Africa or an African country: open to Africa-based candidates
    ("Africa", True, OW),
    ("Sub-Saharan Africa", True, OW),
    ("East Africa", None, OW),
    ("Kenya", True, OW),
    ("Remote, Nigeria", None, OW),
    ("South Africa", True, OW),
    ("Egypt, Morocco, Tunisia", True, OW),
    ("USA, Canada, Kenya", True, OW),  # mixed list that includes Africa is eligible
    ("Europe / Africa", True, OW),
    # an office in an African place
    ("Nairobi, Kenya", False, AB),
    ("Lagos, Nigeria", False, AB),
    ("Cape Town", None, AB),
    ("Kigali, Rwanda (onsite)", None, AB),
    ("Côte d'Ivoire", False, AB),
    # only non-African places named
    ("USA", True, RE),
    ("US only", True, RE),
    ("United States", True, RE),
    ("U.S.A. only", None, RE),
    ("UK", True, RE),
    ("Europe", True, RE),
    ("EU timezones", True, RE),
    ("Canada, USA", True, RE),
    ("Remote - US time zones", True, RE),
    ("Americas", True, RE),
    ("India", True, RE),
    ("APAC", True, RE),
    ("Papua New Guinea", True, RE),  # 'guinea' must not read as African
    ("Anywhere in the US", True, RE),  # 'anywhere' followed by a place is not worldwide
    ("Anywhere in Europe", True, RE),
    # no signal, ambiguous or conflicting: Unclear
    ("", None, UN),
    ("Remote", True, UN),
    ("Flexible", None, UN),
    ("EMEA", True, UN),  # contains Africa but does not name it
    ("MENA", True, UN),
    ("UTC+3 +/- 3 hours", True, UN),
    ("International", True, UN),
    ("Worldwide, US only", True, UN),  # contradiction
    ("Worldwide except Kenya", True, UN),  # the African place is excluded
    ("Worldwide, excluding Africa", True, UN),
    ("Not available in Nigeria", None, UN),
    # negated non-African places say nothing against Africa
    ("Anywhere (excluding US)", True, OW),
    ("Worldwide except the US", True, OW),
    ("Not US based", True, UN),
    ("No US applicants", True, UN),
    ("Remote, not in Europe", True, UN),
    # timezone overlap is not residency
    ("Remote (CET +/- 3h)", True, UN),
    ("EST timezone", True, UN),
    ("UTC-5 to UTC+2", True, UN),
    ("Europe, Middle East, Africa", True, OW),
    ("Remote, Kenya or Uganda", True, OW),
    ("Georgia", True, UN),  # not in the restricted list on purpose (also a US state)
    ("Niger", True, OW),  # a country; and 'nigeria' must not match inside it
]


@pytest.mark.parametrize(("location", "is_remote", "expected"), LOCATION_CASES)
def test_location_field(location: str, is_remote: bool | None, expected: Eligibility) -> None:
    result = evaluate(EligibilityInput(location=location, is_remote=is_remote))
    assert result.label == expected, f"{location!r} -> {result}"


def test_every_non_unclear_label_carries_evidence_naming_its_field() -> None:
    for location, is_remote, expected in LOCATION_CASES:
        result = evaluate(EligibilityInput(location=location, is_remote=is_remote))
        if expected in {AB, OW, RE}:
            assert result.evidence.endswith("in location"), (location, result)
        if expected == UN and location == "":
            assert result.evidence == ""


def test_evidence_quotes_the_matched_phrase() -> None:
    result = evaluate(EligibilityInput(location="Remote - Kenya", is_remote=True))
    assert result == EligibilityResult(OW, '"kenya" in location')


def test_evidence_never_spans_a_comma() -> None:
    result = evaluate(EligibilityInput(location="Europe, Middle East, Africa", is_remote=True))
    assert result.evidence == '"africa" in location'  # not the stitched "east africa"


def test_remote_word_in_location_makes_an_african_country_open_not_based() -> None:
    assert label(location="Remote - Kenya") == OW
    assert label(location="Nairobi, Kenya") == AB
    assert label(location="Nairobi, Kenya", is_remote=True) == OW


def test_employer_in_africa_when_location_gives_no_signal() -> None:
    result = evaluate(EligibilityInput(location="Remote", company_location="Nairobi, Kenya"))
    assert result == EligibilityResult(AB, '"nairobi" in company location')


def test_restricted_location_beats_an_african_employer_only_as_unclear() -> None:
    assert label(location="USA only", company_location="Lagos, Nigeria") == UN


def test_title_signals() -> None:
    assert label(title="Site Reliability Engineer - Nairobi") == AB
    assert label(title="DevOps Engineer (Remote, Africa)") == OW
    assert label(title="Platform Engineer (Worldwide)") == OW
    assert label(title="Platform Engineer (USA)") == UN  # titles never make a job Restricted


def test_negation_with_punctuation_is_still_a_negation() -> None:
    # Punctuation between the negation and the African place must not bypass it.
    assert label(location="Worldwide except: Kenya") == UN
    assert label(location="Worldwide except: Kenya", is_remote=True) == UN
    assert label(location="Not available, in Nigeria") == UN


def test_negated_africa_city_is_unclear() -> None:
    # City-level African exclusions must be recognized as negations, not treated
    # as African eligibility signals.
    assert label(location="Worldwide except Nairobi") == UN
    assert label(location="Worldwide except: Nairobi") == UN
    assert label(location="DevOps Engineer - Worldwide except Lagos") == UN
    assert label(title="DevOps Engineer - Worldwide except Lagos") == UN


def test_restricted_location_conflicts_with_worldwide_description() -> None:
    # Location says restricted but the description explicitly says worldwide: conflict.
    result = evaluate(
        EligibilityInput(location="USA only", description="We hire worldwide and offer equity.")
    )
    assert result.label == UN and "conflicts" in result.evidence


def test_african_location_conflicts_with_restrictive_description() -> None:
    # Location names Africa but the description restricts to a non-African country: conflict.
    result = evaluate(EligibilityInput(location="Kenya", description="US residents only."))
    assert result.label == UN and "conflicts" in result.evidence


def test_negated_africa_in_title_is_unclear() -> None:
    # An African place named in the title but excluded by a negation is Unclear.
    assert label(title="DevOps Engineer - Worldwide except Kenya") == UN
    assert label(title="DevOps Engineer - Worldwide except: Kenya") == UN


def test_description_is_a_weaker_second_opinion() -> None:
    assert label(location="Remote", description="We hire globally and offer equity.") == OW
    assert label(location="Remote", description="Open to candidates based in Africa.") == OW
    assert (
        label(location="Remote", description="Applicants must be located in the United States.")
        == RE
    )
    assert label(location="Remote", description="US residents only.") == RE
    assert label(location="Remote", description="Must be authorized to work in the US.") == RE
    # a passing mention is NOT evidence
    assert label(location="Remote", description="Our US office is in Austin; we love Kenya.") == UN
    assert label(location="Remote", description="Africa is a big continent.") == UN


def test_location_and_description_conflict_is_unclear() -> None:
    result = evaluate(
        EligibilityInput(
            location="Worldwide", description="You must be located in the United States."
        )
    )
    assert result.label == UN and "conflicts" in result.evidence


def test_african_employer_with_restrictive_description_is_unclear() -> None:
    assert label(company_location="Accra, Ghana", description="US residents only.") == UN


def test_never_raises_and_caps_evidence() -> None:
    assert evaluate(EligibilityInput()).label == UN
    huge = "worldwide " * 5000
    assert len(evaluate(EligibilityInput(location=huge)).evidence) <= 300
    assert EligibilityResult(OW, "x" * 500).evidence.endswith("...")
    assert len(EligibilityResult(OW, "x" * 500).evidence) == 300


def test_labels_match_the_database_choices() -> None:
    assert {e.value for e in Eligibility} == set(Job.Eligibility.values)
