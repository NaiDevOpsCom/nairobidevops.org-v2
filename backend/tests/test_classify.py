import pytest

from apps.catalog.models import Job
from apps.ingest.classify import (
    BLOCK_RULES,
    ROLE_RULES,
    UNCATEGORISED,
    Classification,
    Track,
    classify_experience,
    classify_role,
    normalize_title,
)
from tests import golden_titles as golden


@pytest.mark.parametrize(("title", "expected"), golden.ALL)
def test_golden_titles(title: str, expected: str) -> None:
    result = classify_role(title)
    assert result.role_type == expected, f"{title!r} -> {result.role_type} ({result.rule})"


def test_golden_set_is_big_enough_and_has_no_duplicates() -> None:
    titles = [title for title, _ in golden.ALL]
    assert len(titles) >= 120
    non_empty = [t.strip().lower() for t in titles if t.strip()]
    assert len(non_empty) == len(set(non_empty)), "duplicate golden titles"


def test_golden_accuracy_meets_the_prd_bar() -> None:
    """PRD section 13: classifier accuracy above 95% on the golden set."""
    hits = sum(classify_role(t).role_type == expected for t, expected in golden.ALL)
    assert hits / len(golden.ALL) > 0.95


def test_reviewed_real_titles_have_valid_labels_and_no_duplicates() -> None:
    valid_roles = {UNCATEGORISED, *(role for _, _, role, _ in ROLE_RULES)}
    keys = [t.strip().lower() for t, _ in golden.REVIEWED_REAL_TITLES]
    assert len(keys) == len(set(keys)), "duplicate reviewed real titles"
    for title, label in golden.REVIEWED_REAL_TITLES:
        assert title.strip(), "empty reviewed title"
        assert label in valid_roles, f"{title!r} has an unknown reviewed role {label!r}"


def test_at_least_100_real_titles_are_hand_reviewed() -> None:
    """PRD FR-K6 and L05B acceptance: 100 real titles with reviewed labels."""
    assert len(golden.REVIEWED_REAL_TITLES) >= 100


def test_block_list_is_checked_before_any_positive_rule() -> None:
    for title in ("Sales Engineer - DevOps tooling", "Director of Site Reliability Engineering"):
        result = classify_role(title)
        assert result.role_type == UNCATEGORISED and result.rule.startswith("block:")


def test_customer_support_block_requires_support_role() -> None:
    # customer X is only blocked when it names a support ROLE, so engineering
    # titles that mention customer support as a product domain are not hidden.
    result = classify_role("Software Engineer - Customer Support Platform")
    assert result.role_type == "Software Engineer", result
    # Support roles are still blocked.
    assert classify_role("Customer Support Specialist").role_type == UNCATEGORISED
    assert classify_role("Customer Success Manager").role_type == UNCATEGORISED
    assert classify_role("Customer Happiness Advocate").role_type == UNCATEGORISED


def test_devex_requires_technical_role_suffix() -> None:
    # developer experience / productivity followed by a non-technical role must
    # not claim Platform Engineering before the Product rule.
    assert classify_role("Developer Experience Product Manager").role_type == "Product Manager"
    assert classify_role("Developer Productivity Product Manager").role_type == "Product Manager"
    # Technical suffixes still map to Platform Engineering.
    assert classify_role("Developer Experience Engineer").role_type == "Platform Engineering"
    assert classify_role("Developer Productivity Engineer").role_type == "Platform Engineering"


def test_default_is_uncategorised_never_a_devops_role() -> None:
    result = classify_role("Chief Happiness Wizard")
    assert result == Classification(UNCATEGORISED, None, "block:executive_and_director")
    result = classify_role("Underwater Basket Weaver")
    assert result == Classification(UNCATEGORISED, None, "default")
    assert not result.is_public


@pytest.mark.parametrize("title", [None, "", "   ", "\n\t"])
def test_empty_input_never_raises(title: str | None) -> None:
    assert classify_role(title).role_type == UNCATEGORISED


def test_word_boundaries_not_substrings() -> None:
    # "sre" inside a word, "qa" inside a word, "sap" inside a word, "eit " endings
    for title in (
        "Misreading Coordinator",
        "Aqaba Port Coordinator",
        "Sapphire Jeweller",
        "Zeit Operator",
    ):
        assert classify_role(title).role_type == UNCATEGORISED, title


def test_normalisation() -> None:
    assert normalize_title("Full-Stack  Engineer (Node.js)") == "full stack engineer node.js"
    assert normalize_title("C++ / C# Developer") == "c++ c# developer"
    assert normalize_title("Sr. SRE") == "sr sre"
    assert normalize_title("Ingénieur DevOps") == "ingenieur devops"
    assert normalize_title("R&D Engineer") == "r and d engineer"


def test_tracks_match_the_database_choices() -> None:
    assert {t.value for t in Track} == set(Job.Track.values)


def test_every_positive_rule_has_a_unique_name_and_a_track() -> None:
    names = [name for name, *_ in ROLE_RULES]
    assert len(names) == len(set(names))
    assert len({name for name, _ in BLOCK_RULES}) == len(BLOCK_RULES)
    for _, track, role, _ in ROLE_RULES:
        assert isinstance(track, Track) and role != UNCATEGORISED


def test_public_results_always_carry_a_track() -> None:
    for title, _ in golden.ALL:
        result = classify_role(title)
        assert (result.track is None) == (not result.is_public), title


def test_long_titles_are_fast_and_safe() -> None:
    nasty = "devops " * 2000 + "!" * 5000
    assert classify_role(nasty).role_type == "DevOps Engineer"


@pytest.mark.parametrize(("title", "expected"), golden.EXPERIENCE_GOLDEN)
def test_experience_golden_titles(title: str, expected: str) -> None:
    assert classify_experience(title) == expected


def test_experience_defaults_to_unspecified_and_never_mid() -> None:
    assert classify_experience(None) == "unspecified"
    assert classify_experience("") == "unspecified"
    assert classify_experience("Mid-level Backend Engineer") == "unspecified"
    assert classify_experience("Cloud Engineer II") == "unspecified"


def test_experience_priority_and_word_boundaries() -> None:
    # lead wins over other tokens if present as a lead role
    assert classify_experience("Lead Senior Engineer") == "lead"
    # senior/junior detected
    assert classify_experience("Senior Civil Engineer") == "senior"
    assert classify_experience("Junior Engineer") == "junior"
    # negative / substring traps
    assert classify_experience("Leadership Coach") == "unspecified"
    assert classify_experience("Lead Generation Specialist") == "unspecified"
    assert classify_experience("Team Leaderboard Engineer") == "unspecified"


def test_experience_lead_exclusion_applies_to_every_lead_form() -> None:
    """PR #657: non-seniority 'lead' phrases must not slip through a compound form."""
    for title in (
        "Lead Generation Specialist",
        "Lead Nurturing Specialist",
        "Team Lead Generation Specialist",
        "Technical Lead Capture Engineer",
        "Tech Lead Magnet Engineer",
        "Engineering Lead Gen Specialist",
    ):
        assert classify_experience(title) == "unspecified", title


def test_experience_valid_lead_forms_and_priority() -> None:
    """Compound lead forms stay lead, and lead outranks a senior token."""
    for title in (
        "Team Lead",
        "Tech Lead",
        "Technical Lead",
        "Engineering Lead",
        "Senior Lead DevOps",
    ):
        assert classify_experience(title) == "lead", title
