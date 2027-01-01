"""Pure HTML builders and formatting helpers for the JobFit interface.

Every builder returns plain HTML with no blank lines so the blocks render
reliably through ``st.markdown(..., unsafe_allow_html=True)``. All text that
comes from job postings, resumes, or error messages is escaped.
"""

from __future__ import annotations

import hashlib
import html
import math
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, List, Optional, Sequence

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .ui import BoardSearch

from .filters import (
    EXPERIENCE_LABELS,
    SearchFilters,
    filter_jobs,
)
from .matcher import (
    GOOD_MATCH_THRESHOLD,
    PARTIAL_MATCH_THRESHOLD,
    SKILL_EVIDENCE_PRIOR_WEIGHT,
    STRONG_MATCH_THRESHOLD,
    TEXT_SIMILARITY_SCALE,
    fit_label,
)
from .models import Job, MatchResult, RankedJob
from .service import (
    STATUS_CACHED,
    STATUS_FAILED,
    STATUS_FALLBACK,
    STATUS_LIVE,
    STATUS_LIVE_ONLY,
    STATUS_NOT_CONFIGURED,
    STATUS_SKIPPED,
    STATUS_SNAPSHOT,
    STATUS_UNAVAILABLE,
    SearchOutcome,
    SourceStatus,
)
from .sources import GROUP_ORDER, SOURCE_SPECS, clean_url

RING_RADIUS = 26.0
RING_CIRCUMFERENCE = 2 * math.pi * RING_RADIUS

STATUS_TONE = {
    STATUS_LIVE: "live",
    STATUS_FALLBACK: "fallback",
    STATUS_CACHED: "cached",
    STATUS_SNAPSHOT: "snapshot",
    STATUS_FAILED: "failed",
    STATUS_UNAVAILABLE: "unavailable",
    STATUS_LIVE_ONLY: "keyed",
    STATUS_NOT_CONFIGURED: "unavailable",
    STATUS_SKIPPED: "unavailable",
}
STATUS_SHORT = {
    STATUS_LIVE: "Live",
    STATUS_FALLBACK: "Cached fallback",
    STATUS_CACHED: "Cached (limit)",
    STATUS_SNAPSHOT: "From snapshot",
    STATUS_FAILED: "Failed",
    STATUS_UNAVAILABLE: "Not in snapshot",
    STATUS_LIVE_ONLY: "Live only",
    STATUS_NOT_CONFIGURED: "Keys missing",
    STATUS_SKIPPED: "No keywords",
}

JD_INTERPRETATIONS = {
    "strong": "Strong overlap — your resume covers most of what this description emphasizes.",
    "good": "Good overlap — worth tailoring your resume to this posting before you apply.",
    "partial": "Partial overlap — you cover some of what it asks for; focus on the gaps below.",
    "low": "Low overlap — this description asks for a noticeably different skill set.",
}


# --------------------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------------------


def esc(value: object) -> str:
    """Escape text for HTML content and attribute values."""
    return html.escape("" if value is None else str(value), quote=True)


def _one_line(value: object) -> str:
    return " ".join(str(value or "").split())


def format_date(value: str) -> str:
    """Format an ISO date (YYYY-MM-DD) as ``29 Dec 2026``."""
    raw = (value or "").strip()
    if len(raw) < 10:
        return ""
    try:
        parsed = datetime.strptime(raw[:10], "%Y-%m-%d")
    except ValueError:
        return ""
    return f"{parsed.day} {parsed.strftime('%b %Y')}"


def format_timestamp(value: str) -> str:
    """Format an ISO timestamp as ``29 Dec 2026, 19:18 UTC``."""
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    return f"{parsed.day} {parsed.strftime('%b %Y, %H:%M')} UTC"


def format_pct(value: Optional[float]) -> str:
    """Format a 0–1 ratio as a percentage (one decimal when under 10%)."""
    if value is None:
        return "—"
    ratio = max(0.0, min(1.0, float(value)))
    if ratio < 0.1:
        return f"{ratio * 100:.1f}%"
    return f"{ratio * 100:.0f}%"


def score_tone(score: Optional[int]) -> str:
    """Return the visual band for a fit score: strong, good, partial, low, or none."""
    if score is None:
        return "none"
    if score >= STRONG_MATCH_THRESHOLD:
        return "strong"
    if score >= GOOD_MATCH_THRESHOLD:
        return "good"
    if score >= PARTIAL_MATCH_THRESHOLD:
        return "partial"
    return "low"


def similarity_phrase(similarity: float) -> str:
    """Plain-language description of raw TF-IDF wording similarity."""
    if similarity < 0.03:
        return "Little shared wording with your resume."
    if similarity < 0.08:
        return "Some shared wording with your resume."
    return "Strong shared wording with your resume."


# --------------------------------------------------------------------------------------
# Score ring and chips
# --------------------------------------------------------------------------------------


def score_ring(score: Optional[int], *, size: int = 64, show_label: bool = True) -> str:
    """Render the circular fit-score indicator as accessible SVG + label."""
    if score is None:
        tone = "none"
        display = "–"
        short = "Add resume"
        aria = "No fit score yet — add your resume to see it"
        progress = ""
    else:
        clamped = max(0, min(100, int(score)))
        tone = score_tone(clamped)
        display = str(clamped)
        short = fit_label(clamped).replace(" match", "")
        aria = f"Fit score {clamped} out of 100, {fit_label(clamped)}"
        if clamped > 0:
            offset = RING_CIRCUMFERENCE * (1 - clamped / 100.0)
            progress = (
                f'<circle class="jf-ring-value" cx="32" cy="32" r="{RING_RADIUS:g}" fill="none" '
                f'stroke-width="6" stroke-linecap="round" '
                f'stroke-dasharray="{RING_CIRCUMFERENCE:.2f}" '
                f'stroke-dashoffset="{offset:.2f}" transform="rotate(-90 32 32)"></circle>'
            )
        else:
            progress = ""
    label_html = (
        f'<span class="jf-ring-label" aria-hidden="true">{esc(short)}</span>'
        if show_label
        else ""
    )
    return (
        f'<span class="jf-score jf-score--{tone}" role="img" aria-label="{esc(aria)}">'
        f'<svg class="jf-ring" viewBox="0 0 64 64" width="{int(size)}" height="{int(size)}" '
        f'aria-hidden="true" focusable="false">'
        f'<circle class="jf-ring-track" cx="32" cy="32" r="{RING_RADIUS:g}" fill="none" stroke-width="6"></circle>'
        f"{progress}"
        f'<text class="jf-ring-num" x="32" y="32.5" text-anchor="middle" dominant-baseline="central">{esc(display)}</text>'
        f"</svg>{label_html}</span>"
    )


def render_chips(
    items: Sequence[str],
    kind: str = "neutral",
    *,
    limit: Optional[int] = None,
) -> str:
    """Render a row of skill/tag chips with an optional overflow counter."""
    values = [str(item) for item in items if str(item).strip()]
    if not values:
        return ""
    shown = values if limit is None else values[:limit]
    chips = [f'<span class="jf-chip jf-chip--{esc(kind)}">{esc(item)}</span>' for item in shown]
    remaining = len(values) - len(shown)
    if remaining > 0:
        chips.append(f'<span class="jf-chip jf-chip--more">+{remaining} more</span>')
    return '<div class="jf-chips">' + "".join(chips) + "</div>"


def _chip_group(label: str, items: Sequence[str], kind: str, *, limit: Optional[int] = None) -> str:
    if not items:
        return ""
    return (
        f'<div class="jf-chip-group"><span class="jf-chip-label">{esc(label)}</span>'
        f"{render_chips(items, kind, limit=limit)}</div>"
    )


# --------------------------------------------------------------------------------------
# Job cards
# --------------------------------------------------------------------------------------


def _why_block(match: MatchResult) -> str:
    rows: List[str] = []
    rows.append(
        f'<div class="jf-why-row"><dt>Fit score</dt><dd><strong>{match.fit_score} / 100 — '
        f"{esc(match.fit_label)}</strong>. 65% skill evidence + 35% wording similarity, rounded.</dd></div>"
    )
    job_skill_count = len(match.job_skills)
    matched_count = len(match.matched_skills)
    if job_skill_count and match.skill_score is not None:
        adjusted = match.adjusted_skill_score if match.adjusted_skill_score is not None else match.skill_score
        evidence = (
            f"{matched_count} of {job_skill_count} recognized skills on this posting are on your resume. "
            f"Raw coverage {format_pct(match.skill_score)}; adjusted to {format_pct(adjusted)} to damp thin "
            "skill lists, so one or two shared keywords cannot score high on their own."
        )
    else:
        evidence = (
            "No recognized technical skills were found on this posting, so the score comes from "
            "wording similarity alone."
        )
    rows.append(f'<div class="jf-why-row"><dt>Skill evidence</dt><dd>{esc(evidence)}</dd></div>')
    wording = (
        f"{similarity_phrase(match.text_similarity)} Wording similarity is "
        f"{format_pct(match.text_similarity)} (TF-IDF cosine), scaled ×{TEXT_SIMILARITY_SCALE:g} and "
        f"capped at 100% → {format_pct(match.text_score)}."
    )
    rows.append(f'<div class="jf-why-row"><dt>Wording</dt><dd>{esc(wording)}</dd></div>')
    return '<dl class="jf-why">' + "".join(rows) + "</dl>"


def render_job_card(ranked: RankedJob, *, has_resume: bool) -> str:
    """Render one ranked job as an article with an apply link and expandable details."""
    job: Job = ranked.job
    match: MatchResult = ranked.match
    url = clean_url(job.url)
    title_id = f"jf-job-{esc(job.id)}"

    if url:
        title_html = (
            f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(job.title)}</a>'
        )
    else:
        title_html = esc(job.title)

    meta_parts: List[str] = [
        f'<span class="jf-company">{esc(job.company)}</span>',
        f'<span class="jf-sep" aria-hidden="true">·</span>',
        f'<span class="jf-location">{esc(job.display_location)}</span>',
    ]
    if job.remote:
        meta_parts.append('<span class="jf-badge jf-badge--remote">Remote</span>')
    if job.worldwide:
        meta_parts.append('<span class="jf-badge jf-badge--worldwide">Worldwide</span>')
    meta_html = '<p class="jf-meta">' + "".join(meta_parts) + "</p>"

    score_html = score_ring(match.fit_score if has_resume else None, size=64)

    body_parts: List[str] = []
    if has_resume and match.matched_skills:
        body_parts.append(
            '<div class="jf-chip-group"><span class="jf-chip-label">On your resume</span>'
            + render_chips(match.matched_skills, "matched", limit=5)
            + "</div>"
        )

    summary = "Why this score &amp; full description" if has_resume else "Full description"
    detail_parts: List[str] = []
    if has_resume:
        detail_parts.append(_why_block(match))
        if match.missing_skills:
            detail_parts.append(
                _chip_group("Not found on your resume", match.missing_skills, "missing", limit=8)
            )
    else:
        detail_parts.append(
            '<p class="jf-why-note">Add your resume in the sidebar to see the skill overlap and the '
            "reasons behind this role's score.</p>"
        )
    if job.tags:
        detail_parts.append(_chip_group("Posting tags", job.tags, "neutral", limit=6))
    description = job.description.strip() or "No description was provided by the source."
    detail_parts.append(f'<p class="jf-desc">{esc(description)}</p>')
    details_html = (
        f'<details class="jf-details"><summary>{summary}</summary>'
        + "".join(detail_parts)
        + "</details>"
    )

    posted = format_date(job.published_at)
    posted_html = f'<span class="jf-posted">Posted {esc(posted)}</span>' if posted else ""
    if url:
        apply_html = (
            f'<a class="jf-apply" href="{esc(url)}" target="_blank" rel="noopener noreferrer" '
            f'aria-label="View and apply: {esc(job.title)} at {esc(job.company)} (opens the original posting in a new tab)">'
            f'View &amp; apply <span aria-hidden="true">↗</span></a>'
        )
    else:
        apply_html = '<span class="jf-apply jf-apply--disabled">Application link unavailable</span>'
    attr_url = clean_url(job.attribution_url)
    attr_label = _one_line(job.attribution_label)
    attribution_html = ""
    if attr_url and attr_label:
        # Source-mandated label (for example Adzuna's linked "Adzuna" label).
        attribution_html = (
            f'<a class="jf-attribution" href="{esc(attr_url)}" target="_blank" '
            f'rel="noopener noreferrer" aria-label="{esc(attr_label)} (opens in a new tab)">'
            f"{esc(attr_label)}</a>"
        )
    footer_html = (
        '<div class="jf-foot">'
        f'<div class="jf-foot-meta"><span class="jf-source">Source: {esc(job.source)}</span>'
        f"{attribution_html}{posted_html}</div>"
        f"{apply_html}</div>"
    )

    return (
        f'<article class="jf-card" aria-labelledby="{title_id}">'
        f"{score_html}"
        f'<div class="jf-body">'
        f'<p class="jf-title" role="heading" aria-level="3" id="{title_id}">{title_html}</p>'
        f"{meta_html}{''.join(body_parts)}{details_html}</div>"
        f"{footer_html}"
        f"</article>"
    )


def render_job_list(ranked: Sequence[RankedJob], *, has_resume: bool) -> str:
    """Render the visible job cards as one HTML block."""
    if not ranked:
        return ""
    cards = "".join(render_job_card(item, has_resume=has_resume) for item in ranked)
    return f'<div class="jf-list">{cards}</div>'


# --------------------------------------------------------------------------------------
# Results header, source status, notes, empty states
# --------------------------------------------------------------------------------------


def _pill(kind: str, text: str) -> str:
    return f'<span class="jf-pill jf-pill--{esc(kind)}">{esc(text)}</span>'


def render_result_bar(
    *,
    matched_count: int,
    outcome: SearchOutcome,
    has_resume: bool,
) -> str:
    """Summary strip above the job list: counts, source pills, fetch time."""
    pool = len(outcome.jobs)
    noun = "role" if matched_count == 1 else "roles"
    if pool == 0:
        left = '<p class="jf-result-count">No jobs in the pool yet</p>'
    else:
        sub = f"from {pool:,} jobs in the pool"
        if not has_resume:
            sub += " · newest first — add a resume to rank by fit"
        left = (
            f'<p class="jf-result-count"><strong>{matched_count:,}</strong> matching {noun} '
            f'<span>· {esc(sub)}</span></p>'
        )

    pills: List[str] = []
    if outcome.live_sources:
        pills.append(_pill("live", f"{outcome.live_sources} live"))
    if outcome.cached_sources:
        pills.append(_pill("cached", f"{outcome.cached_sources} cached"))
    if outcome.failed_sources:
        pills.append(_pill("failed", f"{outcome.failed_sources} failed"))
    if outcome.not_configured_sources:
        pills.append(_pill("muted", f"{outcome.not_configured_sources} not configured"))
    if outcome.skipped_sources:
        pills.append(_pill("muted", f"{outcome.skipped_sources} skipped"))
    if outcome.live_only_sources:
        pills.append(_pill("keyed", f"{outcome.live_only_sources} live only"))
    if outcome.live:
        when = f"Refreshed {format_timestamp(outcome.fetched_at)}"
    elif outcome.fetched_at:
        when = f"Cached snapshot from {format_timestamp(outcome.fetched_at)}"
    else:
        when = "No snapshot loaded yet"
    right = (
        f'<div class="jf-result-meta"><div class="jf-pills">{"".join(pills)}</div>'
        f'<span class="jf-result-time">{esc(when)}</span></div>'
    )
    return f'<div class="jf-resultbar"><div class="jf-result-left">{left}</div>{right}</div>'


def render_board_links(searches: Sequence["BoardSearch"]) -> str:
    """Outbound pre-filled search links for boards JobFit never fetches."""
    if not searches:
        return ""
    groups: List[str] = []
    for search in searches:
        links = "".join(
            f'<li><a class="jf-board-link" href="{esc(clean_url(link.url) or "#")}" '
            f'target="_blank" rel="noopener noreferrer">{esc(link.label)}'
            f'<span class="jf-board-ext" aria-hidden="true">↗</span>'
            f'<span class="jf-sr-only"> (opens in a new tab)</span></a></li>'
            for link in search.links
            if clean_url(link.url)
        )
        if not links:
            continue
        groups.append(
            '<div class="jf-boards-group">'
            f'<p class="jf-boards-query"><strong>{esc(search.query)}</strong>'
            f'<span> · {esc(search.scope)}</span></p>'
            f'<ul class="jf-boards-list">{links}</ul></div>'
        )
    if not groups:
        return ""
    return (
        '<section class="jf-boards" aria-labelledby="jf-boards-title">'
        '<p class="jf-boards-title" id="jf-boards-title" role="heading" aria-level="3">'
        "Search this role on other boards</p>"
        '<p class="jf-boards-note">JobFit does not fetch these sites. Each link opens a '
        "pre-filled search in a new tab so you can check roles the public ATS feeds miss.</p>"
        f'{"".join(groups)}</section>'
    )


def render_notes(outcome: SearchOutcome) -> str:
    """Render refresh notes (fallbacks, rate limits) as an info callout."""
    if not outcome.notes:
        return ""
    items = "".join(f"<li>{esc(_one_line(note))}</li>" for note in outcome.notes)
    return (
        '<div class="jf-callout jf-callout--info jf-notes">'
        '<p class="jf-callout-title">How this job pool was built</p>'
        f"<ul>{items}</ul></div>"
    )


def _status_row(status: SourceStatus) -> str:
    tone = STATUS_TONE.get(status.status, "snapshot")
    short = STATUS_SHORT.get(status.status, status.label)
    jobs_label = f"{status.count} {'job' if status.count == 1 else 'jobs'}"
    time_html = (
        f'<span class="jf-source-time">{status.elapsed:.1f}s</span>' if status.elapsed else ""
    )
    note_html = f'<p class="jf-source-note">{esc(_one_line(status.note))}</p>' if status.note else ""
    return (
        '<li class="jf-source-row"><div class="jf-source-top">'
        f'<span class="jf-status jf-status--{tone}">{esc(short)}</span>'
        f'<span class="jf-source-name">{esc(status.source)}</span>'
        f'<span class="jf-source-jobs">{esc(jobs_label)}</span>{time_html}'
        f"</div>{note_html}</li>"
    )


def source_summary(outcome: SearchOutcome, *, include_total: bool = True) -> str:
    """One-line source status counts shared by the source panel and the expander label."""
    parts: List[str] = []
    if include_total:
        parts.append(f"{outcome.total_sources} sources")
    parts.extend(
        [
            f"{outcome.live_sources} live",
            f"{outcome.cached_sources} cached",
            f"{outcome.failed_sources} failed",
        ]
    )
    if outcome.not_configured_sources:
        parts.append(f"{outcome.not_configured_sources} not configured")
    if outcome.skipped_sources:
        parts.append(f"{outcome.skipped_sources} skipped")
    if outcome.live_only_sources:
        parts.append(f"{outcome.live_only_sources} live only")
    return " · ".join(parts)


def render_source_panel(outcome: SearchOutcome) -> str:
    """Per-source status grouped by source group, for the transparency panel."""
    if not outcome.statuses:
        return '<p class="jf-muted">No source information available.</p>'
    sections: List[str] = []
    for group in GROUP_ORDER:
        items = [status for status in outcome.statuses if status.group == group]
        if not items:
            continue
        live = sum(1 for status in items if status.status == STATUS_LIVE)
        jobs = sum(status.count for status in items)
        rows = "".join(_status_row(status) for status in items)
        sections.append(
            '<section class="jf-source-group">'
            f'<p class="jf-source-title" role="heading" aria-level="4">{esc(group)} '
            f'<span class="jf-source-group-meta">{live}/{len(items)} live · '
            f'{jobs:,} {"job" if jobs == 1 else "jobs"}</span></p>'
            f'<ul class="jf-source-rows">{rows}</ul></section>'
        )
    summary = f'<p class="jf-sources-summary">{esc(source_summary(outcome))}</p>'
    return f'<div class="jf-sources">{summary}{"".join(sections)}</div>'


def render_callout(message: str, tone: str = "info", *, title: str = "", role: str = "") -> str:
    """Generic callout box with escaped message text."""
    title_html = f'<p class="jf-callout-title">{esc(title)}</p>' if title else ""
    role_attr = f' role="{esc(role)}"' if role else ""
    return (
        f'<div class="jf-callout jf-callout--{esc(tone)}"{role_attr}>'
        f"{title_html}<p>{esc(message)}</p></div>"
    )


def describe_filters(filters: SearchFilters) -> str:
    """One-line human summary of the active filters."""
    parts: List[str] = []
    parts.append("Roles: " + (", ".join(filters.role_queries) if filters.role_queries else "any"))
    parts.append("Location: " + (filters.location or "anywhere"))
    parts.append("Experience: " + EXPERIENCE_LABELS.get(filters.experience_level, filters.experience_level))
    if filters.remote_only:
        parts.append("Remote only")
    if filters.location and filters.include_worldwide_remote and filters.location.lower() not in {"remote", "worldwide", "anywhere", "global"}:
        parts.append("Worldwide remote included")
    return " · ".join(parts)


def empty_suggestions(jobs: Sequence[Job], filters: SearchFilters) -> List[str]:
    """Concrete, counted suggestions for relaxing filters when nothing matches."""
    suggestions: List[str] = []
    if filters.role_queries:
        count = len(filter_jobs(jobs, replace(filters, role_queries=[])))
        if count:
            suggestions.append(
                f"Removing the role keywords would show {count} {'role' if count == 1 else 'roles'} with your other filters."
            )
    if filters.experience_level != "any":
        if filters.experience_level == "entry":
            relaxed_level = "entry_or_mid"
        else:
            relaxed_level = "any"
        count = len(filter_jobs(jobs, replace(filters, experience_level=relaxed_level)))
        if count:
            suggestions.append(
                f"Changing experience level to “{EXPERIENCE_LABELS[relaxed_level]}” would show "
                f"{count} {'role' if count == 1 else 'roles'}."
            )
    if filters.remote_only:
        count = len(filter_jobs(jobs, replace(filters, remote_only=False)))
        if count:
            suggestions.append(
                f"Turning off “Remote only” would show {count} {'role' if count == 1 else 'roles'}."
            )
    if filters.location:
        count = len(filter_jobs(jobs, replace(filters, location="")))
        if count:
            suggestions.append(
                f"Clearing the location filter (“{filters.location}”) would show {count} "
                f"{'role' if count == 1 else 'roles'}."
            )
    return suggestions[:3]


def render_empty_results(filters: SearchFilters, suggestions: Sequence[str]) -> str:
    """Friendly empty state explaining the active filters and how to widen them."""
    summary = esc(describe_filters(filters))
    if suggestions:
        items = "".join(f"<li>{esc(item)}</li>" for item in suggestions)
        hint = f'<ul class="jf-suggestions">{items}</ul>'
    else:
        hint = (
            '<p class="jf-muted">No combination of the current filters matches anything in this pool. '
            "Press “Find live jobs now” to refresh the sources, or reset the filters in the sidebar.</p>"
        )
    return (
        '<div class="jf-empty"><p class="jf-empty-title" role="heading" aria-level="3">'
        "No roles match these filters right now.</p>"
        f'<p class="jf-empty-filters">{summary}</p>{hint}</div>'
    )


def result_signature(resume_text: str, filters: SearchFilters, outcome: SearchOutcome) -> str:
    """Fingerprint of inputs that should reset pagination when they change."""
    digest = hashlib.sha1((resume_text or "").encode("utf-8")).hexdigest()[:12]
    parts = (
        digest,
        "|".join(filters.role_queries),
        filters.location,
        filters.experience_level,
        str(bool(filters.remote_only)),
        str(bool(filters.include_worldwide_remote)),
        outcome.fetched_at,
        str(len(outcome.jobs)),
        str(bool(outcome.live)),
    )
    return "::".join(parts)


# --------------------------------------------------------------------------------------
# Hero, sidebar resume card, footer
# --------------------------------------------------------------------------------------


def render_hero(outcome: SearchOutcome) -> str:
    """Editorial page header with live pool stats."""
    total_sources = len(SOURCE_SPECS)
    keyless_live = sum(
        1 for spec in SOURCE_SPECS if not spec.rate_limited and not spec.requires_key
    )
    keyed = sum(1 for spec in SOURCE_SPECS if spec.requires_key)
    cached = total_sources - keyless_live - keyed
    snapshot_date = format_date(outcome.fetched_at) if outcome.fetched_at else "—"
    stats = [
        (f"{len(outcome.jobs):,}", "open roles in the pool"),
        (
            f"{total_sources}",
            f"public sources ({keyless_live} fetchable live + {keyed} keyed + {cached} cached)",
        ),
        (snapshot_date, "snapshot built (UTC)"),
    ]
    stats_html = "".join(
        f'<div class="jf-stat"><dt class="jf-stat-label">{esc(label)}</dt>'
        f'<dd class="jf-stat-value">{esc(value)}</dd></div>'
        for value, label in stats
    )
    return (
        '<header class="jf-hero">'
        '<div class="jf-hero-copy">'
        '<p class="jf-eyebrow"><span class="jf-eyebrow-mark" aria-hidden="true"></span>Resume → open roles</p>'
        "<h1>See which open roles <em>actually</em> fit your resume.</h1>"
        '<p class="jf-lede">Upload a resume, filter for India or remote, and get open jobs ranked by the '
        "skills you can prove — with a plain-English reason behind every score. No sign-up, no auto-apply.</p>"
        "</div>"
        f'<dl class="jf-hero-stats">{stats_html}</dl>'
        "</header>"
    )


def render_sidebar_resume(label: str, text: str, skills: Sequence[str]) -> str:
    """Active-resume summary card shown in the sidebar."""
    name = esc(label or "Resume")
    meta = f"{len(text):,} characters"
    if skills:
        meta += f" · {len(skills)} {'skill' if len(skills) == 1 else 'skills'} detected"
    chips = render_chips(skills, "matched", limit=8) if skills else ""
    note = (
        ""
        if skills
        else (
            '<p class="jf-resume-note">No recognized technical skills found yet. Add a Skills section '
            "listing languages, libraries, and tools you actually use.</p>"
        )
    )
    return (
        '<div class="jf-resume-card">'
        f'<p class="jf-resume-name"><span class="jf-resume-dot" aria-hidden="true"></span>{name}</p>'
        f'<p class="jf-resume-meta">{esc(meta)}</p>{chips}{note}</div>'
    )


def render_footer() -> str:
    """Small footer with attribution and privacy note."""
    return (
        '<footer class="jf-footer">'
        '<p>JobFit · local resume-to-job matcher. Listings belong to their original sources; '
        "every apply link opens the original posting.</p>"
        '<p class="jf-footer-meta">Your resume is processed in this app only and is never sent to job boards.</p>'
        "</footer>"
    )


# --------------------------------------------------------------------------------------
# Match-a-JD tab
# --------------------------------------------------------------------------------------


def render_jd_header() -> str:
    return (
        '<div class="jf-tab-head">'
        '<p class="jf-eyebrow"><span class="jf-eyebrow-mark" aria-hidden="true"></span>One posting, checked closely</p>'
        '<p class="jf-tab-title" role="heading" aria-level="2">Match your resume to a specific job '
        "description.</p>"
        '<p class="jf-lede">Paste the posting you are about to apply to. You will see the skills it emphasizes '
        "that are already on your resume, the ones that are missing, and how the score is built.</p>"
        "</div>"
    )


def render_jd_placeholder() -> str:
    return (
        '<div class="jf-jd-placeholder">'
        '<p class="jf-jd-kicker">Your result appears here</p>'
        '<p class="jf-jd-placeholder-title" role="heading" aria-level="3">What you will get</p>'
        '<ul class="jf-plain-list">'
        "<li>A 0–100 fit score with a plain-English band: Strong, Good, Partial, or Low.</li>"
        "<li>The skills this description emphasizes that are already on your resume.</li>"
        "<li>The skills it asks for that your resume does not mention — the gaps worth addressing before you apply.</li>"
        "<li>The exact skill-evidence and wording numbers behind the score, so nothing is a black box.</li>"
        "</ul>"
        '<p class="jf-jd-hint">Nothing is sent anywhere. Both texts stay in this app session.</p>'
        "</div>"
    )


def _bar_html(label: str, width_pct: int, note: str) -> str:
    width = max(0, min(100, int(width_pct)))
    return (
        '<div class="jf-bar">'
        f'<div class="jf-bar-head"><span>{esc(label)}</span><span class="jf-bar-value">{width}%</span></div>'
        f'<div class="jf-bar-track" role="img" aria-label="{esc(label)}: {width} percent">'
        f'<span class="jf-bar-fill" style="width:{width}%"></span></div>'
        f'<p class="jf-bar-note">{esc(note)}</p>'
        "</div>"
    )


def render_jd_panel(match: MatchResult, *, stale: bool = False) -> str:
    """Result panel for a pasted job description analysis."""
    tone = score_tone(match.fit_score)
    interpretation = JD_INTERPRETATIONS.get(tone, "")
    parts: List[str] = ['<div class="jf-jd-panel">']
    if stale:
        parts.append(
            '<p class="jf-stale-note" role="status">The description or your resume changed since this '
            "analysis. Press “Analyze this job description” to refresh it.</p>"
        )
    parts.append(
        '<div class="jf-jd-top">'
        + score_ring(match.fit_score, size=88, show_label=False)
        + '<div class="jf-jd-topcopy"><p class="jf-jd-kicker">Fit score</p>'
        + f'<p class="jf-jd-title" role="heading" aria-level="3">{esc(match.fit_label)}</p>'
        + f'<p class="jf-jd-lede">{esc(interpretation)}</p></div></div>'
    )

    bars: List[str] = []
    if match.skill_score is not None and match.job_skills:
        adjusted = match.adjusted_skill_score if match.adjusted_skill_score is not None else match.skill_score
        raw_pct = int(round(match.skill_score * 100))
        adj_pct = int(round(adjusted * 100))
        bars.append(
            _bar_html(
                "Skill evidence",
                adj_pct,
                f"{len(match.matched_skills)} of {len(match.job_skills)} recognized skills in this description "
                f"are on your resume (raw coverage {raw_pct}%). Shown as {adj_pct}% after damping thin "
                "skill lists toward the wording score.",
            )
        )
        bars.append(
            _bar_html(
                "Wording similarity",
                int(round(match.text_score * 100)),
                f"TF-IDF cosine between your resume and this description is {format_pct(match.text_similarity)}; "
                f"scaled ×{TEXT_SIMILARITY_SCALE:g} and capped at 100% → {format_pct(match.text_score)}. "
                "The score weights skill evidence 65% and wording 35%.",
            )
        )
    else:
        bars.append(
            _bar_html(
                "Wording similarity",
                int(round(match.text_similarity * 100)),
                "No recognized technical skills were found in this description, so the score reflects raw "
                "wording similarity alone rather than the 65/35 blend.",
            )
        )
    parts.append('<div class="jf-bars">' + "".join(bars) + "</div>")

    chip_parts: List[str] = []
    if match.matched_skills:
        chip_parts.append(_chip_group("On your resume", match.matched_skills, "matched", limit=16))
    elif match.job_skills:
        chip_parts.append(
            '<p class="jf-jd-none">None of the recognized skills in this description appear on your resume yet.</p>'
        )
    if match.missing_skills:
        chip_parts.append(
            _chip_group("In the description, not on your resume", match.missing_skills, "missing", limit=14)
        )
    if not match.resume_skills:
        chip_parts.append(
            '<p class="jf-jd-none">No recognized technical skills were found on your resume. Add a Skills '
            "section listing languages, libraries, and tools you actually use, then analyze again.</p>"
        )
    if chip_parts:
        parts.append('<div class="jf-jd-chips">' + "".join(chip_parts) + "</div>")
    parts.append(
        '<p class="jf-jd-hint">Only add a missing skill to your resume if you can back it up with real '
        "coursework, projects, or experience.</p>"
    )
    parts.append("</div>")
    return "".join(parts)


# --------------------------------------------------------------------------------------
# How it works tab
# --------------------------------------------------------------------------------------


def render_how_it_works(outcome: SearchOutcome) -> str:
    """Static explanation of the pipeline, sources, scoring, and honest limits."""
    total_sources = len(SOURCE_SPECS)
    keyed_specs = [spec for spec in SOURCE_SPECS if spec.requires_key]
    keyless_live = sum(
        1 for spec in SOURCE_SPECS if not spec.rate_limited and not spec.requires_key
    )
    keyed_count = len(keyed_specs)
    snapshot_when = format_timestamp(outcome.fetched_at) or "not built yet"
    snapshot_jobs = f"{len(outcome.jobs):,}"

    steps = [
        (
            "01",
            "Collect",
            f"{total_sources} public sources: career-board APIs and official feeds (Greenhouse, Lever, Ashby, "
            "SmartRecruiters, Workable) for India-focused companies and global companies hiring in India, plus "
            "remote-first boards and two optional keyed India aggregators (Adzuna India and Jooble India) that "
            "run only when their API keys are configured. Company boards are reduced to roles located in India "
            "or open worldwide. No LinkedIn, Naukri, Indeed, Internshala, Unstop, or login-walled scraping — "
            "those boards are offered as manual search links on the Find jobs tab instead.",
        ),
        (
            "02",
            "Filter",
            "A job must match at least one role keyword, your location (Indian cities and states are recognised), "
            "the experience band, and your remote choice. Experience is inferred from the job title only — "
            "senior/lead/manager/architect count as senior, intern/junior/graduate/trainee as entry, the rest mid.",
        ),
        (
            "03",
            "Score",
            "Fit score = 65% skill evidence + 35% wording similarity. Skill evidence is the weighted share of a "
            "posting's recognised skills that appear on your resume, damped toward zero by a "
            f"{SKILL_EVIDENCE_PRIOR_WEIGHT:g}-unit prior when a posting lists very few skills, so one or two "
            "shared keywords cannot score high on their own. Wording similarity is TF-IDF cosine scaled "
            f"×{TEXT_SIMILARITY_SCALE:g} and capped at 100%.",
        ),
    ]
    step_html = "".join(
        f'<div class="jf-step"><span class="jf-step-num" aria-hidden="true">{num}</span>'
        f'<p class="jf-step-title" role="heading" aria-level="3">{esc(title)}</p>'
        f"<p>{esc(body)}</p></div>"
        for num, title, body in steps
    )

    source_groups: List[str] = []
    for group in GROUP_ORDER:
        specs = [spec for spec in SOURCE_SPECS if spec.group == group]
        if not specs:
            continue
        links = " · ".join(
            f'<a href="{esc(clean_url(spec.homepage) or "#")}" target="_blank" rel="noopener noreferrer">{esc(spec.key)}</a>'
            for spec in specs
        )
        source_groups.append(
            f'<p class="jf-source-list"><strong>{esc(group)} ({len(specs)})</strong><br>{links}</p>'
        )

    bands = "".join(
        f'<span class="jf-band jf-band--{tone}">{esc(label)} {esc(range_text)}</span>'
        for tone, label, range_text in (
            ("strong", "Strong", f"{STRONG_MATCH_THRESHOLD}–100"),
            ("good", "Good", f"{GOOD_MATCH_THRESHOLD}–{STRONG_MATCH_THRESHOLD - 1}"),
            ("partial", "Partial", f"{PARTIAL_MATCH_THRESHOLD}–{GOOD_MATCH_THRESHOLD - 1}"),
            ("low", "Low", f"0–{PARTIAL_MATCH_THRESHOLD - 1}"),
        )
    )

    code = (
        ".venv/bin/python scripts/refresh_snapshot.py\n"
        "# leave Remotive's cache untouched (it allows ~4 requests/day):\n"
        ".venv/bin/python scripts/refresh_snapshot.py --skip-rate-limited"
    )

    return (
        '<section class="jf-how">'
        '<div class="jf-tab-head">'
        '<p class="jf-eyebrow"><span class="jf-eyebrow-mark" aria-hidden="true"></span>No black boxes</p>'
        '<p class="jf-tab-title" role="heading" aria-level="2">How JobFit works — and the limits you '
        "should know.</p>"
        '<p class="jf-lede">JobFit is a local Streamlit app that turns a resume and a set of filters into a '
        "ranked, explainable shortlist. Here is exactly what happens under the hood.</p>"
        "</div>"
        f'<div class="jf-steps">{step_html}</div>'
        '<div class="jf-how-grid">'
        '<div class="jf-panel"><p class="jf-panel-title" role="heading" aria-level="3">Where the jobs come from</p>'
        f'<p class="jf-muted">Snapshot built {esc(snapshot_when)} with {esc(snapshot_jobs)} unique jobs. '
        "Duplicate roles are merged, preferring India company boards over global boards and aggregators.</p>"
        + "".join(source_groups)
        + "</div>"
        '<div class="jf-panel"><p class="jf-panel-title" role="heading" aria-level="3">Live refresh and the snapshot</p>'
        "<p>The page opens instantly from <code>data/jobs_snapshot.json</code>. <strong>Find live jobs now</strong> "
        f"re-fetches the {keyless_live} keyless live sources in about 10 seconds, plus Adzuna India and Jooble India "
        "when their API keys are configured, and keeps cached jobs for any source that fails. Optional keyed "
        "sources are never stored in the snapshot. Remotive asks for at most ~4 API requests per day, so the app "
        "always serves Remotive from the snapshot instead of calling it on every click.</p>"
        '<p class="jf-muted">To enable the keyed sources, copy <code>.env.example</code> to <code>.env</code> and '
        "fill in <code>ADZUNA_APP_ID</code>, <code>ADZUNA_APP_KEY</code>, and "
        "<code>JOOBLE_API_KEY</code> (an India key from in.jooble.org), then press Find live jobs now. Keys stay "
        "on this machine and are never rendered or logged. A local quota guard keeps request counts in "
        "<code>.jobfit_usage.json</code> and blocks keyed calls before the free limits: Jooble 100/day; Adzuna "
        "20/minute, 200/day, 900/week and 2,400/month by default, adjustable in <code>.env</code>.</p>"
        '<p class="jf-muted">Rebuild the snapshot any time (this is the only code that calls Remotive):</p>'
        f'<pre class="jf-code"><code>{esc(code)}</code></pre></div>'
        '<div class="jf-panel"><p class="jf-panel-title" role="heading" aria-level="3">What the score is — and isn’t</p>'
        f'<p class="jf-bands">{bands}</p>'
        "<p>The score is a prioritisation heuristic: 65% evidence-adjusted skill coverage, 35% TF-IDF "
        f"wording similarity (cosine ×{TEXT_SIMILARITY_SCALE:g}, capped at 100%). It is <strong>not an ATS "
        "score</strong>, it does not know your projects or interviews, and it never invents experience for "
        "you. When a job is missing a skill your resume does not mention, JobFit lists it as a gap rather "
        "than pretending you have it.</p>"
        '<p class="jf-muted">Every card’s “Why this score” section shows the underlying numbers and wording.</p></div>'
        '<div class="jf-panel"><p class="jf-panel-title" role="heading" aria-level="3">Limits worth knowing</p>'
        '<ul class="jf-plain-list">'
        "<li><strong>India internships are under-represented.</strong> Public ATS boards skew mid-level and "
        "senior, and many India company-board roles are non-technical (sales, operations, support). JobFit "
        "shows what these sources carry and does not pad the list with invented postings. For internships, "
        "use the “Search this role on other boards” links on the Find jobs tab (LinkedIn, Naukri, Indeed, "
        "Internshala, Unstop, foundit, Google Jobs) and check company career pages directly.</li>"
        "<li><strong>Coverage is a curated list, not the whole market.</strong> New companies are added by "
        "editing <code>SOURCE_SPECS</code> in <code>jobfit/sources.py</code>. Adzuna India and Jooble India are "
        "optional and quota-limited: Jooble's free plan allows 100 requests/day for an India key (at most 4 are "
        "spent per refresh, one per role keyword), and Adzuna's free tier is for personal job search and "
        "evaluation. JobFit counts every keyed request locally and refuses calls that would exceed conservative "
        "budgets (Jooble 100/day; Adzuna 20/minute, 200/day, 900/week, 2,400/month by default; override with "
        "<code>JOOBLE_DAILY_LIMIT</code> / <code>ADZUNA_*_LIMIT</code> in <code>.env</code>).</li>"
        "<li><strong>Listings change hourly.</strong> A role can close or age out after a refresh; always "
        "confirm details on the original posting.</li>"
        "<li><strong>No auto-apply, no account, no database.</strong> Apply buttons open the original posting "
        "in a new tab so you can review it before sending anything.</li>"
        "</ul></div>"
        "</div>"
        '<div class="jf-panel jf-privacy"><p class="jf-panel-title" role="heading" aria-level="3">Your data &amp; attribution</p>'
        "<p>Your resume is read in memory by this local app, used only to compute skill and text similarity, "
        "and is never sent to job boards or saved to disk. Removing it in the sidebar clears it from the "
        "session. Every card names its original source (company career boards, SmartRecruiters, Workable, "
        "Jobicy, Himalayas, RemoteOK, We Work Remotely, Arbeitnow, Remotive, and — when enabled — Adzuna India "
        "and Jooble India), and each apply link points to the original posting. Adzuna cards carry the linked "
        "“Adzuna” label its terms require. Links under “Search this role on other boards” only open a search "
        "you run yourself in your own browser; JobFit never requests those sites.</p></div>"
        "</section>"
    )
