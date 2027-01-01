"""Search filters for live and cached job pools.

Experience levels and entry/senior signals are inferred from job titles only.
They are deliberately simple, transparent heuristics — not a judgement of a
candidate's years of experience.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable, List, Pattern, Sequence, Tuple

from .models import Job
from .skills import normalize_for_matching
from .text import normalize_whitespace

MAX_ROLE_QUERIES = 4

# Words that describe intent rather than the role itself. They are removed
# before matching a role query against job text; the experience-level filter
# controls title filtering explicitly.
INTENT_WORDS = frozenset(
    {
        "intern",
        "interns",
        "internship",
        "internships",
        "job",
        "jobs",
        "role",
        "roles",
        "position",
        "positions",
        "opening",
        "openings",
        "opportunity",
        "opportunities",
        "remote",
        "hybrid",
        "onsite",
        "fulltime",
        "parttime",
        "fresher",
        "freshers",
        "entry",
        "level",
        "trainee",
        "graduate",
        "junior",
    }
)

# Synonyms and expansions for query tokens. Values are phrases/tokens that
# should count as fulfilling the same role keyword.
TOKEN_SYNONYMS = {
    "engineer": ("engineer", "developer", "programmer", "swe"),
    "developer": ("developer", "engineer", "programmer", "swe"),
    "programmer": ("programmer", "developer", "engineer", "swe"),
    "swe": ("swe", "software engineer", "software developer"),
    "ml": ("ml", "machine learning"),
    "ai": ("ai", "artificial intelligence"),
    "sde": ("sde", "software engineer", "software developer"),
    "frontend": ("frontend", "front end", "front-end"),
    "backend": ("backend", "back end", "back-end"),
    "fullstack": ("fullstack", "full stack", "full-stack"),
    "nlp": ("nlp", "natural language processing"),
    "qa": ("qa", "quality assurance", "test automation"),
    "ui": ("ui", "user interface"),
    "ux": ("ux", "user experience"),
    "bi": ("bi", "business intelligence", "power bi"),
}

EXPERIENCE_LABELS = {
    "entry_or_mid": "Entry + mid-level (no senior)",
    "entry": "Internship / entry-level only",
    "mid": "Mid-level only",
    "senior": "Senior roles only",
    "any": "All experience levels",
}
EXPERIENCE_LEVELS = tuple(EXPERIENCE_LABELS.keys())

_LEFT = r"(?<![a-z0-9])"
_RIGHT = r"(?![a-z0-9])"

ENTRY_TITLE_RE = re.compile(
    _LEFT
    + r"(?:interns?|internships?|trainee|graduate|junior|jr\.?|entry[\s-]?level|fresher"
    + r"|apprentice|werkstudent(?:in)?|praktikum|praktikant(?:in)?)"
    + _RIGHT,
    re.IGNORECASE,
)

SENIOR_TITLE_RE = re.compile(
    _LEFT
    + r"(?:senior|sr\.?|staff|lead|principal|head|director|manager|architect"
    + r"|vp|vice\s+president|distinguished|chief|officer|cto|ceo|cfo|founder)"
    + _RIGHT,
    re.IGNORECASE,
)

# City names commonly used in Indian job postings, including older spellings.
INDIA_LOCATION_HINTS: Tuple[str, ...] = (
    "india",
    "bharat",
    "bengaluru",
    "bangalore",
    "blr",
    "poona",
    "bombay",
    "hyderabad",
    "secunderabad",
    "pune",
    "mumbai",
    "navi mumbai",
    "thane",
    "delhi",
    "new delhi",
    "ncr",
    "gurugram",
    "gurgaon",
    "noida",
    "greater noida",
    "faridabad",
    "ghaziabad",
    "chennai",
    "madras",
    "kolkata",
    "calcutta",
    "ahmedabad",
    "gandhinagar",
    "jaipur",
    "kochi",
    "cochin",
    "coimbatore",
    "indore",
    "chandigarh",
    "mohali",
    "panchkula",
    "thiruvananthapuram",
    "trivandrum",
    "visakhapatnam",
    "vizag",
    "bhubaneswar",
    "bhubaneshwar",
    "nagpur",
    "mysuru",
    "mysore",
    "surat",
    "vadodara",
    "baroda",
    "ranchi",
    "patna",
    "bhopal",
    "lucknow",
    "kanpur",
    "dehradun",
    "goa",
    "mangaluru",
    "mangalore",
    "vijayawada",
    "tiruchirappalli",
    "trichy",
    "madurai",
    "warangal",
    "guntur",
    "nashik",
    "aurangabad",
    "jodhpur",
    "udaipur",
    "agra",
    "varanasi",
    "amritsar",
    "ludhiana",
    "jalandhar",
    "guwahati",
    "siliguri",
    "raipur",
    "jamshedpur",
    "dhanbad",
    "rourkela",
    "kozhikode",
    "calicut",
    "thrissur",
    "kottayam",
    "kolhapur",
    "solapur",
    "patiala",
    "allahabad",
    "puducherry",
    "pondicherry",
    # State and region names (used when a posting lists a state but not a city).
    "andhra pradesh",
    "arunachal pradesh",
    "assam",
    "bihar",
    "chhattisgarh",
    "gujarat",
    "haryana",
    "himachal pradesh",
    "jharkhand",
    "karnataka",
    "kerala",
    "madhya pradesh",
    "maharashtra",
    "manipur",
    "meghalaya",
    "mizoram",
    "nagaland",
    "odisha",
    "orissa",
    "punjab",
    "rajasthan",
    "sikkim",
    "tamil nadu",
    "telangana",
    "tripura",
    "uttar pradesh",
    "uttarakhand",
    "uttaranchal",
    "west bengal",
)

# Phrases that signal a location is not country-restricted.
WORLDWIDE_HINTS: Tuple[str, ...] = (
    "worldwide",
    "world wide",
    "anywhere in the world",
    "work from anywhere",
    "anywhere",
    "any location",
    "all locations",
    "globally",
    "global",
    "international",
)

# Common alternate spellings for Indian cities (and a few global names).
LOCATION_ALIAS_GROUPS: Tuple[Tuple[str, ...], ...] = (
    ("bengaluru", "bangalore", "blr"),
    ("gurugram", "gurgaon"),
    ("mumbai", "bombay", "navi mumbai"),
    ("chennai", "madras"),
    ("kolkata", "calcutta"),
    ("pune", "poona"),
    ("thiruvananthapuram", "trivandrum"),
    ("kochi", "cochin"),
    ("mysuru", "mysore"),
    ("visakhapatnam", "vizag"),
    ("vadodara", "baroda"),
    ("mangaluru", "mangalore"),
    ("tiruchirappalli", "trichy"),
    ("prayagraj", "allahabad"),
    ("bhubaneswar", "bhubaneshwar"),
    ("kozhikode", "calicut"),
)


def _phrase_regex(phrase: str) -> str:
    words = [re.escape(word) for word in phrase.strip().lower().split() if word]
    return _LEFT + r"\s+".join(words) + _RIGHT


INDIA_LOCATION_RE = re.compile(
    "(?:" + "|".join(_phrase_regex(city) for city in INDIA_LOCATION_HINTS) + ")",
    re.IGNORECASE,
)

WORLDWIDE_RE = re.compile(
    "(?:"
    + "|".join(
        _phrase_regex(phrase) for phrase in sorted(WORLDWIDE_HINTS, key=len, reverse=True)
    )
    + ")",
    re.IGNORECASE,
)

_ALIAS_LOOKUP = {}
for _group in LOCATION_ALIAS_GROUPS:
    for _alias in _group:
        _ALIAS_LOOKUP[_alias] = _group


@dataclass
class SearchFilters:
    """User-selected filters for job discovery."""

    role_queries: List[str] = field(default_factory=list)
    location: str = ""
    experience_level: str = "entry_or_mid"
    remote_only: bool = False
    include_worldwide_remote: bool = True

    def __post_init__(self) -> None:
        if self.experience_level not in EXPERIENCE_LABELS:
            raise ValueError(
                "experience_level must be one of: " + ", ".join(EXPERIENCE_LEVELS)
            )


def parse_role_queries(raw: str, limit: int = MAX_ROLE_QUERIES) -> List[str]:
    """Split a comma/semicolon/newline-separated string into unique queries."""
    if not raw:
        return []
    pieces = re.split(r"[,;\n]+", raw)
    queries: List[str] = []
    seen = set()
    for piece in pieces:
        cleaned = normalize_whitespace(piece)
        key = cleaned.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        queries.append(cleaned)
        if len(queries) >= limit:
            break
    return queries


def _token_regex(token: str) -> str:
    variants = TOKEN_SYNONYMS.get(token, (token,))
    patterns: List[str] = []
    seen = set()
    for variant in variants:
        words = [word for word in re.split(r"[\s-]+", variant.lower()) if word]
        if not words:
            continue
        parts: List[str] = []
        for word in words:
            if len(word) <= 3 or not word.isalpha():
                parts.append(re.escape(word))
            else:
                stem = word[: max(4, len(word) - 2)]
                parts.append(re.escape(stem) + r"\w*")
        pattern = _LEFT + r"[\s-]+".join(parts) + _RIGHT
        if pattern not in seen:
            seen.add(pattern)
            patterns.append(pattern)
    return "(?:" + "|".join(patterns) + ")"


@lru_cache(maxsize=256)
def _query_patterns(query: str) -> Tuple[Pattern[str], ...]:
    normalized = normalize_for_matching(query)
    tokens = re.findall(r"[a-z0-9+#]+", normalized)
    core_tokens = [token for token in tokens if token not in INTENT_WORDS]
    return tuple(re.compile(_token_regex(token)) for token in core_tokens)


def _job_blob(job: Job) -> str:
    return normalize_for_matching(" ".join([job.title, " ".join(job.tags), job.description]))


def query_matches_job(query: str, job: Job) -> bool:
    """Return True if every core token in ``query`` appears in the job.

    Intent words such as "intern" or "remote" are ignored here. If the query
    contains only intent words (for example "intern"), it matches every job;
    use the experience filter to restrict results to entry-level titles.
    """
    patterns = _query_patterns(query)
    if not patterns:
        return True
    blob = _job_blob(job)
    return all(pattern.search(blob) for pattern in patterns)


def has_entry_intent(query: str) -> bool:
    """Return True when a query includes intern/junior/graduate-style words."""
    tokens = re.findall(r"[a-z0-9+#]+", normalize_for_matching(query))
    return any(token in INTENT_WORDS for token in tokens)


def classify_experience(title: str) -> str:
    """Classify a job title as ``entry``, ``mid``, or ``senior``.

    Entry-level keywords take precedence over senior keywords so titles like
    "Junior Marketing Manager" are treated as entry rather than senior.
    """
    value = title or ""
    if ENTRY_TITLE_RE.search(value):
        return "entry"
    if SENIOR_TITLE_RE.search(value):
        return "senior"
    return "mid"


def is_entry_title(title: str) -> bool:
    """True when a job title looks like an internship or entry-level role."""
    return classify_experience(title) == "entry"


def is_senior_title(title: str) -> bool:
    """True when a job title looks senior/staff/lead/manager-level."""
    return classify_experience(title) == "senior"


def is_india_location(location: str) -> bool:
    """Return True if a location string mentions India, an Indian city, or a state."""
    if not location:
        return False
    return bool(INDIA_LOCATION_RE.search(normalize_whitespace(location).lower()))


def is_worldwide_location(location: str) -> bool:
    """Return True for phrases like ``Worldwide``, ``Anywhere``, or ``Global``."""
    if not location:
        return False
    return bool(WORLDWIDE_RE.search(normalize_whitespace(location).lower()))


def _phrase_in_text(phrase: str, text: str) -> bool:
    phrase = normalize_whitespace(phrase).lower()
    if not phrase:
        return False
    return re.search(_phrase_regex(phrase), text) is not None


def _location_terms(query: str) -> List[str]:
    """Expand a location query into aliases, preferring the city over country."""
    value = normalize_whitespace(query).lower()
    parts = [part.strip() for part in value.split(",") if part.strip()]
    if len(parts) > 1:
        non_country = [part for part in parts if part not in {"india", "bharat"}]
        value = non_country[0] if non_country else "india"
    if value in _ALIAS_LOOKUP:
        return list(_ALIAS_LOOKUP[value])
    return [value]


def location_matches(job: Job, location: str, include_worldwide_remote: bool = True) -> bool:
    """Filter by location text while optionally keeping worldwide-remote roles.

    - ``India`` matches India, "Remote - India", and Indian city names such as
      Bengaluru, Hyderabad, Pune, Mumbai, etc. "Indiana, USA" does not match.
    - City aliases are understood (Bengaluru/Bangalore, Gurugram/Gurgaon, …).
    - ``Remote`` matches roles flagged remote or whose location says remote.
    - When ``include_worldwide_remote`` is True, worldwide-remote roles are
      included even if they do not mention the requested location.
    """
    query = normalize_whitespace(location).lower()
    if not query:
        return True

    job_location = normalize_whitespace(job.location).lower()

    if query in {"remote", "remote only", "work from home", "wfh"}:
        return bool(job.remote or job.worldwide or _phrase_in_text("remote", job_location))

    if query in {"worldwide", "anywhere", "global"}:
        return bool(job.worldwide or is_worldwide_location(job_location))

    if query in {"india", "bharat"}:
        base_match = is_india_location(job_location)
    else:
        base_match = any(_phrase_in_text(term, job_location) for term in _location_terms(query))

    if base_match:
        return True
    return bool(include_worldwide_remote and job.worldwide)


def filter_jobs(jobs: Iterable[Job], filters: SearchFilters) -> List[Job]:
    """Apply experience, remote, location, and role filters to a job collection."""
    queries = [query.strip() for query in filters.role_queries if query and query.strip()]
    matched: List[Job] = []

    for job in jobs:
        level = classify_experience(job.title)
        if filters.experience_level == "entry" and level != "entry":
            continue
        if filters.experience_level == "entry_or_mid" and level == "senior":
            continue
        if filters.experience_level == "mid" and level != "mid":
            continue
        if filters.experience_level == "senior" and level != "senior":
            continue
        if filters.remote_only and not job.remote:
            continue
        if not location_matches(job, filters.location, filters.include_worldwide_remote):
            continue
        if queries and not any(query_matches_job(query, job) for query in queries):
            continue
        matched.append(job)
    return matched
