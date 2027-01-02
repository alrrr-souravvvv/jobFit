"""Job-source connectors.

Every source is fetched from a public, documented feed or an official company
career-board API (Greenhouse, Lever, Ashby, SmartRecruiters, Workable), plus two
optional keyed aggregators (Adzuna India, Jooble India) that are called only
when their API keys are configured. No login-walled sites are scraped or
automated. Parsers are pure functions so they can be unit-tested without
network access.

India coverage: company career boards are fetched in full, then reduced to roles
located in India or open worldwide. Global remote boards keep all of their jobs.
Keyed aggregators are queried with the active role keywords and location and are
never written to the bundled snapshot.
"""

from __future__ import annotations

import ast
import hashlib
import html
import re
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, quote, urlsplit

import requests

from . import quota
from .config import (
    CREDENTIAL_ENV_VARS,
    credentials_configured,
    credentials_for,
    redact_secrets,
)
from .filters import is_india_location, is_worldwide_location
from .models import Job, SourceResult
from .text import normalize_whitespace, repair_mojibake, strip_html, truncate

MAX_DESCRIPTION_CHARS = 5000
DEFAULT_TIMEOUT: Tuple[float, float] = (5.0, 15.0)
DEFAULT_MAX_WORKERS = 8
USER_AGENT = "JobFit/0.1 (personal resume-to-job matching project; respects source rate limits)"

GLOBAL_GROUP = "Global remote boards"
INDIA_GROUP = "India company boards"
INDIA_GLOBAL_GROUP = "Global companies hiring in India"
INDIA_BOARDS_GROUP = "India job boards (optional keys)"
GROUP_ORDER: Tuple[str, ...] = (INDIA_GROUP, INDIA_GLOBAL_GROUP, INDIA_BOARDS_GROUP, GLOBAL_GROUP)

MAX_SEARCH_QUERIES = 4


@dataclass(frozen=True)
class FetchContext:
    """Filter-aware hints for search-based sources (Adzuna, Jooble)."""

    role_queries: Tuple[str, ...] = ()
    location: str = ""


def build_fetch_context(role_queries: Sequence[str], location: str = "") -> FetchContext:
    """Normalise the active role keywords/location into a bounded fetch context."""
    cleaned: List[str] = []
    for query in role_queries or ():
        text = normalize_whitespace(str(query or ""))
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= MAX_SEARCH_QUERIES:
            break
    return FetchContext(
        role_queries=tuple(cleaned),
        location=normalize_whitespace(str(location or "")),
    )


@dataclass(frozen=True)
class SourceSpec:
    """Configuration for one fetchable job source."""

    key: str
    platform: str
    group: str
    company: str = ""
    token: str = ""
    rate_limited: bool = False
    homepage: str = ""
    note: str = ""
    requires_key: bool = False


SOURCE_SPECS: Tuple[SourceSpec, ...] = (
    # ---- India company career boards -------------------------------------------------
    SourceSpec(
        "Greenhouse · Groww",
        "greenhouse",
        INDIA_GROUP,
        company="Groww",
        token="groww",
        homepage="https://job-boards.greenhouse.io/groww",
    ),
    SourceSpec(
        "Greenhouse · Sigmoid",
        "greenhouse",
        INDIA_GROUP,
        company="Sigmoid",
        token="sigmoid",
        homepage="https://job-boards.greenhouse.io/sigmoid",
    ),
    SourceSpec(
        "Greenhouse · Glance",
        "greenhouse",
        INDIA_GROUP,
        company="Glance",
        token="glance",
        homepage="https://job-boards.greenhouse.io/glance",
    ),
    SourceSpec(
        "Greenhouse · Observe.AI",
        "greenhouse",
        INDIA_GROUP,
        company="Observe.AI",
        token="observeai",
        homepage="https://job-boards.greenhouse.io/observeai",
    ),
    SourceSpec(
        "Greenhouse · InMobi",
        "greenhouse",
        INDIA_GROUP,
        company="InMobi",
        token="inmobi",
        homepage="https://job-boards.greenhouse.io/inmobi",
    ),
    SourceSpec(
        "Greenhouse · Turing",
        "greenhouse",
        INDIA_GROUP,
        company="Turing",
        token="turing",
        homepage="https://job-boards.greenhouse.io/turing",
    ),
    SourceSpec(
        "Lever · Meesho",
        "lever",
        INDIA_GROUP,
        company="Meesho",
        token="meesho",
        homepage="https://jobs.lever.co/meesho",
    ),
    SourceSpec(
        "Lever · Zeta",
        "lever",
        INDIA_GROUP,
        company="Zeta",
        token="zeta",
        homepage="https://jobs.lever.co/zeta",
    ),
    SourceSpec(
        "Lever · CRED",
        "lever",
        INDIA_GROUP,
        company="CRED",
        token="cred",
        homepage="https://jobs.lever.co/cred",
    ),
    SourceSpec(
        "Lever · Paytm",
        "lever",
        INDIA_GROUP,
        company="Paytm",
        token="paytm",
        homepage="https://jobs.lever.co/paytm",
    ),
    SourceSpec(
        "Ashby · Sarvam AI",
        "ashby",
        INDIA_GROUP,
        company="Sarvam AI",
        token="sarvam",
        homepage="https://jobs.ashbyhq.com/sarvam",
    ),
    SourceSpec(
        "Ashby · Atlan",
        "ashby",
        INDIA_GROUP,
        company="Atlan",
        token="atlan",
        homepage="https://jobs.ashbyhq.com/atlan",
    ),
    SourceSpec(
        "Workable · Innovaccer",
        "workable",
        INDIA_GROUP,
        company="Innovaccer",
        token="innovaccer-analytics",
        homepage="https://apply.workable.com/innovaccer-analytics/",
    ),
    SourceSpec(
        "Workable · Weekday AI",
        "workable",
        INDIA_GROUP,
        company="Weekday AI",
        token="weekday-1",
        homepage="https://apply.workable.com/weekday-1/",
    ),
    SourceSpec(
        "Workable · Digitals AI",
        "workable",
        INDIA_GROUP,
        company="Digitals AI",
        token="digitals",
        homepage="https://apply.workable.com/digitals/",
    ),
    SourceSpec(
        "Workable · Raydar",
        "workable",
        INDIA_GROUP,
        company="Raydar",
        token="raydar",
        homepage="https://apply.workable.com/raydar/",
    ),
    SourceSpec(
        "SmartRecruiters · Swiggy",
        "smartrecruiters",
        INDIA_GROUP,
        company="Swiggy",
        token="Swiggy",
        homepage="https://careers.swiggy.in/",
    ),
    SourceSpec(
        "SmartRecruiters · ixigo",
        "smartrecruiters",
        INDIA_GROUP,
        company="ixigo",
        token="ixigo",
        homepage="https://careers.smartrecruiters.com/ixigo",
    ),
    SourceSpec(
        "SmartRecruiters · Freshworks",
        "smartrecruiters",
        INDIA_GROUP,
        company="Freshworks",
        token="Freshworks",
        homepage="https://careers.smartrecruiters.com/Freshworks",
    ),
    # ---- Global companies that hire in India ------------------------------------------
    SourceSpec(
        "Greenhouse · Twilio",
        "greenhouse",
        INDIA_GLOBAL_GROUP,
        company="Twilio",
        token="twilio",
        homepage="https://job-boards.greenhouse.io/twilio",
    ),
    SourceSpec(
        "Greenhouse · GitLab",
        "greenhouse",
        INDIA_GLOBAL_GROUP,
        company="GitLab",
        token="gitlab",
        homepage="https://job-boards.greenhouse.io/gitlab",
    ),
    SourceSpec(
        "Greenhouse · Elastic",
        "greenhouse",
        INDIA_GLOBAL_GROUP,
        company="Elastic",
        token="elastic",
        homepage="https://job-boards.greenhouse.io/elastic",
    ),
    SourceSpec(
        "Greenhouse · Celonis",
        "greenhouse",
        INDIA_GLOBAL_GROUP,
        company="Celonis",
        token="celonis",
        homepage="https://job-boards.greenhouse.io/celonis",
    ),
    SourceSpec(
        "Greenhouse · Deliveroo",
        "greenhouse",
        INDIA_GLOBAL_GROUP,
        company="Deliveroo",
        token="deliveroo",
        homepage="https://job-boards.greenhouse.io/deliveroo",
    ),
    SourceSpec(
        "Workable · Mercari India",
        "workable",
        INDIA_GLOBAL_GROUP,
        company="Mercari India",
        token="mercari-india",
        homepage="https://apply.workable.com/mercari-india/",
    ),
    SourceSpec(
        "SmartRecruiters · NielsenIQ",
        "smartrecruiters",
        INDIA_GLOBAL_GROUP,
        company="NielsenIQ",
        token="NielsenIQ",
        homepage="https://careers.smartrecruiters.com/NielsenIQ",
    ),
    SourceSpec(
        "SmartRecruiters · Nagarro",
        "smartrecruiters",
        INDIA_GLOBAL_GROUP,
        company="Nagarro",
        token="Nagarro1",
        homepage="https://careers.smartrecruiters.com/Nagarro1",
    ),
    SourceSpec(
        "SmartRecruiters · SIXT",
        "smartrecruiters",
        INDIA_GLOBAL_GROUP,
        company="SIXT",
        token="SIXT",
        homepage="https://jobs.smartrecruiters.com/SIXT",
    ),
    SourceSpec(
        "SmartRecruiters · Tieto",
        "smartrecruiters",
        INDIA_GLOBAL_GROUP,
        company="Tieto",
        token="Tieto2",
        homepage="https://careers.smartrecruiters.com/Tieto2",
    ),
    SourceSpec(
        "SmartRecruiters · SAP",
        "smartrecruiters",
        INDIA_GLOBAL_GROUP,
        company="SAP",
        token="SAPITBusinessSysteme",
        homepage="https://jobs.smartrecruiters.com/SAPITBusinessSysteme",
    ),
    SourceSpec(
        "SmartRecruiters · Sia",
        "smartrecruiters",
        INDIA_GLOBAL_GROUP,
        company="Sia",
        token="Sia",
        homepage="https://careers.smartrecruiters.com/Sia",
    ),
    # ---- India job boards (optional API keys, live refresh only) ----------------------
    SourceSpec(
        "Adzuna · India",
        "adzuna",
        INDIA_BOARDS_GROUP,
        requires_key=True,
        homepage="https://www.adzuna.in/",
        note="Optional keyed source (ADZUNA_APP_ID + ADZUNA_APP_KEY). Live refresh only; "
        "each card shows the required linked Adzuna label.",
    ),
    SourceSpec(
        "Jooble · India",
        "jooble",
        INDIA_BOARDS_GROUP,
        requires_key=True,
        homepage="https://in.jooble.org/",
        note="Optional keyed source (JOOBLE_API_KEY from in.jooble.org; free plan 100 requests/day). "
        "Live refresh only; 1 request per role keyword.",
    ),
    # ---- Global remote boards ----------------------------------------------------------
    SourceSpec(
        "Jobicy",
        "jobicy",
        GLOBAL_GROUP,
        homepage="https://jobicy.com/",
        note="Application buttons go to the original Jobicy job URL, as requested by Jobicy.",
    ),
    SourceSpec(
        "Himalayas",
        "himalayas",
        GLOBAL_GROUP,
        homepage="https://himalayas.app/",
    ),
    SourceSpec(
        "RemoteOK",
        "remoteok",
        GLOBAL_GROUP,
        homepage="https://remoteok.com/",
    ),
    SourceSpec(
        "We Work Remotely",
        "wwr",
        GLOBAL_GROUP,
        homepage="https://weworkremotely.com/",
    ),
    SourceSpec(
        "Arbeitnow",
        "arbeitnow",
        GLOBAL_GROUP,
        homepage="https://www.arbeitnow.com/",
        note="Arbeitnow is Germany-heavy; links go back to the original Arbeitnow job page.",
    ),
    SourceSpec(
        "Remotive",
        "remotive",
        GLOBAL_GROUP,
        rate_limited=True,
        homepage="https://remotive.com/",
        note="Remotive asks for max ~4 requests/day. Live refresh uses the cached Remotive jobs; "
        "only the snapshot refresh script calls the API.",
    ),
)

SOURCES_BY_KEY: Dict[str, SourceSpec] = {spec.key: spec for spec in SOURCE_SPECS}
# Keyed sources are live-refresh only: never fetched or stored by the snapshot script.
SNAPSHOT_SOURCE_SPECS: Tuple[SourceSpec, ...] = tuple(
    spec for spec in SOURCE_SPECS if not spec.requires_key
)

# Request budgets (kept intentionally small to be polite to free public APIs).
JOBICY_PAGES = 2
JOBICY_PAGE_SIZE = 50
HIMALAYAS_PAGES = 3
HIMALAYAS_PAGE_SIZE = 20

# Workable's official jobs.md feed returns at most 30 India-filtered rows and
# one small markdown file per job, so every listed role gets its detail page.
WORKABLE_LIST_COUNTRY = "India"
WORKABLE_MAX_DETAILS = 30
WORKABLE_DETAIL_WORKERS = 6

# SmartRecruiters lists 100 postings per page without descriptions. We scan a
# bounded number of pages and fetch full descriptions for the newest India /
# worldwide roles only, keeping refresh time and request volume small.
SMARTRECRUITERS_PAGE_SIZE = 100
SMARTRECRUITERS_MAX_PAGES = 7
SMARTRECRUITERS_MAX_DETAILS = 30
SMARTRECRUITERS_DETAIL_WORKERS = 6

# Adzuna India (free app_id + app_key). One page per role query, capped by
# MAX_SEARCH_QUERIES, keeps each refresh to at most 4 requests.
ADZUNA_COUNTRY = "in"
ADZUNA_SEARCH_URL = f"https://api.adzuna.com/v1/api/jobs/{ADZUNA_COUNTRY}/search/1"
ADZUNA_RESULTS_PER_PAGE = 50
ADZUNA_MAX_DAYS_OLD = 60
ADZUNA_ATTRIBUTION_LABEL = "Adzuna"
ADZUNA_ATTRIBUTION_URL = "https://www.adzuna.in/"

# Jooble India (India-domain REST key, free plan 100 requests/day). One request
# per role query, capped by MAX_SEARCH_QUERIES.
JOOBLE_COUNTRY_HOST = "in.jooble.org"
JOOBLE_RESULTS_PER_PAGE = 50

KEYED_DEFAULT_LOCATION = "India"
_NON_PLACE_LOCATIONS = frozenset(
    {"remote", "remote only", "work from home", "wfh", "anywhere", "worldwide", "global"}
)

_COUNTRY_NAMES = {
    "AE": "United Arab Emirates",
    "AR": "Argentina",
    "AU": "Australia",
    "BR": "Brazil",
    "CA": "Canada",
    "CH": "Switzerland",
    "CL": "Chile",
    "CO": "Colombia",
    "CZ": "Czechia",
    "DE": "Germany",
    "DK": "Denmark",
    "EE": "Estonia",
    "EG": "Egypt",
    "ES": "Spain",
    "FI": "Finland",
    "FR": "France",
    "GB": "United Kingdom",
    "HK": "Hong Kong",
    "ID": "Indonesia",
    "IE": "Ireland",
    "IL": "Israel",
    "IN": "India",
    "JP": "Japan",
    "KE": "Kenya",
    "KR": "South Korea",
    "LT": "Lithuania",
    "LU": "Luxembourg",
    "LV": "Latvia",
    "MX": "Mexico",
    "MY": "Malaysia",
    "NG": "Nigeria",
    "NL": "Netherlands",
    "NO": "Norway",
    "NZ": "New Zealand",
    "PE": "Peru",
    "PH": "Philippines",
    "PL": "Poland",
    "PT": "Portugal",
    "RO": "Romania",
    "SE": "Sweden",
    "SG": "Singapore",
    "TH": "Thailand",
    "TR": "Turkey",
    "TW": "Taiwan",
    "UA": "Ukraine",
    "US": "United States",
    "VN": "Vietnam",
    "ZA": "South Africa",
}

_REMOTE_TERMS = ("remote", "work from home", "work from anywhere", "worldwide", "anywhere", "wfh")


class SourceError(RuntimeError):
    """Raised when a source returns an unusable response."""


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string with a trailing Z."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def key_env_vars(spec: SourceSpec) -> Tuple[str, ...]:
    """Environment variable names required to enable a keyed source."""
    if not spec.requires_key:
        return ()
    return CREDENTIAL_ENV_VARS.get(spec.platform, ())


def source_configured(spec: SourceSpec) -> bool:
    """True for keyless sources, or when every required key is configured."""
    if not spec.requires_key:
        return True
    return credentials_configured(spec.platform)


def missing_key_message(spec: SourceSpec) -> str:
    """Actionable, secret-free explanation shown when a keyed source is off."""
    names = key_env_vars(spec)
    if not names:
        return "An API key is required to enable this source."
    return f"Set {' and '.join(names)} in .env (or your environment) to enable this optional source."


# --------------------------------------------------------------------------------------
# Small normalization helpers
# --------------------------------------------------------------------------------------


def _s(value: Any) -> str:
    if value is None:
        return ""
    return normalize_whitespace(repair_mojibake(str(value)))


def _as_list(value: Any) -> List[str]:
    """Normalize a list, tuple, or Python/JSON stringified list into strings."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items: List[str] = []
        for item in value:
            text = _s(item)
            if text:
                items.append(text)
        return items
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("[") and raw.endswith("]"):
            try:
                parsed = ast.literal_eval(raw)
            except (ValueError, SyntaxError):
                parsed = None
            if isinstance(parsed, (list, tuple, set)):
                return _as_list(list(parsed))
        return [part.strip() for part in raw.split(",") if part.strip()]
    text = _s(value)
    return [text] if text else []


def _clean_tags(*values: Any, limit: int = 12) -> List[str]:
    """Flatten tag-like values, trim, and dedupe case-insensitively."""
    seen = set()
    tags: List[str] = []
    for value in values:
        for tag in _as_list(value):
            cleaned = normalize_whitespace(tag)
            key = cleaned.lower()
            if not cleaned or key in seen:
                continue
            seen.add(key)
            tags.append(cleaned)
            if len(tags) >= limit:
                return tags
    return tags


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return False


def clean_url(value: Any) -> str:
    """Return an http(s) URL or an empty string."""
    if value is None:
        return ""
    url = str(value).strip()
    if not url or any(ch.isspace() for ch in url):
        return ""
    parts = urlsplit(url)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return ""
    return url


def _canonical_url(url: str) -> str:
    parts = urlsplit(url.strip().lower())
    path = parts.path.rstrip("/")
    identifiers = sorted((k, v) for k, v in parse_qsl(parts.query)
                         if k in {"id", "jobid", "job_id", "gh_jid", "requisitionid", "jk"})
    return f"{parts.netloc}{path}" + (repr(identifiers) if identifiers else "")


def date_only(value: Any) -> str:
    """Convert ISO strings, RFC-2822 strings, or Unix timestamps to YYYY-MM-DD."""
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))
    raw = str(value).strip()
    if not raw:
        return ""
    if raw.replace(".", "", 1).isdigit() and len(raw.split(".")[0]) >= 9:
        try:
            return _from_epoch(float(raw))
        except ValueError:
            return ""
    try:
        # Some APIs (Jooble) use .NET-style 7-digit fractional seconds, which
        # Python 3.9's fromisoformat rejects; trim to microseconds first.
        iso = re.sub(r"(\.\d{6})\d+", r"\1", raw).replace("Z", "+00:00")
        return datetime.fromisoformat(iso).date().isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(raw).date().isoformat()
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    return ""


def _from_epoch(value: float) -> str:
    # Values above 1e11 are milliseconds (e.g. Lever's createdAt).
    seconds = value / 1000.0 if value > 1e11 else value
    if seconds <= 0 or seconds > 4102444800:  # before 1970 or after 2100
        return ""
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def stable_job_id(source: str, *parts: Any) -> str:
    """Deterministic short id from the source and native identifiers."""
    chunks = [str(source)]
    for part in parts:
        if part is None:
            continue
        text = str(part).strip()
        if text:
            chunks.append(text)
    digest = hashlib.sha1("|".join(chunks).encode("utf-8")).hexdigest()
    return digest[:16]


def _is_generic_remote(location: str) -> bool:
    norm = normalize_whitespace(location).lower()
    return norm in {"", "remote", "remote only", "work from home", "work from anywhere", "wfh", "anywhere"}


def _infer_remote(text: str) -> bool:
    lowered = normalize_whitespace(text).lower()
    return any(term in lowered for term in _REMOTE_TERMS)


def _make_job(
    *,
    source: str,
    native_id: Any,
    title: Any,
    company: Any,
    location: Any,
    description: Any,
    url: Any,
    tags: Optional[Sequence[str]] = None,
    published_at: str = "",
    remote: bool = True,
    worldwide: bool = False,
    description_is_html: bool = True,
    attribution_label: Any = "",
    attribution_url: Any = "",
) -> Optional[Job]:
    """Validate and build a normalized Job (returns None when unusable)."""
    clean_title = _s(title)
    clean_link = clean_url(url)
    if not clean_title or not clean_link:
        return None
    clean_location = _s(location) or ("Remote" if remote else "")
    clean_company = _s(company) or "Unknown company"
    raw_description = "" if description is None else str(description)
    # Repair double-encoded UTF-8 *before* whitespace cleanup so mojibake for
    # non-breaking spaces ("Â\xa0") is still intact and recognised.
    raw_description = repair_mojibake(raw_description)
    if description_is_html:
        plain_description = strip_html(raw_description)
    else:
        # Plain-text fields sometimes carry HTML entities (for example "&amp;").
        plain_description = html.unescape(raw_description)
    plain_description = truncate(normalize_whitespace(plain_description), MAX_DESCRIPTION_CHARS)
    clean_attr_label = _s(attribution_label)
    clean_attr_url = clean_url(attribution_url)
    if not clean_attr_label or not clean_attr_url:
        clean_attr_label, clean_attr_url = "", ""
    return Job(
        id=stable_job_id(source, native_id if native_id not in (None, "") else clean_link),
        source=source,
        title=clean_title,
        company=clean_company,
        location=clean_location,
        description=plain_description,
        url=clean_link,
        tags=list(tags or []),
        published_at=published_at or "",
        remote=bool(remote),
        worldwide=bool(worldwide),
        fetched_at="",
        attribution_label=clean_attr_label,
        attribution_url=clean_attr_url,
    )


def canonical_role_key(job: Job) -> Tuple[str, str, str]:
    """Key used to merge the same role posted on more than one source."""
    return (
        normalize_whitespace(job.company).lower(),
        normalize_whitespace(job.title).lower(),
        normalize_whitespace(job.location).lower(),
    )


def dedupe_jobs(jobs: Iterable[Job]) -> List[Job]:
    """Drop duplicate jobs, preserving the first occurrence (use priority order)."""
    seen_urls = set()
    seen_roles = {}
    unique: List[Job] = []
    for job in jobs:
        url_key = _canonical_url(job.url) if job.url else ""
        if url_key and url_key in seen_urls:
            continue
        role_key = canonical_role_key(job)
        if role_key[0] != "unknown company" and role_key in seen_roles:
            prior = seen_roles[role_key]
            if not (job.source == prior.source and job.id and prior.id and job.id != prior.id):
                continue
        if url_key:
            seen_urls.add(url_key)
        if role_key[0] != "unknown company":
            seen_roles[role_key] = job
        unique.append(job)
    return unique


def _filter_india_relevant(jobs: Sequence[Job]) -> List[Job]:
    """Keep roles in India or open worldwide; used for company career boards."""
    return [job for job in jobs if is_india_location(job.location) or job.worldwide]


# --------------------------------------------------------------------------------------
# Pure parsers (unit-testable)
# --------------------------------------------------------------------------------------


def parse_jobicy_jobs(payload: Any, source: str = "Jobicy") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Jobicy response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        geo = _s(item.get("jobGeo"))
        description = item.get("jobDescription")
        is_html = bool(description)
        if not description:
            description = item.get("jobExcerpt")
        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("jobSlug"),
            title=item.get("jobTitle"),
            company=item.get("companyName"),
            location=geo or "Remote",
            description=description,
            url=item.get("url"),
            tags=_clean_tags(item.get("jobIndustry"), item.get("jobType")),
            published_at=date_only(item.get("pubDate")),
            remote=True,
            worldwide=is_worldwide_location(geo),
            description_is_html=is_html,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_himalayas_jobs(payload: Any, source: str = "Himalayas") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Himalayas response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        restrictions = _as_list(item.get("locationRestrictions"))
        location = ", ".join(restrictions) if restrictions else "Worldwide"
        worldwide = (not restrictions) or any(is_worldwide_location(part) for part in restrictions)
        description = item.get("description")
        is_html = bool(description)
        if not description:
            description = item.get("excerpt")
        job = _make_job(
            source=source,
            native_id=item.get("guid") or item.get("applicationLink"),
            title=item.get("title"),
            company=item.get("companyName"),
            location=location,
            description=description,
            url=item.get("applicationLink") or item.get("guid"),
            tags=_clean_tags(item.get("categories"), item.get("parentCategories")),
            published_at=date_only(item.get("pubDate")),
            remote=True,
            worldwide=worldwide,
            description_is_html=is_html,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_remoteok_jobs(payload: Any, source: str = "RemoteOK") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected RemoteOK response")
    jobs: List[Job] = []
    for item in items:
        # The first API entry is a legal notice without an id/position.
        if not isinstance(item, dict) or not item.get("id") or not item.get("position"):
            continue
        location = _s(item.get("location")) or "Remote"
        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("slug"),
            title=item.get("position"),
            company=item.get("company"),
            location=location,
            description=item.get("description") or item.get("description_html"),
            url=item.get("apply_url") or item.get("url"),
            tags=_clean_tags(item.get("tags")),
            published_at=date_only(item.get("epoch") or item.get("date")),
            remote=True,
            worldwide=is_worldwide_location(location),
        )
        if job:
            jobs.append(job)
    return jobs


def parse_wwr_rss(xml_data: Any, source: str = "We Work Remotely") -> List[Job]:
    if isinstance(xml_data, bytes):
        raw = xml_data.decode("utf-8", errors="replace").lstrip("\ufeff")
    else:
        raw = str(xml_data or "").lstrip("\ufeff")
    if not raw.strip():
        raise SourceError("empty RSS feed")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SourceError("invalid RSS feed") from exc
    items = root.findall("./channel/item") or root.findall(".//item")
    jobs: List[Job] = []
    for item in items:
        display_title = _s(item.findtext("title"))
        if not display_title:
            continue
        company, sep, role = display_title.partition(": ")
        if not sep:
            company, role = "", display_title
        region = _s(item.findtext("region"))
        link = _s(item.findtext("link")) or _s(item.findtext("guid"))
        skills_value = _s(item.findtext("skills"))
        skill_tags = [part.strip() for part in skills_value.split(",") if part.strip()] if skills_value else []
        job = _make_job(
            source=source,
            native_id=_s(item.findtext("guid")) or link,
            title=role,
            company=company,
            location=region or "Remote",
            description=item.findtext("description") or "",
            url=link,
            tags=_clean_tags(item.findtext("category"), skill_tags),
            published_at=date_only(item.findtext("pubDate")),
            remote=True,
            worldwide=is_worldwide_location(region),
        )
        if job:
            jobs.append(job)
    return jobs


def parse_arbeitnow_jobs(payload: Any, source: str = "Arbeitnow") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Arbeitnow response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        remote = _as_bool(item.get("remote"))
        location = _s(item.get("location")) or ("Remote" if remote else "")
        job = _make_job(
            source=source,
            native_id=item.get("slug") or item.get("url"),
            title=item.get("title"),
            company=item.get("company_name"),
            location=location,
            description=item.get("description") or "",
            url=item.get("url"),
            tags=_clean_tags(item.get("tags"), item.get("job_types")),
            published_at=date_only(item.get("created_at")),
            remote=remote,
            worldwide=is_worldwide_location(location),
        )
        if job:
            jobs.append(job)
    return jobs


def parse_remotive_jobs(payload: Any, source: str = "Remotive") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Remotive response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        location = _s(item.get("candidate_required_location"))
        worldwide = (not location) or is_worldwide_location(location)
        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("url"),
            title=item.get("title"),
            company=item.get("company_name"),
            location=location or "Worldwide",
            description=item.get("description") or "",
            url=item.get("url"),
            tags=_clean_tags(item.get("tags"), item.get("category")),
            published_at=date_only(item.get("publication_date")),
            remote=True,
            worldwide=worldwide,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_adzuna_jobs(payload: Any, source: str = "Adzuna · India") -> List[Job]:
    """Normalise one page of Adzuna search results.

    Adzuna descriptions are short plain-text snippets. Every job carries the
    linked "Adzuna" attribution label its terms require on displayed adverts.
    """
    items = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Adzuna response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        company = item.get("company")
        company_name = company.get("display_name") if isinstance(company, dict) else company
        location_obj = item.get("location")
        if isinstance(location_obj, dict):
            location = _s(location_obj.get("display_name"))
            if not location:
                location = ", ".join(_as_list(location_obj.get("area")))
        else:
            location = _s(location_obj)
        category = item.get("category")
        category_label = category.get("label") if isinstance(category, dict) else category
        title = _s(item.get("title"))
        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("redirect_url"),
            title=title,
            company=company_name,
            location=location or KEYED_DEFAULT_LOCATION,
            description=item.get("description") or "",
            url=item.get("redirect_url"),
            tags=_clean_tags(category_label, item.get("contract_type"), item.get("contract_time")),
            published_at=date_only(item.get("created")),
            remote=_infer_remote(location),
            worldwide=is_worldwide_location(location),
            description_is_html=False,
            attribution_label=ADZUNA_ATTRIBUTION_LABEL,
            attribution_url=ADZUNA_ATTRIBUTION_URL,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_jooble_jobs(payload: Any, source: str = "Jooble · India") -> List[Job]:
    """Normalise one page of Jooble search results (expired vacancies skipped)."""
    items = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Jooble response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict) or _as_bool(item.get("expired")):
            continue
        location = _s(item.get("location"))
        snippet = str(item.get("snippet") or "")
        salary = _s(item.get("salary"))
        if salary and snippet:
            description = f"Salary: {salary} · {snippet}"
        elif salary:
            description = f"Salary: {salary}"
        else:
            description = snippet
        origin = _s(item.get("source"))
        origin_tag = origin if origin and origin.lower() != "jooble" else ""
        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("link"),
            title=item.get("title"),
            company=item.get("company"),
            location=location or KEYED_DEFAULT_LOCATION,
            description=description,
            url=item.get("link"),
            tags=_clean_tags(item.get("type"), origin_tag),
            published_at=date_only(item.get("updated")),
            remote=_infer_remote(location),
            worldwide=is_worldwide_location(location),
            description_is_html=True,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_greenhouse_jobs(payload: Any, source: str, company: str = "") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Greenhouse response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        location_obj = item.get("location")
        if isinstance(location_obj, dict):
            location = _s(location_obj.get("name"))
        else:
            location = _s(location_obj)
        remote = _infer_remote(location)
        worldwide = is_worldwide_location(location) or (remote and _is_generic_remote(location))
        departments = [
            dept.get("name")
            for dept in (item.get("departments") or [])
            if isinstance(dept, dict) and dept.get("name")
        ]
        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("requisition_id") or item.get("absolute_url"),
            title=item.get("title"),
            company=company or item.get("company_name"),
            location=location or ("Remote" if remote else ""),
            description=item.get("content") or "",
            url=item.get("absolute_url"),
            tags=_clean_tags(departments),
            published_at=date_only(item.get("first_published") or item.get("updated_at")),
            remote=remote or worldwide,
            worldwide=worldwide,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_lever_jobs(payload: Any, source: str, company: str = "") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("postings") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Lever response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        locations: List[str] = []
        seen_locations = set()
        raw_locations = [categories.get("location")] + list(categories.get("allLocations") or [])
        for value in raw_locations:
            text = _s(value)
            key = text.lower()
            if text and key not in seen_locations:
                seen_locations.add(key)
                locations.append(text)
        location = "; ".join(locations)
        country = _s(item.get("country")).upper()
        country_name = _COUNTRY_NAMES.get(country, country)
        workplace = _s(item.get("workplaceType")).lower()

        # Lever exposes country separately, so make it visible in the location string.
        if country == "IN" and not is_india_location(location):
            if not location:
                location = "India"
            elif location.lower() == "remote":
                location = "Remote, India"
            elif location.lower() == "multiple":
                location = "Multiple locations, India"
            else:
                location = f"{location}, India"
        elif (
            country
            and country != "IN"
            and location.lower() == "remote"
            and country_name.lower() not in location.lower()
        ):
            location = f"Remote, {country_name}"

        if workplace == "remote":
            remote = True
        elif workplace in {"hybrid", "onsite", "on-site"}:
            remote = False
        elif workplace == "unspecified":
            remote = _infer_remote(location)
        else:
            remote = _infer_remote(location)
        worldwide = is_worldwide_location(location) or (remote and _is_generic_remote(location))

        # Lever splits a posting into short plain-text intro fields plus HTML
        # lists. Put requirement-style lists before other lists and long
        # "About us" boilerplate so truncation does not drop the skills.
        description_parts: List[str] = []
        for field in ("openingPlain", "descriptionPlain"):
            plain_part = _s(item.get(field))
            if plain_part:
                description_parts.append(plain_part)

        list_entries = [entry for entry in (item.get("lists") or []) if isinstance(entry, dict)]

        def _list_priority(entry: Dict[str, Any]) -> int:
            heading = _s(entry.get("text")).lower()
            if any(
                key in heading
                for key in (
                    "need",
                    "requir",
                    "qualif",
                    "skill",
                    "must",
                    "nice",
                    "about you",
                    "who you are",
                    "experience",
                )
            ):
                return 0
            if any(key in heading for key in ("benefit", "perk", "what we offer", "why join", "about us")):
                return 2
            return 1

        for entry in sorted(list_entries, key=_list_priority):
            heading = _s(entry.get("text"))
            content = normalize_whitespace(strip_html(str(entry.get("content") or "")))
            if heading and content:
                description_parts.append(f"{heading}: {content}")
            elif content:
                description_parts.append(content)
            elif heading:
                description_parts.append(heading)

        for field in ("closingPlain", "additionalPlain"):
            plain_part = _s(item.get(field))
            if plain_part:
                description_parts.append(plain_part)

        # Keep the plain-text fields raw and pass description_is_html=False so
        # code-like snippets (for example C++ template syntax) are not stripped.
        description = "\n\n".join(description_parts)
        description_is_html = False
        if not description:
            # Some boards (for example Paytm) leave the plain-text fields empty
            # and only populate the HTML "description" field.
            description = normalize_whitespace(str(item.get("description") or ""))
            description_is_html = True

        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("hostedUrl"),
            title=item.get("text"),
            company=company,
            location=location or ("Remote" if remote else ""),
            description=description,
            url=item.get("applyUrl") or item.get("hostedUrl"),
            tags=_clean_tags(categories.get("team"), categories.get("commitment"), categories.get("department")),
            published_at=date_only(item.get("createdAt")),
            remote=remote,
            worldwide=worldwide,
            description_is_html=description_is_html,
        )
        if job:
            jobs.append(job)
    return jobs


def parse_ashby_jobs(payload: Any, source: str, company: str = "") -> List[Job]:
    items = payload if isinstance(payload, list) else payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected Ashby response")
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict) or item.get("isListed") is False:
            continue
        countries: List[str] = []
        seen_locations = set()
        raw_locations = [item.get("location")]
        for secondary in item.get("secondaryLocations") or []:
            if isinstance(secondary, dict):
                raw_locations.append(secondary.get("location"))
            elif isinstance(secondary, str):
                raw_locations.append(secondary)
        for value in raw_locations:
            text = _s(value)
            key = text.lower()
            if text and key not in seen_locations:
                seen_locations.add(key)
                countries.append(text)
        location = "; ".join(countries)

        workplace = _s(item.get("workplaceType")).lower()
        remote = _as_bool(item.get("isRemote")) or workplace == "remote"
        if workplace in {"hybrid", "onsite", "on-site"}:
            remote = False
        if not location:
            location = "Remote" if remote else ""
        worldwide = is_worldwide_location(location) or (remote and _is_generic_remote(location))

        plain_description = item.get("descriptionPlain")
        if plain_description:
            description = plain_description
            description_is_html = False
        else:
            description = item.get("descriptionHtml") or ""
            description_is_html = True

        job = _make_job(
            source=source,
            native_id=item.get("id") or item.get("jobUrl"),
            title=item.get("title"),
            company=company,
            location=location,
            description=description,
            url=item.get("applyUrl") or item.get("jobUrl"),
            tags=_clean_tags(item.get("department"), item.get("team"), item.get("employmentType")),
            published_at=date_only(item.get("publishedAt")),
            remote=remote,
            worldwide=worldwide,
            description_is_html=description_is_html,
        )
        if job:
            jobs.append(job)
    return jobs


# ---- Workable (official jobs.md feeds) ------------------------------------------------


_WORKABLE_VIEW_RE = re.compile(r"/jobs/view/([A-Za-z0-9]+)(?:\.md)?/?$")
_WORKABLE_CODE_RE = re.compile(r"^[A-Za-z0-9]+$")
_WORKABLE_LOCATION_SUFFIX_RE = re.compile(r"\s*\((remote|hybrid|on[- ]?site)\)\s*$", re.IGNORECASE)
_MD_SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")


def _split_md_row(line: str) -> List[str]:
    """Split a markdown table row into cells, honouring escaped pipes."""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return [cell.replace("\\|", "|").strip() for cell in re.split(r"(?<!\\)\|", text)]


def _plain_md_cell(value: str) -> str:
    """Strip simple markdown markers from one table cell."""
    text = str(value or "").strip()
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(\*\*|__|`)(.+?)\1", r"\2", text)
    return normalize_whitespace(text)


_WORKABLE_PLACEHOLDERS = frozenset({"", "—", "–", "-", "n/a", "none"})


def _workable_text(value: Any) -> str:
    """Clean a Workable field, turning placeholder dashes into an empty string."""
    text = _plain_md_cell(value)
    return "" if text.lower() in _WORKABLE_PLACEHOLDERS else text


def _strip_markdown_light(text: str) -> str:
    """Turn Workable's simple markdown into readable plain text."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not value.strip():
        return ""
    value = re.sub(r"```[^\n]*\n?", " ", value)
    value = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]*)\]\((?:https?://|mailto:)[^)]*\)", r"\1", value)
    value = re.sub(r"^[ \t]{0,3}#{1,6}[ \t]+", "", value, flags=re.MULTILINE)
    value = re.sub(r"^[ \t]{0,3}>[ \t]?", "", value, flags=re.MULTILINE)
    value = re.sub(r"^[ \t]*(?:[-*_][ \t]*){3,}$", " ", value, flags=re.MULTILINE)
    value = re.sub(r"\*\*(.+?)\*\*", r"\1", value, flags=re.DOTALL)
    value = re.sub(r"__(.+?)__", r"\1", value, flags=re.DOTALL)
    value = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])", r"\1", value)
    return value


def parse_workable_jobs_table(markdown: Any, token: str = "") -> List[Dict[str, str]]:
    """Parse the markdown table returned by ``apply.workable.com/{token}/jobs.md``.

    Returns one dict per job row (code, title, department, location,
    employment_type, salary, posted, url). A page with a valid header but no
    rows returns ``[]``; anything without a table header raises ``SourceError``.
    """
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise SourceError("empty Workable response")
    header: Optional[List[str]] = None
    rows: List[Dict[str, str]] = []
    for raw_line in text.split("\n"):
        stripped = raw_line.strip()
        if not stripped.startswith("|"):
            continue
        cells = _split_md_row(stripped)
        if header is None:
            lowered = [cell.strip().lower() for cell in cells]
            if "title" in lowered:
                header = lowered
            continue
        if cells and all(_MD_SEPARATOR_CELL_RE.match(cell.replace(" ", "")) for cell in cells if cell):
            continue
        record = {name: (cells[index] if index < len(cells) else "") for index, name in enumerate(header)}
        title = _plain_md_cell(record.get("title", ""))
        details_cell = record.get("details", "")
        link_match = re.search(r"\((https?://[^)\s]+)\)", details_cell)
        detail_url = link_match.group(1) if link_match else ""
        code = ""
        if detail_url:
            code_match = _WORKABLE_VIEW_RE.search(urlsplit(detail_url).path)
            if code_match:
                code = code_match.group(1)
            else:
                tail = urlsplit(detail_url).path.rstrip("/").rsplit("/", 1)[-1]
                code = tail[:-3] if tail.endswith(".md") else tail
        if not title or not code or not _WORKABLE_CODE_RE.match(code):
            continue
        canonical = f"https://apply.workable.com/{quote(token)}/j/{code}/" if token else ""
        rows.append(
            {
                "code": code,
                "title": title,
                "department": _workable_text(record.get("department", "")),
                "location": _workable_text(record.get("location", "")),
                "employment_type": _workable_text(record.get("type", "")),
                "salary": _workable_text(record.get("salary", "")),
                "posted": _plain_md_cell(record.get("posted", "")),
                "url": canonical or detail_url,
            }
        )
    if header is None:
        raise SourceError("unexpected Workable response")
    return rows


def parse_workable_job_detail(markdown: Any) -> Dict[str, str]:
    """Parse a Workable ``jobs/view/{CODE}.md`` page into its fields."""
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    detail: Dict[str, str] = {
        "title": "",
        "company": "",
        "location": "",
        "employment_type": "",
        "posted": "",
        "workplace": "",
        "department": "",
        "salary": "",
        "description": "",
        "apply_url": "",
    }
    if not text.strip():
        return detail

    lines = text.split("\n")
    # Drop the "Powered by Workable" footer so it never leaks into descriptions.
    for index, line in enumerate(lines):
        if line.strip().lower().startswith("powered by"):
            lines = lines[:index]
            break

    desc_start: Optional[int] = None
    apply_start: Optional[int] = None
    for index, raw_line in enumerate(lines):
        line = raw_line.strip()
        if raw_line.startswith("# ") and not detail["title"]:
            detail["title"] = _plain_md_cell(raw_line[2:])
            continue
        if raw_line.startswith("> ") and not detail["location"]:
            meta = raw_line[2:].strip()
            posted_match = re.search(r"\s*·\s*Posted\s+(\d{4}-\d{2}-\d{2})\s*$", meta)
            if posted_match:
                detail["posted"] = posted_match.group(1)
                meta = meta[: posted_match.start()].rstrip()
            parts = [part.strip() for part in meta.split("·")]
            if parts:
                detail["company"] = _workable_text(parts[0])
            if len(parts) > 1:
                detail["location"] = _workable_text(parts[1])
            if len(parts) > 2:
                detail["employment_type"] = _workable_text(parts[2])
            continue
        field_match = re.match(r"^\*\*([^*]+?):\*\*\s*(.*)$", line)
        if field_match and desc_start is None:
            key = field_match.group(1).strip().lower()
            value = field_match.group(2).strip()
            if key == "workplace":
                detail["workplace"] = value.lower().replace("-", "_").replace(" ", "_")
            elif key == "department":
                detail["department"] = _workable_text(value)
            elif key == "salary":
                detail["salary"] = _workable_text(value)
            continue
        if line == "## Apply":
            apply_start = index
            break
        if raw_line.startswith("## ") and desc_start is None:
            # Most pages start with "## Description", but a few jump straight to
            # "## Requirements" (or another section). Either way, everything up
            # to "## Apply" is job content.
            desc_start = index + 1 if line == "## Description" else index
            continue

    if desc_start is not None:
        end = apply_start if apply_start is not None and apply_start > desc_start else len(lines)
        body = lines[desc_start:end]
        while body and (not body[-1].strip() or re.fullmatch(r"-{3,}", body[-1].strip())):
            body.pop()
        # Everything from the first content section to "## Apply" is job content,
        # including extra sections such as "## Requirements" or "## Benefits".
        detail["description"] = _strip_markdown_light("\n".join(body)).strip()

    apply_match = re.search(r"\[Apply at [^\]]*\]\((https?://[^)\s]+)\)", text)
    if apply_match:
        detail["apply_url"] = clean_url(apply_match.group(1))
    return detail


def _workable_location(raw_location: Any) -> Tuple[str, str]:
    """Strip a trailing "(Remote)/(Hybrid)/(On-site)" hint from a Workable location."""
    value = normalize_whitespace(str(raw_location or ""))
    if value in {"—", "–", "-"}:
        value = ""
    hint = ""
    match = _WORKABLE_LOCATION_SUFFIX_RE.search(value)
    if match:
        hint = match.group(1).lower().replace("-", "").replace(" ", "")
        value = value[: match.start()].strip()
    if value in {"—", "–", "-"}:
        value = ""
    return value, hint


def parse_workable_jobs(
    rows: Sequence[Dict[str, str]],
    details: Optional[Dict[str, Any]] = None,
    *,
    source: str = "Workable",
    company: str = "",
    token: str = "",
) -> List[Job]:
    """Build jobs from Workable list rows plus optional detail markdown by code.

    Rows without a usable detail page still become jobs from their list-row
    metadata, so one failed detail request never hides a vacancy.
    """
    detail_map = details or {}
    jobs: List[Job] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = _s(row.get("code"))
        raw_detail = detail_map.get(code) if code else None
        detail = parse_workable_job_detail(raw_detail) if raw_detail else {}
        title = _s(row.get("title")) or detail.get("title", "")
        location, hint = _workable_location(row.get("location") or detail.get("location", ""))
        if not location and detail.get("location"):
            location, detail_hint = _workable_location(detail.get("location"))
            hint = hint or detail_hint
        workplace = detail.get("workplace") or hint
        if workplace == "remote":
            remote = True
        elif workplace in {"hybrid", "onsite"}:
            remote = False
        else:
            remote = _infer_remote(location)
        if not location and remote:
            location = "Remote"
        worldwide = is_worldwide_location(location) or (remote and _is_generic_remote(location))
        url = detail.get("apply_url") or ""
        if not url and token and code:
            url = f"https://apply.workable.com/{quote(token)}/j/{code}/"
        if not url:
            url = _s(row.get("url"))
        job = _make_job(
            source=source,
            native_id=code or url,
            title=title,
            company=company or detail.get("company", ""),
            location=location,
            description=detail.get("description", ""),
            url=url,
            tags=_clean_tags(
                _workable_text(row.get("department", "")),
                _workable_text(detail.get("department", "")),
                _workable_text(row.get("employment_type", "")),
                _workable_text(detail.get("employment_type", "")),
            ),
            published_at=date_only(row.get("posted")) or date_only(detail.get("posted")),
            remote=remote,
            worldwide=worldwide,
            description_is_html=False,
        )
        if job:
            jobs.append(job)
    return jobs


# ---- SmartRecruiters (public postings API) --------------------------------------------


_SR_SECTION_ORDER: Tuple[str, ...] = (
    "jobDescription",
    "qualifications",
    "additionalInformation",
    "companyDescription",
)


def _nested_label(value: Any) -> str:
    """Return the label/name from SmartRecruiters ``{id, label}`` objects."""
    if isinstance(value, dict):
        return _s(value.get("label") or value.get("name") or value.get("id"))
    return _s(value)


def smartrecruiters_location(item: Dict[str, Any], detail: Optional[Dict[str, Any]] = None) -> Tuple[str, bool, bool]:
    """Return (display location, remote, worldwide) for a posting summary/detail."""
    merged: Dict[str, Any] = {}
    if isinstance(item.get("location"), dict):
        merged.update(item["location"])
    if isinstance(detail, dict) and isinstance(detail.get("location"), dict):
        for key, value in detail["location"].items():
            if value not in (None, ""):
                merged[key] = value

    country_raw = _s(merged.get("country"))
    country = _COUNTRY_NAMES.get(country_raw.upper(), "")
    if not country and country_raw:
        country = country_raw.title()

    parts: List[str] = []
    seen = set()
    for value in (_s(merged.get("city")), _s(merged.get("region")), country):
        key = value.lower()
        if value and key not in seen:
            seen.add(key)
            parts.append(value)
    location = ", ".join(parts)
    if not location:
        raw_full = _s(merged.get("fullLocation"))
        location = _s(re.sub(r"(?:\s*,\s*){2,}", ", ", raw_full)).strip(", ")

    remote = _as_bool(merged.get("remote")) and not _as_bool(merged.get("hybrid"))
    worldwide = is_worldwide_location(location) or (remote and _is_generic_remote(location))
    return location, remote, worldwide


def smartrecruiters_item_relevant(item: Any) -> bool:
    """True when a SmartRecruiters list item is India-located or open worldwide."""
    if not isinstance(item, dict):
        return False
    location, _remote, worldwide = smartrecruiters_location(item)
    country = ""
    if isinstance(item.get("location"), dict):
        country = _s(item["location"].get("country")).lower()
    return country == "in" or is_india_location(location) or worldwide


def _smartrecruiters_description(detail: Dict[str, Any]) -> str:
    """Join SmartRecruiters job-ad sections, putting requirements before boilerplate."""
    job_ad = detail.get("jobAd") if isinstance(detail.get("jobAd"), dict) else {}
    sections = job_ad.get("sections") if isinstance(job_ad.get("sections"), dict) else {}
    keys = list(_SR_SECTION_ORDER) + [key for key in sections if key not in _SR_SECTION_ORDER]
    parts: List[str] = []
    for key in keys:
        section = sections.get(key)
        if not isinstance(section, dict):
            continue
        text = str(section.get("text") or "").strip()
        if not text:
            continue
        title = _s(section.get("title"))
        if title:
            parts.append(f"<p><strong>{html.escape(title)}</strong></p>")
        parts.append(text)
    return "\n".join(parts)


def parse_smartrecruiters_jobs(
    payload: Any,
    source: str = "SmartRecruiters",
    company: str = "",
    details: Optional[Dict[str, Any]] = None,
    token: str = "",
) -> List[Job]:
    """Build jobs from a SmartRecruiters postings payload and optional details.

    ``payload`` may be the list response dict (``{"content": [...]}``) or a
    plain list of posting summaries. ``details`` maps a posting id to its
    detail response. Postings marked inactive in their detail are skipped.
    """
    items = payload if isinstance(payload, list) else payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError("unexpected SmartRecruiters response")
    detail_map = details or {}
    jobs: List[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        posting_id = _s(item.get("id"))
        raw_detail = detail_map.get(posting_id) if posting_id else None
        detail = raw_detail if isinstance(raw_detail, dict) else {}
        if detail.get("active") is False:
            continue
        location, remote, worldwide = smartrecruiters_location(item, detail if detail else None)
        url = clean_url(detail.get("postingUrl"))
        if not url and token and posting_id:
            url = f"https://jobs.smartrecruiters.com/{quote(token)}/{quote(posting_id)}"
        description_html = _smartrecruiters_description(detail) if detail else ""
        job = _make_job(
            source=source,
            native_id=posting_id or url,
            title=item.get("name") or detail.get("name"),
            company=company
            or _nested_label(detail.get("company"))
            or _nested_label(item.get("company")),
            location=location,
            description=description_html,
            url=url,
            tags=_clean_tags(
                _nested_label(item.get("department")) or _nested_label(detail.get("department")),
                _nested_label(item.get("function")) or _nested_label(detail.get("function")),
                _nested_label(item.get("typeOfEmployment")) or _nested_label(detail.get("typeOfEmployment")),
            ),
            published_at=date_only(item.get("releasedDate")) or date_only(detail.get("releasedDate")),
            remote=remote,
            worldwide=worldwide,
            description_is_html=True,
        )
        if job:
            jobs.append(job)
    return jobs


# --------------------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------------------


def _short_error(exc: BaseException, secrets: Sequence[str] = ()) -> str:
    if isinstance(exc, requests.Timeout):
        return "timed out"
    if isinstance(exc, requests.ConnectionError):
        return "network error"
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
    # Never let a keyed URL (Adzuna query string, Jooble path) leak into the UI.
    message = redact_secrets(message, extra=secrets)
    return truncate(message, 160)


def _new_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/rss+xml, application/xml, text/xml, */*",
        }
    )
    return session


def _get(
    session: requests.Session,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    timeout: Tuple[float, float] = DEFAULT_TIMEOUT,
    attempts: int = 2,
) -> requests.Response:
    """GET with one polite retry for timeouts, connection errors, 429, and 5xx."""
    last_error: Optional[BaseException] = None
    for attempt in range(max(1, attempts)):
        try:
            response = session.get(url, params=params, timeout=timeout)
            if response.status_code >= 500 or response.status_code == 429:
                if attempt + 1 < attempts:
                    time.sleep(0.5)
                    continue
            if response.status_code >= 400:
                raise SourceError(f"HTTP {response.status_code}")
            return response
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.5)
                continue
            raise
    if last_error is not None:
        raise last_error
    raise SourceError("request failed")


def _get_json(
    session: requests.Session,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    timeout: Tuple[float, float] = DEFAULT_TIMEOUT,
    attempts: int = 2,
) -> Any:
    response = _get(session, url, params=params, timeout=timeout, attempts=attempts)
    try:
        return response.json()
    except ValueError as exc:
        raise SourceError("invalid JSON response") from exc


def _post_json(
    session: requests.Session,
    url: str,
    *,
    json_body: Dict[str, Any],
    timeout: Tuple[float, float] = DEFAULT_TIMEOUT,
    attempts: int = 2,
) -> Any:
    """POST JSON, retrying once only for timeouts, connection errors, and 5xx.

    A 429 is not retried: Jooble's free plan returns it when the 100-request
    daily quota for the key is exhausted, so an immediate retry cannot succeed
    and would only spend another request.
    """
    last_error: Optional[BaseException] = None
    for attempt in range(max(1, attempts)):
        try:
            response = session.post(url, json=json_body, timeout=timeout)
            if response.status_code >= 500:
                if attempt + 1 < attempts:
                    time.sleep(0.5)
                    continue
            if response.status_code >= 400:
                raise SourceError(f"HTTP {response.status_code}")
            try:
                return response.json()
            except ValueError as exc:
                raise SourceError("invalid JSON response") from exc
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.5)
                continue
            raise
    if last_error is not None:
        raise last_error
    raise SourceError("request failed")


def _fetch_jobicy(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    jobs: List[Job] = []
    cursor: Optional[str] = None
    with _new_session() as session:
        for page in range(JOBICY_PAGES):
            params: Dict[str, Any] = {"count": JOBICY_PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor
            try:
                payload = _get_json(session, "https://jobicy.com/api/jobs", params=params, timeout=timeout)
            except Exception:
                if page == 0:
                    raise
                break
            jobs.extend(parse_jobicy_jobs(payload, spec.key))
            cursor = payload.get("nextCursor") if isinstance(payload, dict) else None
            has_more = bool(payload.get("hasMore", True)) if isinstance(payload, dict) else False
            if not cursor or not has_more:
                break
    return jobs


def _fetch_himalayas(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    jobs: List[Job] = []
    cursor: Optional[str] = None
    with _new_session() as session:
        for page in range(HIMALAYAS_PAGES):
            params: Dict[str, Any] = {"limit": HIMALAYAS_PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor
            try:
                payload = _get_json(session, "https://himalayas.app/jobs/api", params=params, timeout=timeout)
            except Exception:
                if page == 0:
                    raise
                break
            batch = payload.get("jobs") if isinstance(payload, dict) else None
            if not isinstance(batch, list):
                raise SourceError("unexpected Himalayas response")
            jobs.extend(parse_himalayas_jobs(batch, spec.key))
            cursor = payload.get("nextCursor")
            if not cursor or not batch:
                break
    return jobs


def _fetch_remoteok(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    with _new_session() as session:
        payload = _get_json(session, "https://remoteok.com/api", timeout=timeout)
    return parse_remoteok_jobs(payload, spec.key)


def _fetch_wwr(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    with _new_session() as session:
        response = _get(
            session,
            "https://weworkremotely.com/categories/remote-programming-jobs.rss",
            timeout=timeout,
        )
    return parse_wwr_rss(response.content, spec.key)


def _fetch_arbeitnow(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    with _new_session() as session:
        payload = _get_json(session, "https://www.arbeitnow.com/api/job-board-api", timeout=timeout)
    return parse_arbeitnow_jobs(payload, spec.key)


def _fetch_remotive(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    with _new_session() as session:
        payload = _get_json(session, "https://remotive.com/api/remote-jobs", timeout=timeout)
    return parse_remotive_jobs(payload, spec.key)


def _fetch_greenhouse(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{quote(spec.token)}/jobs"
    with _new_session() as session:
        payload = _get_json(session, url, params={"content": "true"}, timeout=timeout)
    return _filter_india_relevant(parse_greenhouse_jobs(payload, spec.key, company=spec.company))


def _fetch_lever(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    url = f"https://api.lever.co/v0/postings/{quote(spec.token)}"
    with _new_session() as session:
        payload = _get_json(session, url, params={"mode": "json"}, timeout=timeout)
    return _filter_india_relevant(parse_lever_jobs(payload, spec.key, company=spec.company))


def _fetch_ashby(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{quote(spec.token)}"
    with _new_session() as session:
        payload = _get_json(session, url, timeout=timeout)
    return _filter_india_relevant(parse_ashby_jobs(payload, spec.key, company=spec.company))


def _workable_detail_url(token: str, code: str) -> str:
    return f"https://apply.workable.com/{quote(token, safe='')}/jobs/view/{quote(code, safe='')}.md"


def _fetch_workable(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    """Fetch Workable's official India-filtered jobs.md feed plus detail pages.

    The list is processed in one request; each detail page is a small markdown
    file fetched concurrently over a bounded pool of worker-local sessions. A
    failed detail page falls back to the list-row metadata, never dropping the
    vacancy.
    """
    token = quote(spec.token, safe="")
    list_url = f"https://apply.workable.com/{token}/jobs.md"
    with _new_session() as session:
        response = _get(
            session,
            list_url,
            params={"location[0][country]": WORKABLE_LIST_COUNTRY},
            timeout=timeout,
        )
    rows = parse_workable_jobs_table(response.text, token=spec.token)[:WORKABLE_MAX_DETAILS]
    details: Dict[str, str] = {}
    if rows:
        local = threading.local()
        sessions: List[requests.Session] = []
        sessions_lock = threading.Lock()

        def worker_session() -> requests.Session:
            session_obj = getattr(local, "session", None)
            if session_obj is None:
                session_obj = _new_session()
                local.session = session_obj
                with sessions_lock:
                    sessions.append(session_obj)
            return session_obj

        def fetch_detail(code: str) -> Tuple[str, str]:
            try:
                detail_response = _get(worker_session(), _workable_detail_url(spec.token, code), timeout=timeout)
            except Exception:  # noqa: BLE001 - one bad detail page must not fail the source
                return code, ""
            return code, detail_response.text

        try:
            with ThreadPoolExecutor(max_workers=WORKABLE_DETAIL_WORKERS, thread_name_prefix="jobfit-workable") as pool:
                for code, text in pool.map(fetch_detail, [row["code"] for row in rows]):
                    if text:
                        details[code] = text
        finally:
            for session_obj in sessions:
                session_obj.close()
    jobs = parse_workable_jobs(rows, details, source=spec.key, company=spec.company, token=spec.token)
    return _filter_india_relevant(jobs)


def _smartrecruiters_postings_url(token: str, posting_id: str = "") -> str:
    base = f"https://api.smartrecruiters.com/v1/companies/{quote(token, safe='')}/postings"
    if posting_id:
        return f"{base}/{quote(posting_id, safe='')}"
    return base


def _fetch_smartrecruiters(spec: SourceSpec, timeout: Tuple[float, float], _context: Optional[FetchContext] = None) -> List[Job]:
    """Scan SmartRecruiters list pages, then fetch details for the newest India roles.

    The list endpoint has no descriptions, so only India / worldwide-relevant
    postings (capped at SMARTRECRUITERS_MAX_DETAILS, newest first) are included
    and enriched with their detail endpoint.
    """
    list_url = _smartrecruiters_postings_url(spec.token)
    items: List[Dict[str, Any]] = []
    total_found: Optional[int] = None
    with _new_session() as session:
        for page in range(SMARTRECRUITERS_MAX_PAGES):
            params = {"limit": SMARTRECRUITERS_PAGE_SIZE, "offset": page * SMARTRECRUITERS_PAGE_SIZE}
            try:
                payload = _get_json(session, list_url, params=params, timeout=timeout)
            except Exception:
                if page == 0:
                    raise
                break
            content = payload.get("content") if isinstance(payload, dict) else None
            if not isinstance(content, list):
                raise SourceError("unexpected SmartRecruiters response")
            batch = [item for item in content if isinstance(item, dict)]
            items.extend(batch)
            if total_found is None:
                try:
                    total_found = int(payload.get("totalFound"))
                except (TypeError, ValueError):
                    total_found = None
            if len(content) < SMARTRECRUITERS_PAGE_SIZE or not content:
                break
            if total_found is not None and len(items) >= total_found:
                break

    relevant = [item for item in items if smartrecruiters_item_relevant(item)]
    relevant.sort(key=lambda item: _s(item.get("releasedDate")), reverse=True)
    selected = relevant[:SMARTRECRUITERS_MAX_DETAILS]
    details: Dict[str, Any] = {}
    if selected:
        local = threading.local()
        sessions: List[requests.Session] = []
        sessions_lock = threading.Lock()

        def worker_session() -> requests.Session:
            session_obj = getattr(local, "session", None)
            if session_obj is None:
                session_obj = _new_session()
                local.session = session_obj
                with sessions_lock:
                    sessions.append(session_obj)
            return session_obj

        def fetch_detail(posting_id: str) -> Tuple[str, Optional[Dict[str, Any]]]:
            try:
                detail = _get_json(
                    worker_session(),
                    _smartrecruiters_postings_url(spec.token, posting_id),
                    timeout=timeout,
                )
            except Exception:  # noqa: BLE001 - list metadata still yields a usable job
                return posting_id, None
            return posting_id, detail if isinstance(detail, dict) else None

        posting_ids = [_s(item.get("id")) for item in selected if _s(item.get("id"))]
        try:
            with ThreadPoolExecutor(
                max_workers=SMARTRECRUITERS_DETAIL_WORKERS, thread_name_prefix="jobfit-smartrecruiters"
            ) as pool:
                for posting_id, detail in pool.map(fetch_detail, posting_ids):
                    if detail is not None:
                        details[posting_id] = detail
        finally:
            for session_obj in sessions:
                session_obj.close()

    jobs = parse_smartrecruiters_jobs(
        selected, source=spec.key, company=spec.company, details=details, token=spec.token
    )
    return _filter_india_relevant(jobs)


def _keyed_search_location(value: str) -> str:
    """Location sent to India-only search APIs: the requested place, else India."""
    cleaned = normalize_whitespace(str(value or ""))
    if not cleaned or cleaned.lower() in _NON_PLACE_LOCATIONS:
        return KEYED_DEFAULT_LOCATION
    return cleaned


def _friendly_keyed_error(exc: BaseException, spec: SourceSpec) -> BaseException:
    """Add a secret-free hint for the common keyed-source HTTP failures."""
    if not isinstance(exc, SourceError):
        return exc
    message = str(exc)
    env_names = " and ".join(key_env_vars(spec))
    if message in {"HTTP 401", "HTTP 403"}:
        return SourceError(f"{message} — check {env_names} (and that the key is valid for India)")
    if message == "HTTP 429":
        return SourceError(f"{message} — quota or rate limit reached; try again later")
    return exc


def _fetch_adzuna(spec: SourceSpec, timeout: Tuple[float, float], context: FetchContext) -> List[Job]:
    """Search Adzuna India once per active role keyword (max 4 requests)."""
    creds = credentials_for("adzuna")
    if len(creds) < 2 or not all(creds):
        raise SourceError(missing_key_message(spec))
    if not context.role_queries:
        raise SourceError("no role keywords in the current filters")
    app_id, app_key = creds[0], creds[1]
    place = _keyed_search_location(context.location)
    jobs: List[Job] = []
    with _new_session() as session:
        for index, query in enumerate(context.role_queries):
            params: Dict[str, Any] = {
                "app_id": app_id,
                "app_key": app_key,
                "results_per_page": ADZUNA_RESULTS_PER_PAGE,
                "what": query,
                "where": place,
                "max_days_old": ADZUNA_MAX_DAYS_OLD,
                "content-type": "application/json",
            }
            try:
                # One counted request per query, no automatic retry: the local
                # quota guard records every call so the free plan cannot be overspent.
                quota.consume("adzuna")
            except quota.QuotaExceeded as exc:
                if index == 0:
                    raise SourceError(str(exc)) from exc
                break
            try:
                payload = _get_json(
                    session, ADZUNA_SEARCH_URL, params=params, timeout=timeout, attempts=1
                )
                batch = parse_adzuna_jobs(payload, spec.key)
            except Exception as exc:  # noqa: BLE001 - keep earlier queries' results
                if index == 0:
                    raise _friendly_keyed_error(exc, spec) from exc
                break
            jobs.extend(batch)
    return jobs


def _jooble_url(key: str) -> str:
    return f"https://{JOOBLE_COUNTRY_HOST}/api/{quote(key, safe='')}"


def _fetch_jooble(spec: SourceSpec, timeout: Tuple[float, float], context: FetchContext) -> List[Job]:
    """Search Jooble India once per active role keyword (max 4 requests)."""
    creds = credentials_for("jooble")
    key = creds[0] if creds else ""
    if not key:
        raise SourceError(missing_key_message(spec))
    if not context.role_queries:
        raise SourceError("no role keywords in the current filters")
    place = _keyed_search_location(context.location)
    url = _jooble_url(key)
    jobs: List[Job] = []
    with _new_session() as session:
        for index, query in enumerate(context.role_queries):
            body: Dict[str, Any] = {
                "keywords": query,
                "location": place,
                "page": 1,
                "ResultOnPage": JOOBLE_RESULTS_PER_PAGE,
            }
            try:
                # One counted request per query, no automatic retry: the local
                # quota guard records every call so the daily free plan cannot be overspent.
                quota.consume("jooble")
            except quota.QuotaExceeded as exc:
                if index == 0:
                    raise SourceError(str(exc)) from exc
                break
            try:
                payload = _post_json(
                    session, url, json_body=body, timeout=timeout, attempts=1
                )
                batch = parse_jooble_jobs(payload, spec.key)
            except Exception as exc:  # noqa: BLE001 - keep earlier queries' results
                if index == 0:
                    raise _friendly_keyed_error(exc, spec) from exc
                break
            jobs.extend(batch)
    return jobs


_FETCHERS: Dict[str, Callable[[SourceSpec, Tuple[float, float], FetchContext], List[Job]]] = {
    "jobicy": _fetch_jobicy,
    "himalayas": _fetch_himalayas,
    "remoteok": _fetch_remoteok,
    "wwr": _fetch_wwr,
    "arbeitnow": _fetch_arbeitnow,
    "remotive": _fetch_remotive,
    "greenhouse": _fetch_greenhouse,
    "lever": _fetch_lever,
    "ashby": _fetch_ashby,
    "workable": _fetch_workable,
    "smartrecruiters": _fetch_smartrecruiters,
    "adzuna": _fetch_adzuna,
    "jooble": _fetch_jooble,
}


def fetch_source(
    spec: SourceSpec,
    timeout: Tuple[float, float] = DEFAULT_TIMEOUT,
    context: Optional[FetchContext] = None,
) -> SourceResult:
    """Fetch and normalize one source. Never raises; errors land in SourceResult."""
    started = time.perf_counter()
    ctx = context or FetchContext()
    fetcher = _FETCHERS.get(spec.platform)
    if fetcher is None:
        return SourceResult(
            source=spec.key,
            ok=False,
            error=f"unsupported platform: {spec.platform}",
            elapsed=time.perf_counter() - started,
        )
    if spec.requires_key and not source_configured(spec):
        return SourceResult(
            source=spec.key,
            ok=False,
            error=missing_key_message(spec),
            elapsed=time.perf_counter() - started,
        )
    try:
        jobs = dedupe_jobs(fetcher(spec, timeout, ctx))
        stamped = utc_now_iso()
        for job in jobs:
            job.fetched_at = stamped
        return SourceResult(source=spec.key, jobs=jobs, ok=True, elapsed=time.perf_counter() - started)
    except Exception as exc:  # noqa: BLE001 - one broken source must not break the app
        secrets = credentials_for(spec.platform) if spec.requires_key else ()
        return SourceResult(
            source=spec.key,
            ok=False,
            error=_short_error(exc, secrets=secrets),
            elapsed=time.perf_counter() - started,
        )


def fetch_sources(
    specs: Optional[Sequence[SourceSpec]] = None,
    timeout: Tuple[float, float] = DEFAULT_TIMEOUT,
    max_workers: int = DEFAULT_MAX_WORKERS,
    context: Optional[FetchContext] = None,
) -> List[SourceResult]:
    """Fetch several sources concurrently, returning results in input order."""
    selected: List[SourceSpec] = []
    seen = set()
    for spec in SOURCE_SPECS if specs is None else specs:
        if spec.key in seen:
            continue
        seen.add(spec.key)
        selected.append(spec)
    if not selected:
        return []

    ctx = context or FetchContext()
    workers = max(1, min(max_workers, len(selected)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="jobfit-source") as pool:
        futures = [pool.submit(fetch_source, spec, timeout, ctx) for spec in selected]
        return [future.result() for future in futures]


def group_sources_by_group(specs: Optional[Sequence[SourceSpec]] = None) -> List[Tuple[str, List[SourceSpec]]]:
    """Return source specs grouped in display order."""
    selected = list(SOURCE_SPECS if specs is None else specs)
    grouped: List[Tuple[str, List[SourceSpec]]] = []
    for group in GROUP_ORDER:
        members = [spec for spec in selected if spec.group == group]
        if members:
            grouped.append((group, members))
    return grouped
