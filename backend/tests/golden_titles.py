"""Golden set for ``classify_role`` (Task Plan L5).

Each entry is (title, expected role_type). Titles are grouped by what they prove.
Add every misclassification you find here BEFORE fixing the rule, so it can never
come back. ``Uncategorised`` means hidden from the public listing.

Also includes ``EXPERIENCE_GOLDEN`` for ``classify_experience`` (title-only, no years).
"""

U = "Uncategorised"

# Past bugs and traps named in the task plan and the brief
REGRESSIONS: list[tuple[str, str]] = [
    ("Civil Engineer", U),  # let civil engineers into the digest
    ("Senior Civil Engineer - Roads", U),
    ("Sales Engineer", U),  # "engineer" must not rescue a sales title
    ("Sales Engineer - Cloud Security", U),  # block list beats the Security rule
    ("Pre-Sales Solutions Architect", U),
    ("Technical Account Manager - AWS", U),
    ("Director of Engineering", U),
    ("Director, Platform Engineering", U),  # block list beats the Platform rule
    ("VP of Infrastructure", U),
    ("AI Research Scientist", U),
    ("Machine Learning Research Engineer", U),
    ("Oracle Finance Analyst", U),
    ("Oracle ERP Functional Consultant", U),
    ("SAP Basis Consultant", U),
    ("Shopify Developer", U),
    ("WordPress Developer", U),
    ("React Native Developer", U),  # React Native gigs are out of scope
    ("Senior React Native Engineer (Mobile)", U),
    ("Web Designer", U),
    ("UI/UX Designer", U),
    ("Product Designer", U),
    ("Kuweit Operations Associate", U),  # old bare 'eit ' substring must not match anything
    ("Meeting Room Coordinator", U),
    ("Marketing Manager", U),
    ("Product Marketing Manager", U),  # not a Product Manager
    ("Technical Recruiter", U),
    ("Security Guard", U),
    ("Security Sales Executive", U),
    ("IT Auditor", U),
    ("Compliance Officer", U),
    ("Data Entry Clerk", U),
    ("Data Annotation Specialist", U),
    ("AI Trainer", U),
]

# Oracle is also an employer: its cloud roles are real DevOps jobs
ORACLE_IS_NOT_ALWAYS_FINANCE: list[tuple[str, str]] = [
    ("OCI DevOps Engineer", "DevOps Engineer"),
    ("Site Reliability Engineer - Oracle Cloud", "SRE"),
]

CORE: list[tuple[str, str]] = [
    ("DevOps Engineer", "DevOps Engineer"),
    ("Senior DevOps Engineer", "DevOps Engineer"),
    ("Dev-Ops Engineer", "DevOps Engineer"),
    ("Sr. DevOps Engineer (Remote)", "DevOps Engineer"),
    ("DevOps Engineer - Kubernetes & Terraform", "DevOps Engineer"),
    ("Release Engineer", "DevOps Engineer"),
    ("Build and Release Engineer", "DevOps Engineer"),
    ("Site Reliability Engineer", "SRE"),
    ("SRE", "SRE"),
    ("Senior SRE - Payments", "SRE"),
    ("Site-Reliability Engineer II", "SRE"),
    ("Reliability Engineer, Core Infrastructure", "SRE"),
    ("Platform Engineer", "Platform Engineering"),
    ("Staff Platform Engineer", "Platform Engineering"),
    ("Kubernetes Engineer", "Platform Engineering"),
    ("Platform Reliability Engineer", "SRE"),  # reliability engineering is SRE work
    ("Automation Engineer", U),  # too ambiguous (QA? infra? manufacturing?): admin decides
    ("Cloud Architect", "Cloud Architect"),
    ("AWS Solutions Architect", "Cloud Architect"),
    ("Azure Cloud Architect", "Cloud Architect"),
    ("GCP Architect", "Cloud Architect"),
    ("Cloud Engineer", "Cloud Engineer"),
    ("AWS Cloud Engineer", "Cloud Engineer"),
    ("Azure Administrator", "Cloud Engineer"),
    ("Cloud Operations Engineer", "Cloud Engineer"),
    ("Infrastructure Engineer", "Infrastructure Engineer"),
    ("Senior Infrastructure Engineer (Terraform)", "Infrastructure Engineer"),
    ("Infrastructure Automation Engineer", "Infrastructure Engineer"),
    ("Sysadmin", "Sysadmin"),
    ("Linux Systems Administrator", "Sysadmin"),
    ("System Administrator", "Sysadmin"),
    ("Windows Server Administrator", "Sysadmin"),
]

SECURITY: list[tuple[str, str]] = [
    ("Security Engineer", "Security"),
    ("Cloud Security Engineer", "Security"),
    ("DevSecOps Engineer", "Security"),
    ("Dev-Sec-Ops Lead Engineer", "Security"),
    ("Application Security Engineer", "Security"),
    ("AppSec Engineer", "Security"),
    ("Product Security Engineer", "Security"),
    ("Penetration Tester", "Security"),
    ("Pentester", "Security"),
    ("Red Team Operator", "Security"),
    ("Offensive Security Engineer", "Security"),
    ("Detection Engineer", "Security"),
    ("Incident Response Analyst", "Security"),
    ("SOC Analyst - Tier 2", "Security"),
    ("Security Analyst", "Security"),
    ("Threat Hunter", "Security"),
    ("Vulnerability Management Engineer", "Security"),
    ("Cybersecurity Engineer", "Security"),
    ("Information Security Analyst", "Security"),
    ("GRC Engineer", "Security"),
    ("GRC Automation Specialist", "Security"),
    ("GRC Analyst", U),  # GRC only counts when the title says engineer or automation
]

SOFTWARE: list[tuple[str, str]] = [
    ("Backend Engineer", "Backend Engineer"),
    ("Back-End Developer", "Backend Engineer"),
    ("Senior Python Developer", "Backend Engineer"),
    ("Golang Engineer", "Backend Engineer"),
    ("Node.js Developer", "Backend Engineer"),
    ("Java Engineer", "Backend Engineer"),
    ("Django Developer", "Backend Engineer"),
    ("C++ Developer", "Backend Engineer"),
    (".NET Developer", "Backend Engineer"),
    ("Frontend Engineer", "Frontend Engineer"),
    ("Front-end Developer (React)", "Frontend Engineer"),
    ("React Developer", "Frontend Engineer"),
    ("UI Engineer", "Frontend Engineer"),
    ("Vue.js Developer", "Frontend Engineer"),
    ("Full Stack Engineer", "Full-Stack Engineer"),
    ("Full-Stack Developer (Node/React)", "Full-Stack Engineer"),
    ("Fullstack Software Engineer", "Full-Stack Engineer"),
    ("Mobile Developer", "Mobile Engineer"),
    ("Android Developer", "Mobile Engineer"),
    ("iOS Engineer", "Mobile Engineer"),
    ("Flutter Developer", "Mobile Engineer"),
    ("Software Engineer", "Software Engineer"),
    ("Senior Software Developer", "Software Engineer"),
]

DATA_AI: list[tuple[str, str]] = [
    ("Machine Learning Engineer", "AI/ML Engineer"),
    ("ML Engineer", "AI/ML Engineer"),
    ("AI Engineer", "AI/ML Engineer"),
    ("LLM Engineer", "AI/ML Engineer"),
    ("MLOps Engineer", "MLOps Engineer"),
    ("ML Platform Engineer", "MLOps Engineer"),
    ("Data Engineer", "Data Engineer"),
    ("Senior Data Engineer (Spark)", "Data Engineer"),
    ("Analytics Engineer", "Data Engineer"),
    ("ETL Developer", "Data Engineer"),
    ("Data Platform Engineer", "Data Engineer"),
    ("Data Scientist", "Data Scientist"),
    ("Senior Data Scientist - Pricing", "Data Scientist"),
    ("Data Analyst", "Data Analyst"),
    ("Business Intelligence Analyst", "Data Analyst"),
    ("BI Analyst", "Data Analyst"),
]

PRODUCT_AND_QA: list[tuple[str, str]] = [
    ("Product Manager", "Product Manager"),
    ("Senior Product Manager, Payments", "Product Manager"),
    ("Technical Product Manager", "Product Manager"),
    ("Product Owner", "Product Manager"),
    ("Technical PM", "Product Manager"),
    ("QA Engineer", "QA Engineer"),
    ("QA Automation Engineer", "QA Engineer"),
    ("SDET", "QA Engineer"),
    ("Software Engineer in Test", "QA Engineer"),
    ("Test Automation Engineer", "QA Engineer"),
    ("Quality Assurance Engineer", "QA Engineer"),
]

# Not in scope or too ambiguous to guess: hidden, listed weekly for an admin to promote
UNCATEGORISED: list[tuple[str, str]] = [
    ("", U),
    ("   ", U),
    ("Network Engineer", U),  # legacy PHP said Sysadmin; still too ambiguous for v2
    ("Systems Engineer", U),  # legacy PHP said Sysadmin; still too ambiguous for v2
    ("Solutions Engineer", U),
    ("Engineering Manager", U),
    ("Customer Success Engineer", U),
    ("Technical Writer", U),
    ("Office Manager", U),
    ("Truck Driver", U),
    ("Registered Nurse", U),
    ("Content Writer", U),
    ("Mechanical Engineer", U),
    ("Electrical Engineer", U),
    ("Account Executive", U),
    ("Financial Analyst", U),
    ("Accountant", U),
    ("Research Scientist", U),
    ("Graphic Designer", U),
    ("HR Generalist", U),
]

# Titles handled specially by the legacy PHP ``mapRoleType()`` (recovered from
# git history: 8a454ad:backend/helpers.php and
# 8a454ad:backend/tests/Helpers/HelpersTest.php). Expectations follow the v2 PRD
# taxonomy, not the old PHP return strings: e.g. "Kubernetes Engineer" is now
# Platform Engineering, "Senior Web Developer" is Frontend Engineer, and generic
# "Staff Engineer" / "Network Engineer" stay Uncategorised. Every title is here
# BEFORE the matching rule change so a regression can never come back.
LEGACY_PHP_PORT: list[tuple[str, str]] = [
    # Old hard-block cases (isNonTechRole / mapRoleType regression guards).
    # Titles already present in other groups (e.g. WordPress Developer,
    # Technical Recruiter, DevSecOps Engineer) are not repeated here.
    ("EIT - Civil - Anchorage, AK", U),
    ("Licensed Civil Engineer - Site Design", U),
    ("Electrical Engineer - Tonawanda, NY", U),
    ("Senior Mechanical Engineer", U),
    ("Process Engineer", U),
    ("Sales Engineer (Remote, US Based)", U),
    ("Director of Strategic Accounts", U),
    ("Senior Account Manager", U),
    ("Relationship Manager", U),
    ("Partnerships Manager", U),
    ("Solutions Consultant", U),
    ("Customer Success Manager", U),
    ("Customer Support Specialist", U),
    ("Oracle Cloud Finance Manager", U),
    ("SAP Finance Consultant", U),
    ("Freelance Web Designer", U),
    ("Senior Graphic Designer", U),
    ("AI Research Engineer", U),
    ("Research Scientist, NLP", U),
    ("Senior Shopify Web Developer", U),
    ("Senior React Native Developer", U),
    ("Project Manager", U),
    ("Operations Specialist", U),
    ("Staff Engineer", U),  # legacy: Cloud Architect; too generic for v2
    # Old positive buckets, mapped to the current role names
    ("Cloud Security Architect", "Security"),
    ("Ethical Hacker", "Security"),
    ("Solutions Architect", "Cloud Architect"),
    ("Cloud Consultant", "Cloud Architect"),
    ("Developer Experience Engineer", "Platform Engineering"),
    ("Developer Productivity Engineer", "Platform Engineering"),
    ("Devex Engineer", "Platform Engineering"),
    ("Internal Tools Engineer", "Platform Engineering"),
    ("Java/DevOps Senior Pipelines CI/CD y Docker", "DevOps Engineer"),
    ("React Engineer", "Frontend Engineer"),
    ("Senior Web Developer", "Frontend Engineer"),  # legacy: Backend Engineer
]

# Real titles from the live Remotive API and We Work Remotely RSS feed, hand-
# reviewed against the PRD v2 taxonomy (L05B / FR-K6, reviewed 2026-12-24).
# Company prefixes in WWR RSS titles were stripped; all other title text is kept
# verbatim so these prove robustness against real-world punctuation and noise.
# Every entry is a human-reviewed label, NOT the classifier output.
REVIEWED_REAL_TITLES: list[tuple[str, str]] = [
    ("Senior React Full-stack Developer", "Full-Stack Engineer"),
    ("Relentlessly Curious Payments Operations Specialist", "Uncategorised"),
    ("Tech Lead Full-Stack Rails Engineer", "Full-Stack Engineer"),
    ("Remote Office Assistant", "Uncategorised"),
    ("Customer Service Representative", "Uncategorised"),
    ("Inside Sales Contractor", "Uncategorised"),
    ("Tier III Service Desk Engineer", "Uncategorised"),
    ("US Remote Patient Care Advocate (Customer Service)", "Uncategorised"),
    ("Freelance Writer", "Uncategorised"),
    ("Freelance Copywriter", "Uncategorised"),
    ("Full-Stack Developer", "Full-Stack Engineer"),
    ("WordPress Theme & Plugin Developer", "Uncategorised"),
    ("Senior PHP Developer, AI-assisted (part-time contract)", "Backend Engineer"),
    ("Motion Designer", "Uncategorised"),
    ("Python Coding AI Trainer", "Uncategorised"),
    ("Part Time: Growth & Marketing Manager", "Uncategorised"),
    ("Head of Marketing & Communications", "Uncategorised"),
    ("Healthcare Sales Specialist", "Uncategorised"),
    ("Copy Writer", "Uncategorised"),
    ("Online English Teacher", "Uncategorised"),
    ("Customer Onboarding Specialist for Company Incorporations (Full Time)", "Uncategorised"),
    ("Head of Communications", "Uncategorised"),
    ("Senior / Staff Threat Intelligence Analyst, Hacks", "Security"),
    ("Podcast Distribution & Growth Manager", "Uncategorised"),
    ("Enterprise Sales Development Representative", "Uncategorised"),
    ("Entry-Level Account Manager", "Uncategorised"),
    ("Remote Inside Sales", "Uncategorised"),
    ("Inside Sales - Account Executive", "Uncategorised"),
    ("Remote Data Entry Clerk", "Uncategorised"),
    ("Senior Independent AI Engineer / Architect", "AI/ML Engineer"),
    ("Senior Independent Software Developer ($90-$170/hr)", "Software Engineer"),
    ("Senior Shopify Developer (Remote + Flexible)", "Uncategorised"),
    ("FT/PT Remote AI Prompt Engineering & Evaluation - Will Train", "Uncategorised"),
    ("Sales Development Representative (SDR) – Fintech", "Uncategorised"),  # noqa: RUF001
    ("Full-Time Video Editor (Remote, Overseas)", "Uncategorised"),
    (
        "AI Drama Creative Strategist - $3K-$10K/mo Base + % of Ad Spend + Uncapped Bonuses",
        "Uncategorised",
    ),
    ("Intuit TurboTax, Customer Support Representative (US-REMOTE)", "Uncategorised"),
    ("Senior Software Engineer", "Software Engineer"),
    ("Remote Market Mentor (Training)", "Uncategorised"),
    ("Enterprise Account Executive", "Uncategorised"),
    ("Technical Support Engineer (Laravel/PHP)", "Uncategorised"),
    ("Junior Client Accounting Manager", "Uncategorised"),
    ("Sales Closer", "Uncategorised"),
    (
        "Remote Stock & Options Trader: Firm-Funded Account + Coaching (Profit Share)",
        "Uncategorised",
    ),
    ("Remote Forex & Crypto Trader: Firm Capital + 1:1 Coaching (Profit Share)", "Uncategorised"),
    ("Senior .NET Developer", "Backend Engineer"),
    ("Community Specialist (Support & Social Media) - Remote", "Uncategorised"),
    ("Head of Technology", "Uncategorised"),
    ("Customer Happiness Advocate (Remote - Canada)", "Uncategorised"),
    ("MSP Mac Help Desk Guru (work from home)", "Uncategorised"),
    ("Full-Cycle Sales & Success Manager", "Uncategorised"),
    ("Senior UX Designer", "Uncategorised"),
    ("FULL TIME: Software Engineer Position - React and Rest", "Software Engineer"),
    ("Junior Java Software Engineer", "Software Engineer"),
    ("Payroll Administrator", "Uncategorised"),
    ("Mortgage Originator - Team Leader - Remote", "Uncategorised"),
    (
        "RICE Object Developer/Oracle Database Administrator (System Programmer)",
        "Software Engineer",
    ),
    ("Mortgage Originator NO EXPERIENCE REQUIRED", "Uncategorised"),
    ("Mortgage Loan Originators", "Uncategorised"),
    ("Senior Title Processor - Remote", "Uncategorised"),
    ("Tax Preparation", "Uncategorised"),
    ("Sr Regulatory Associate", "Uncategorised"),
    ("Enterprise Sales Representative", "Uncategorised"),
    ("DevOps Engineer (Remote)", "DevOps Engineer"),
    ("Senior Manager, Solution Architecture - SEMEA and Israel", "Uncategorised"),
    ("Senior Network Engineer - 3rd Shift", "Uncategorised"),
    ("Software Engineer, Marketing AI & Automation", "Software Engineer"),
    ("Agentic Training Engineer", "Uncategorised"),
    ("[CONTRACT] Finance Systems Specialist/Lead (Pigment)", "Uncategorised"),
    ("Cyber Defense Engineer", "Security"),
    ("Brokerage Intake Specialist (call taker, remote)", "Uncategorised"),
    ("Client Executive - Phoenix, AZ", "Uncategorised"),
    ("Sr. Product Manager", "Product Manager"),
    ("CashFlow Central Program Manager", "Uncategorised"),
    ("Senior Solutions Architect, Deployment Readiness Engineering - DSX OS", "Cloud Architect"),
    ("Technical Product Manager (AI) - PromoMats - Commercial Content", "Product Manager"),
    ("Technical Consultant", "Uncategorised"),
    ("Principal Program Manager - Migrations", "Uncategorised"),
    ("Senior Data Engineer", "Data Engineer"),
    ("Staff Product Manager, Compliance", "Product Manager"),
    ("Staff Product Designer, AI Automations and Events", "Uncategorised"),
    ("Staff Product Designer, AI Models", "Uncategorised"),
    ("Tax Advisory AI Solutions Specialist", "Uncategorised"),
    ("Systems Engineer - Incident Response Support Team (OVERNIGHT SHIFT)", "Security"),
    ("System Engineer - Incident Response Support Team", "Security"),
    ("Digital Product Manager - Site UX (Remote)", "Product Manager"),
    (
        "Professional Learning Instructional Designer, Spanish Literacy Curriculum "
        "(Contractor Position)",
        "Uncategorised",
    ),
    ("Product Designer, Terminal", "Uncategorised"),
    ("Intermediate Backend Engineer, Pipeline Authoring", "Backend Engineer"),
    ("Intermediate Backend Engineer, Abuse Engineering", "Backend Engineer"),
    ("Staff Software Engineer (TS/SCI)", "Software Engineer"),
    ("Senior Product Designer - Personal Banking", "Uncategorised"),
    ("Intermediate Backend Engineer", "Backend Engineer"),
    ("Lakebase Associate Director, Public Sector", "Uncategorised"),
    ("Screening Manager", "Uncategorised"),
    ("Lifecycle CRM Lead EU", "Uncategorised"),
    ("Senior Software Engineer, Core Service Interfaces", "Software Engineer"),
    ("Senior Creative Specialist", "Uncategorised"),
    ("Senior Backend Product Software Engineer", "Backend Engineer"),
    ("VIP Lead, Northeast Asia", "Uncategorised"),
    ("Technical Program Manager - Business Systems", "Uncategorised"),
    ("Engineering Manager, Switchboard", "Uncategorised"),
    ("Assistant VIP Relationship Manager - Western Europe", "Uncategorised"),
    ("VIP Relationship Manager, Northeast Asia", "Uncategorised"),
    ("Institution Growth & Business Management Manager", "Uncategorised"),
    ("Senior Frontend Software Engineer, Consumer Engineering", "Frontend Engineer"),
    ("Front End Software Engineer, Consumer Engineering", "Frontend Engineer"),
]

ALL: list[tuple[str, str]] = [
    *REGRESSIONS,
    *ORACLE_IS_NOT_ALWAYS_FINANCE,
    *CORE,
    *SECURITY,
    *SOFTWARE,
    *DATA_AI,
    *PRODUCT_AND_QA,
    *UNCATEGORISED,
    *LEGACY_PHP_PORT,
    *REVIEWED_REAL_TITLES,
]

# ── Experience (title-only) ───────────────────────────────────────────────────

EXPERIENCE_GOLDEN: list[tuple[str, str]] = [
    # lead takes priority
    ("Team Lead, DevOps", "lead"),
    ("Tech Lead - Platform", "lead"),
    ("Technical Lead (SRE)", "lead"),
    ("Engineering Lead, Infrastructure", "lead"),
    ("Lead DevOps Engineer", "lead"),
    ("Team Lead", "lead"),
    ("Tech Lead", "lead"),
    ("Technical Lead", "lead"),
    ("Engineering Lead", "lead"),
    # senior
    ("Senior DevOps Engineer", "senior"),
    ("Sr. SRE", "senior"),
    ("Staff Platform Engineer", "senior"),
    ("Principal Cloud Architect", "senior"),
    # lead still wins when a senior token is present
    ("Senior Lead DevOps", "lead"),
    # junior
    ("Junior DevOps Engineer", "junior"),
    ("Jr. Cloud Engineer", "junior"),
    ("DevOps Intern", "junior"),
    ("Graduate Software Engineer", "junior"),
    ("Entry Level Backend Engineer", "junior"),
    ("Associate Security Analyst", "junior"),
    # unspecified (no signal / ambiguous / should not guess mid)
    ("DevOps Engineer", "unspecified"),
    ("Platform Engineer", "unspecified"),
    ("Cloud Engineer II", "unspecified"),
    ("Mid-level Backend Engineer", "unspecified"),
    ("", "unspecified"),
    # negative/substring traps: non-seniority "lead" must be excluded after
    # EVERY lead form (bare, team/tech/technical/engineering), not just bare lead.
    ("Leadership Coach", "unspecified"),
    ("Lead Generation Specialist", "unspecified"),  # "lead generation" is not a seniority lead
    ("Lead Nurturing Specialist", "unspecified"),
    ("Team Lead Generation Specialist", "unspecified"),
    ("Technical Lead Capture Engineer", "unspecified"),
    ("Tech Lead Magnet Engineer", "unspecified"),
    ("Engineering Lead Gen Specialist", "unspecified"),
    ("Team Leaderboard Engineer", "unspecified"),
    # role/experience independence: experience can be senior even if role uncategorised
    ("Senior Civil Engineer", "senior"),
]
