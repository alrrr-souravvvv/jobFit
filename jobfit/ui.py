"""Pure orchestration helpers for the JobFit Streamlit interface.

Nothing here imports Streamlit, so every rule that decides what the page shows
(filters, ranking vs. browsing, pagination, JD validation) can be unit tested.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple
from urllib.parse import quote, urlencode

from .filters import (
    EXPERIENCE_LEVELS,
    SearchFilters,
    filter_jobs,
    parse_role_queries,
)
from .matcher import build_profile, compute_match, match_documents, rank_jobs
from .models import Job, MatchResult, RankedJob
from .service import search_jobs
from .text import normalize_whitespace

PAGE_SIZE = 12
DEFAULT_ROLE_QUERIES_TEXT = "Machine Learning, Data Science, Software Engineer, Data Analyst"
DEFAULT_LOCATION = "India"
DEFAULT_EXPERIENCE_LEVEL = "entry_or_mid"
DEFAULT_REMOTE_ONLY = False
DEFAULT_INCLUDE_WORLDWIDE = True
JD_MIN_CHARS = 40
JD_MAX_CHARS = 20000

FILTER_DEFAULTS = {
    "role_queries": DEFAULT_ROLE_QUERIES_TEXT,
    "location": DEFAULT_LOCATION,
    "experience_level": DEFAULT_EXPERIENCE_LEVEL,
    "remote_only": DEFAULT_REMOTE_ONLY,
    "include_worldwide": DEFAULT_INCLUDE_WORLDWIDE,
}

_PLACEHOLDER_MATCH = compute_match(build_profile(""), "")


def build_filters(
    role_text: str,
    location: str,
    experience_level: str,
    remote_only: bool,
    include_worldwide: bool,
) -> SearchFilters:
    """Turn raw sidebar widget values into validated ``SearchFilters``."""
    level = experience_level if experience_level in EXPERIENCE_LEVELS else DEFAULT_EXPERIENCE_LEVEL
    return SearchFilters(
        role_queries=parse_role_queries(role_text or ""),
        location=normalize_whitespace(location or ""),
        experience_level=level,
        remote_only=bool(remote_only),
        include_worldwide_remote=bool(include_worldwide),
    )


def default_filters() -> SearchFilters:
    """The filters the app opens with: India, entry + mid-level, AI/ML/SWE roles."""
    return build_filters(
        DEFAULT_ROLE_QUERIES_TEXT,
        DEFAULT_LOCATION,
        DEFAULT_EXPERIENCE_LEVEL,
        DEFAULT_REMOTE_ONLY,
        DEFAULT_INCLUDE_WORLDWIDE,
    )


def location_toggle_enabled(location: str) -> bool:
    """False when the worldwide-remote toggle would have no effect."""
    value = normalize_whitespace(location or "").lower()
    if not value:
        return False
    return value not in {
        "remote",
        "remote only",
        "work from home",
        "wfh",
        "worldwide",
        "anywhere",
        "global",
    }


def has_active_resume(resume_text: str) -> bool:
    return bool((resume_text or "").strip())


def browse_jobs(jobs: Sequence[Job], filters: SearchFilters) -> List[RankedJob]:
    """Filter the pool without a resume and order newest postings first."""
    matching = filter_jobs(jobs, filters)
    matching.sort(key=lambda job: job.title.lower())
    matching.sort(key=lambda job: job.published_at, reverse=True)
    return [RankedJob(job=job, match=_PLACEHOLDER_MATCH) for job in matching]


def rank_or_browse(
    resume_text: str,
    jobs: Sequence[Job],
    filters: SearchFilters,
) -> List[RankedJob]:
    """Rank by resume fit when a resume is active, otherwise browse newest first."""
    if has_active_resume(resume_text):
        return search_jobs(resume_text, jobs, filters)
    return browse_jobs(jobs, filters)


def paginate(
    items: Sequence[RankedJob],
    visible: int,
    page_size: int = PAGE_SIZE,
) -> Tuple[List[RankedJob], int]:
    """Return the visible slice and how many items are still hidden."""
    total = len(items)
    limit = max(page_size, int(visible or page_size))
    shown = list(items[:limit])
    return shown, max(0, total - len(shown))


def jd_signature(resume_text: str, job_description: str) -> str:
    """Fingerprint of the two texts a JD analysis was computed from."""
    digest = hashlib.sha1()
    digest.update((resume_text or "").encode("utf-8"))
    digest.update(b"\x00")
    digest.update((job_description or "").encode("utf-8"))
    return digest.hexdigest()


def validate_jd(resume_text: str, job_description: str) -> str:
    """Return an actionable error message, or an empty string when valid."""
    if not has_active_resume(resume_text):
        return "Add your resume in the sidebar first — JobFit needs both texts to compare."
    if len(normalize_whitespace(job_description or "")) < JD_MIN_CHARS:
        return (
            "Paste a fuller job description — at least a couple of sentences so there is "
            "something to compare."
        )
    return ""


def analyze_jd(
    resume_text: str,
    job_description: str,
) -> Tuple[Optional[MatchResult], str]:
    """Validate and score a pasted job description against the active resume."""
    error = validate_jd(resume_text, job_description)
    if error:
        return None, error
    return match_documents(resume_text, (job_description or "")[:JD_MAX_CHARS]), ""


# --------------------------------------------------------------------------------------
# Deep links to job boards JobFit does not fetch
# --------------------------------------------------------------------------------------

BOARD_LINK_LIMIT = 4
_REMOTE_LOCATIONS = frozenset(
    {"remote", "remote only", "work from home", "wfh", "anywhere", "worldwide", "global"}
)
_INTERNSHIP_LEVELS = frozenset({"entry", "entry_or_mid"})


@dataclass(frozen=True)
class BoardLink:
    """One outbound, pre-filled search link for a single job board."""

    board: str
    label: str
    url: str


@dataclass(frozen=True)
class BoardSearch:
    """Board links for one active role query, with the scope they were built for."""

    query: str
    scope: str
    links: Tuple[BoardLink, ...]


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize_whitespace(value or "").lower()).strip("-")


def _with_query(base: str, params: Sequence[Tuple[str, str]]) -> str:
    pairs = [(key, value) for key, value in params if value]
    if not pairs:
        return base
    return f"{base}?{urlencode(pairs, quote_via=quote)}"


def _linkedin_search_url(keyword: str, place: str, remote: bool) -> str:
    params: List[Tuple[str, str]] = [("keywords", keyword)]
    if place:
        params.append(("location", place))
    if remote:
        params.append(("f_WT", "2"))
    return _with_query("https://www.linkedin.com/jobs/search/", params)


def _naukri_search_url(keyword: str, place: str, remote: bool) -> str:
    keyword_slug = _slugify(keyword)
    place_slug = _slugify(place)
    if keyword_slug:
        path = f"{keyword_slug}-jobs" + (f"-in-{place_slug}" if place_slug else "")
    else:
        path = f"jobs-in-{place_slug}" if place_slug else "jobs"
    params: List[Tuple[str, str]] = []
    if keyword:
        params.append(("k", keyword))
    if place:
        params.append(("l", place.lower()))
    if remote:
        params.append(("wfhType", "2"))
    return _with_query(f"https://www.naukri.com/{path}", params)


def _indeed_search_url(keyword: str, place: str, remote: bool) -> str:
    params: List[Tuple[str, str]] = [("q", f"{keyword} remote" if remote else keyword)]
    if place:
        params.append(("l", place))
    elif remote:
        params.append(("l", "Remote"))
    return _with_query("https://in.indeed.com/jobs", params)


def _internshala_search_url(keyword: str, experience_level: str) -> str:
    section = "internships" if experience_level in _INTERNSHIP_LEVELS else "jobs"
    slug = _slugify(keyword)
    suffix = f"keywords-{slug}/" if slug else ""
    return f"https://internshala.com/{section}/{suffix}"


def _foundit_search_url(keyword: str, place: str, remote: bool) -> str:
    query = f"{keyword} remote" if remote and place else keyword
    params: List[Tuple[str, str]] = [("query", query)]
    location = place or ("Remote" if remote else "")
    if location:
        params.append(("locations", location))
    return _with_query("https://www.foundit.in/srp/results", params)


def _google_jobs_url(keyword: str, place: str, remote: bool) -> str:
    query = f"{keyword}{' remote' if remote else ''} jobs" + (f" in {place}" if place else "")
    return _with_query("https://www.google.com/search", [("q", query), ("ibp", "htl;jobs")])


def build_board_links(filters: SearchFilters) -> List[BoardSearch]:
    """Pre-filled searches on major India job boards JobFit deliberately never fetches.

    One group per active role query (up to four), each linking to LinkedIn, Naukri,
    Indeed India, Internshala, Unstop, foundit, and Google Jobs. Internshala opens
    its internships section for entry-oriented searches and its jobs section for
    mid/senior ones. Returns an empty list when no role keywords are active.
    """
    queries: List[str] = []
    for query in filters.role_queries or []:
        cleaned = normalize_whitespace(query or "")
        if cleaned and cleaned not in queries:
            queries.append(cleaned)
    queries = queries[:BOARD_LINK_LIMIT]
    if not queries:
        return []

    raw_location = normalize_whitespace(filters.location or "")
    lowered = raw_location.lower()
    remote = bool(filters.remote_only) or lowered in _REMOTE_LOCATIONS
    place = "" if not raw_location or lowered in _REMOTE_LOCATIONS else raw_location
    if place:
        scope = f"{place} · remote only" if filters.remote_only else place
    elif raw_location:
        scope = raw_location
    else:
        scope = "Remote" if remote else "anywhere"

    internships = filters.experience_level in _INTERNSHIP_LEVELS
    internshala_label = "Internshala internships" if internships else "Internshala jobs"
    searches: List[BoardSearch] = []
    for query in queries:
        links = (
            BoardLink("LinkedIn", "LinkedIn", _linkedin_search_url(query, place, remote)),
            BoardLink("Naukri", "Naukri", _naukri_search_url(query, place, remote)),
            BoardLink("Indeed", "Indeed", _indeed_search_url(query, place, remote)),
            BoardLink(
                "Internshala",
                internshala_label,
                _internshala_search_url(query, filters.experience_level),
            ),
            BoardLink(
                "Unstop",
                "Unstop",
                _with_query("https://unstop.com/job", [("searchTerm", query)]),
            ),
            BoardLink("foundit", "foundit", _foundit_search_url(query, place, remote)),
            BoardLink("Google Jobs", "Google Jobs", _google_jobs_url(query, place, remote)),
        )
        searches.append(BoardSearch(query=query, scope=scope, links=links))
    return searches
