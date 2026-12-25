"""``classify_role(title)``: the ONE place that decides a job's role and track.

Pure function: no database, no network, no Django. Every source calls it; adapters
never filter titles themselves.

How it decides (order matters):

1. Normalise the title (lowercase, punctuation to spaces, hyphen-compounds split).
2. BLOCK LIST first. Non-tech roles (civil engineers, sales, directors, recruiters,
   finance, designers, WordPress/Shopify/React Native gigs, AI research, ...) become
   ``Uncategorised`` before any positive rule can claim them.
3. POSITIVE RULES in priority order, most specific first (Security before Core before
   Data before Software, so "Cloud Security Engineer" is Security and "ML Platform
   Engineer" is MLOps).
4. Anything unmatched is ``Uncategorised``: hidden publicly, listed weekly for an admin
   to promote. The default is NEVER a DevOps-adjacent role (a past bug promoted every
   unmatched title to DevOps and let civil engineers into the digest).

All matching uses word boundaries, never bare substrings (the old PHP ``'eit '`` entry
matched inside unrelated words).

To fix a misclassified title: add the term to ``BLOCK_RULES`` (or a positive rule) here
and add the title to ``tests/golden_titles.py``. Never filter in a source adapter.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

UNCATEGORISED = "Uncategorised"


class Track(StrEnum):
    """Values match ``catalog.Job.Track`` (checked by a test)."""

    CORE = "core"
    SECURITY = "security"
    SOFTWARE = "software"
    DATA_AI = "data_ai"
    PRODUCT = "product"
    QA = "qa"


@dataclass(frozen=True)
class Classification:
    role_type: str
    track: Track | None  # None for Uncategorised: the pipeline decides what to store
    rule: str  # "block:<name>", "role:<name>" or "default": for audits and the weekly list

    @property
    def is_public(self) -> bool:
        return self.role_type != UNCATEGORISED


# ── Normalisation ─────────────────────────────────────────────────────────────

_SEPARATORS = re.compile(r"[^a-z0-9+#.\s]")  # keep + and # (c++, c#) and . (node.js)
_STRAY_DOT = re.compile(r"(?<![a-z0-9])\.|\.(?![a-z0-9])")
_SPACES = re.compile(r"\s+")


def normalize_title(title: str) -> str:
    """Lowercase, fold accents, turn punctuation into spaces. ``Full-Stack`` -> ``full stack``."""
    # Convert Unicode punctuation/symbol separators to spaces BEFORE ASCII folding so an
    # em/en dash or similar does not glue two words together (e.g. "DevOps—Engineer" must
    # not become one unclassifiable token). The intentional + # . & are preserved.
    preserved = set("+#.&")
    chars: list[str] = []
    for ch in title:
        category = unicodedata.category(ch)
        if (category.startswith("P") or category.startswith("S")) and ch not in preserved:
            chars.append(" ")
        else:
            chars.append(ch)
    text = "".join(chars)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    text = text.replace("&", " and ")
    text = _SEPARATORS.sub(" ", text)
    text = _STRAY_DOT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def _rx(*alternatives: str) -> re.Pattern[str]:
    """Compile alternatives with alphanumeric word boundaries (works next to + and #)."""
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(alternatives) + r")(?![a-z0-9])")


# ── Experience (title-only, conservative) ────────────────────────────────────

# "lead" is a seniority signal, but avoid common non-seniority phrases. The
# exclusion must follow EVERY lead form, not just the bare "lead": otherwise
# "Team Lead Generation Specialist" / "Technical Lead Capture Engineer" slip
# through via the compound form even though bare lead is correctly excluded.
_LEAD_NOT_SENIOR = r"(?!\s+(?:generation|gen|magnet|capture|nurtur\w+))"
_LEAD = re.compile(
    r"(?<![a-z0-9])(?:"
    r"team lead" + _LEAD_NOT_SENIOR + r"|"
    r"tech lead" + _LEAD_NOT_SENIOR + r"|"
    r"technical lead" + _LEAD_NOT_SENIOR + r"|"
    r"engineering lead" + _LEAD_NOT_SENIOR + r"|"
    r"lead" + _LEAD_NOT_SENIOR + r")(?![a-z0-9])"
)
_SENIOR = _rx(r"senior", r"sr", r"staff", r"principal")
_JUNIOR = _rx(r"junior", r"jr", r"intern", r"graduate", r"entry", r"associate")


def classify_experience(title: str | None) -> str:
    """Return the experience level implied by a job title.

    Conservative and title-only (no years data). Priority: lead > senior > junior.
    Returns one of ``"junior"``, ``"senior"``, ``"lead"``, ``"unspecified"``.
    Never infers ``mid``.
    """
    if not title or not title.strip():
        return "unspecified"
    norm = normalize_title(title)
    if _LEAD.search(norm):
        return "lead"
    if _SENIOR.search(norm):
        return "senior"
    if _JUNIOR.search(norm):
        return "junior"
    return "unspecified"


# ── 1. Block list (checked FIRST) ─────────────────────────────────────────────

BLOCK_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "non_software_engineering",
        _rx(
            r"(civil|electrical|mechanical|chemical|structural|mining|petroleum|geotechnical"
            r"|biomedical|hvac|marine|aerospace|automotive|manufacturing|industrial|process) "
            r"(engineer|engineering|technician|designer|drafter|supervisor)",
        ),
    ),
    (
        "sales_and_accounts",
        _rx(
            r"sales\w*",
            r"pre ?sales",
            r"business development",
            r"account(s)? (executive|manager|director|representative|rep|associate|lead)",
            r"(technical|key|strategic|enterprise|customer) account\w*",
            r"relationship manager",
            r"partnerships",
            r"solutions? consultant",
            r"client executive",
            r"account",
            r"bdr",
            r"revenue",
        ),
    ),
    (
        "executive_and_director",
        _rx(
            r"director",
            r"vice president",
            r"vp",
            r"svp",
            # "Head of ..." is not blocked here: "Head of DevOps"/"Head of Platform
            # Engineering" must still reach their keyword rules. Explicitly
            # nontechnical head roles fall through to the default (Uncategorised).
            r"chief",
            r"ceo",
            r"cto",
            r"coo",
            r"cfo",
        ),
    ),
    (
        "recruiting_and_hr",
        _rx(
            r"recruit\w*",
            r"talent acquisition",
            r"sourcer",
            r"headhunter",
            r"human resources",
            r"hr (manager|generalist|business partner|coordinator|assistant)",
        ),
    ),
    (
        "finance_oracle_sap",
        _rx(
            r"financ\w*",
            r"accountant",
            r"accounting",
            r"bookkeep\w*",
            r"controller",
            r"treasury",
            r"payroll",
            r"auditor",
            r"actuar\w*",
            r"sap",
            r"trader\w*",
            r"mortgage (originator|loan|processor|underwriter|broker)",
            r"tax (preparation|advisory|preparer|advisor|specialist)",
            r"brokerage intake",
            r"regulatory (associate|analyst|specialist|manager|affairs)",
            # Bare "Oracle" is also an employer (OCI roles are real DevOps jobs);
            # only the ERP/finance flavours are blocked.
            r"oracle (erp|financials?|finance|fusion|ebs|hcm|scm|epm|apps|functional|techno)",
        ),
    ),
    (
        "design",
        _rx(
            r"(web|graphic|ui|ux|ui ux|ux ui|product|visual|brand|interaction|motion|game"
            r"|interior|fashion) designer",
            r"designer",
            r"illustrator",
            r"animator",
            r"video editor",
        ),
    ),
    (
        "marketing_and_content",
        _rx(
            # Do not block engineering titles that merely mention a marketing
            # domain (e.g. "Software Engineer, Marketing AI & Automation").
            r"marketing (manager|lead|director|specialist|coordinator|analyst|associate"
            r"|executive|operations|communications|content|growth)",
            r"seo",
            r"copy ?writer",
            r"freelance writer",
            r"content (writer|creator|strategist|manager)",
            r"(growth|creative) (manager|specialist|strategist)",
            r"social media",
            r"community manager",
            r"public relations",
        ),
    ),
    (
        "cms_and_gig_platforms",
        _rx(r"wordpress", r"woocommerce", r"shopify", r"react native"),
    ),
    (
        "ai_research_and_data_work",
        _rx(
            r"(ai|ml|machine learning|deep learning|nlp|applied) research\w*",
            r"research (scientist|engineer|fellow|intern|associate|assistant|analyst)",
            r"researcher",
            r"data annotat\w*",
            r"annotator",
            r"ai trainer",
            r"ai prompt",
            r"agentic training",
            r"data label\w*",
            r"data entry",
        ),
    ),
    (
        "security_non_engineering",
        _rx(
            r"security (guard|officer|supervisor|inspector|agent|sales)",
            r"compliance (officer|manager|specialist|analyst|associate)",
            r"(it |security |internal )?audit\w*",
            r"risk (analyst|manager|officer)",
        ),
    ),
    (
        "other_non_tech",
        _rx(
            r"legal",
            r"paralegal",
            r"attorney",
            r"lawyer",
            r"nurse",
            r"teacher",
            r"tutor",
            r"driver",
            r"warehouse",
            r"cashier",
            r"receptionist",
            # Only block customer X when it is a support ROLE (followed by a
            # support-role word), so engineering titles that mention customer
            # support as a product domain (e.g. "Software Engineer, Customer
            # Support Platform") are not wrongly hidden. Bare customer roles
            # still fall through to ``Uncategorised`` via the default.
            r"customer (service|success|support|onboarding|happiness)\s+"
            r"(?:representative|rep|agent|specialist|manager|lead|associate"
            r"|team|engineer|analyst|coordinator|director|executive|advocate"
            r"|partner|consultant)",
            # Only block technical/customer support when it names a support ROLE
            # (followed by a support-role word), for the same reason as above.
            r"(technical|customer) support\s+"
            r"(?:representative|rep|agent|specialist|manager|lead|associate"
            r"|team|engineer|analyst|coordinator|director|executive|advocate"
            r"|partner|consultant)",
            r"support engineer",
            r"(help|service) desk",
            r"virtual assistant",
            r"administrative assistant",
            r"office assistant",
            r"project manager",
            r"program manager",
            r"engineering manager",
            r"screening manager",
            r"title processor",
            r"crm (lead|manager|specialist|analyst|administrator)",
            r"vip (lead|relationship)",
            r"data entry",
            r"translator",
        ),
    ),
]

# ── 2. Positive rules, in priority order ──────────────────────────────────────

ROLE_RULES: list[tuple[str, Track, str, re.Pattern[str]]] = [
    # (rule name, track, role_type, pattern)
    # Security first: DevSecOps and "Cloud Security Engineer" belong here, not Core.
    (
        "security",
        Track.SECURITY,
        "Security",
        _rx(
            r"dev ?sec ?ops",
            r"(cyber ?security|information security|infosec|application security|appsec"
            r"|product security|cloud security|network security|data security|platform security"
            r"|devops security|security) (engineer|engineering|architect|analyst|developer"
            r"|specialist|researcher|consultant)",
            r"(cyber ?security|information security|appsec|infosec)",
            r"pen ?test\w*",
            r"penetration test\w*",
            r"ethical hacker\w*",
            r"cyber ?defen[cs]e (engineer|analyst|architect|specialist)",
            r"(red|blue|purple) team\w*",
            r"offensive security",
            r"(detection|incident response|threat|vulnerability|malware) "
            r"(engineer|analyst|responder|hunter|researcher|management)",
            r"incident (response|responder)",
            r"threat (hunter|hunting|intelligence)",
            r"soc (analyst|engineer|lead)",
            r"grc (engineer|engineering|automation)",
            r"(security|compliance) automation",
        ),
    ),
    # Data & AI before Core/Software: "ML Platform Engineer" is MLOps, not Platform.
    (
        "mlops",
        Track.DATA_AI,
        "MLOps Engineer",
        _rx(r"ml ?ops", r"(ml|machine learning|ai) platform engineer\w*"),
    ),
    (
        "ml_engineer",
        Track.DATA_AI,
        "AI/ML Engineer",
        _rx(
            r"(machine learning|ml|ai|llm|genai|generative ai|deep learning|nlp"
            r"|computer vision) (engineer|developer|specialist|architect)",
            r"applied (scientist|ml|ai)",
        ),
    ),
    (
        "data_engineer",
        Track.DATA_AI,
        "Data Engineer",
        _rx(
            r"(big data|data|analytics|etl|elt|data platform|data warehouse|bi) "
            r"(engineer|engineering|developer|architect)",
            r"analytics engineer\w*",
        ),
    ),
    ("data_scientist", Track.DATA_AI, "Data Scientist", _rx(r"data scientist\w*")),
    (
        "data_analyst",
        Track.DATA_AI,
        "Data Analyst",
        _rx(
            r"data analyst\w*",
            r"(bi|business intelligence|analytics|reporting) analyst",
            r"business intelligence",
        ),
    ),
    # Core
    (
        "sre",
        Track.CORE,
        "SRE",
        _rx(r"site reliability", r"sre", r"reliability (engineer|engineering)"),
    ),
    (
        "devops",
        Track.CORE,
        "DevOps Engineer",
        _rx(r"dev ?ops", r"(release|build) (engineer|and release)", r"ci ?cd"),
    ),
    (
        "platform",
        Track.CORE,
        "Platform Engineering",
        _rx(
            r"platform (engineer|engineering|architect|developer)",
            r"(kubernetes|k8s|openshift) (engineer|administrator|admin|developer|specialist)",
            # Legacy PHP mapped DevEx / internal-tools roles to Platform Engineering.
            # Require a technical-role suffix so "Developer Experience Product
            # Manager" reaches the Product rule instead of Platform Engineering.
            r"developer experience(?=\s*(?:engineer|developer|architect|specialist"
            r"|lead|admin|administrator|analyst|coordinator|consultant|$))",
            r"developer productivity(?=\s*(?:engineer|developer|architect|specialist"
            r"|lead|admin|administrator|analyst|coordinator|consultant|$))",
            r"devex engineer",
            r"internal tools engineer",
            r"internal developer platform",
        ),
    ),
    (
        "cloud_architect",
        Track.CORE,
        "Cloud Architect",
        _rx(
            r"(cloud|aws|azure|gcp|google cloud|infrastructure) (solutions? )?architect",
            r"solutions? architect",
            r"(cloud|aws|azure|gcp) consultant",
        ),
    ),
    (
        "cloud_engineer",
        Track.CORE,
        "Cloud Engineer",
        _rx(
            r"(cloud|aws|azure|gcp|google cloud) (engineer|engineering|developer|administrator"
            r"|admin|operations|ops|specialist)",
        ),
    ),
    (
        "infrastructure",
        Track.CORE,
        "Infrastructure Engineer",
        _rx(
            r"infrastructure (engineer|engineering|developer|specialist|automation|administrator)",
            r"(terraform|iac) engineer",
            r"infrastructure as code",
        ),
    ),
    (
        "sysadmin",
        Track.CORE,
        "Sysadmin",
        _rx(
            r"sys ?admin\w*",
            r"systems? administrator\w*",
            r"(linux|unix|windows|server|network) (administrator|admin)",
        ),
    ),
    # QA before Software: "Software Engineer in Test" is QA.
    (
        "qa",
        Track.QA,
        "QA Engineer",
        _rx(
            r"qa",
            r"sdet",
            r"quality (assurance|engineer|engineering)",
            r"(test|testing) (automation|engineer|analyst|lead)",
            r"(software|automation) (test|tester|engineer in test)",
            r"test automation",
        ),
    ),
    # Product
    (
        "product",
        Track.PRODUCT,
        "Product Manager",
        _rx(r"product (manager|owner)", r"(technical|tech) pm", r"technical product manager"),
    ),
    # Software
    ("fullstack", Track.SOFTWARE, "Full-Stack Engineer", _rx(r"full ?stack\w*")),
    (
        "mobile",
        Track.SOFTWARE,
        "Mobile Engineer",
        _rx(
            r"mobile (developer|engineer|application|app)\w*",
            r"(android|ios|flutter|swift|kotlin multiplatform) (developer|engineer)",
        ),
    ),
    (
        "frontend",
        Track.SOFTWARE,
        "Frontend Engineer",
        _rx(
            r"front ?end\w*",
            r"ui engineer",
            r"(react|vue(\.| )?js|vue|angular|svelte|next(\.| )?js|javascript|typescript|web) (developer|engineer)",
        ),
    ),
    (
        "backend",
        Track.SOFTWARE,
        "Backend Engineer",
        _rx(
            r"back ?end\w*",
            r"(python|java|go|golang|rust|ruby|ruby on rails|rails|php|node(\.| )?js|nodejs|node"
            r"|django|laravel|net|c#|c\+\+|scala|kotlin|elixir|clojure|api|django rest|fastapi"
            r"|spring|symfony) (developer|engineer|programmer)",
        ),
    ),
    (
        "software",
        Track.SOFTWARE,
        "Software Engineer",
        _rx(r"software (engineer|developer|development engineer|architect)", r"programmer"),
    ),
]


# ── Public API ────────────────────────────────────────────────────────────────


def classify_role(title: str | None) -> Classification:
    """Classify a job title. Never raises; unknown input is ``Uncategorised``."""
    normalized = normalize_title(title or "")
    if not normalized:
        return Classification(UNCATEGORISED, None, "default:empty")

    for name, pattern in BLOCK_RULES:
        if pattern.search(normalized):
            return Classification(UNCATEGORISED, None, f"block:{name}")

    for name, track, role, pattern in ROLE_RULES:
        if pattern.search(normalized):
            return Classification(role, track, f"role:{name}")

    return Classification(UNCATEGORISED, None, "default")
