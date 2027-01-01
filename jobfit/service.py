"""Search orchestration: snapshot loading, live refresh with fallback, ranking."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .config import redact_secrets
from .filters import SearchFilters, filter_jobs
from .matcher import build_profile, rank_jobs
from .models import Job, RankedJob, Snapshot, SourceResult
from .sources import (
    GROUP_ORDER,
    SOURCE_SPECS,
    FetchContext,
    SourceSpec,
    dedupe_jobs,
    fetch_sources,
    missing_key_message,
    source_configured,
    utc_now_iso,
)

# Status values used by SourceStatus.status
STATUS_LIVE = "live"
STATUS_FALLBACK = "fallback"
STATUS_CACHED = "cached"
STATUS_SNAPSHOT = "snapshot"
STATUS_FAILED = "failed"
STATUS_UNAVAILABLE = "unavailable"
STATUS_LIVE_ONLY = "live_only"
STATUS_NOT_CONFIGURED = "not_configured"
STATUS_SKIPPED = "skipped"

STATUS_LABELS: Dict[str, str] = {
    STATUS_LIVE: "Live",
    STATUS_FALLBACK: "Fallback",
    STATUS_CACHED: "Cached (rate limit)",
    STATUS_SNAPSHOT: "Cached snapshot",
    STATUS_FAILED: "Failed",
    STATUS_UNAVAILABLE: "Not in snapshot",
    STATUS_LIVE_ONLY: "Live only",
    STATUS_NOT_CONFIGURED: "Not configured",
    STATUS_SKIPPED: "Skipped",
}

FetchAll = Callable[[Sequence[SourceSpec]], List[SourceResult]]


@dataclass
class SourceStatus:
    """Outcome for one source during the current search."""

    source: str
    group: str
    status: str
    count: int
    note: str = ""
    elapsed: float = 0.0

    @property
    def label(self) -> str:
        fallback = self.status.replace("_", " ").replace("-", " ").title()
        return STATUS_LABELS.get(self.status, fallback)


@dataclass
class SearchOutcome:
    """The job pool plus transparency info for how it was obtained."""

    jobs: List[Job] = field(default_factory=list)
    statuses: List[SourceStatus] = field(default_factory=list)
    fetched_at: str = ""
    live: bool = False
    notes: List[str] = field(default_factory=list)

    @property
    def total_sources(self) -> int:
        return len(self.statuses)

    @property
    def live_sources(self) -> int:
        return sum(1 for item in self.statuses if item.status == STATUS_LIVE)

    @property
    def cached_sources(self) -> int:
        return sum(
            1
            for item in self.statuses
            if item.status in {STATUS_FALLBACK, STATUS_CACHED, STATUS_SNAPSHOT}
        )

    @property
    def failed_sources(self) -> int:
        return sum(1 for item in self.statuses if item.status == STATUS_FAILED)

    @property
    def not_configured_sources(self) -> int:
        return sum(1 for item in self.statuses if item.status == STATUS_NOT_CONFIGURED)

    @property
    def skipped_sources(self) -> int:
        return sum(1 for item in self.statuses if item.status == STATUS_SKIPPED)

    @property
    def live_only_sources(self) -> int:
        return sum(1 for item in self.statuses if item.status == STATUS_LIVE_ONLY)


def _jobs_by_source(jobs: Iterable[Job]) -> Dict[str, List[Job]]:
    grouped: Dict[str, List[Job]] = {}
    for job in jobs:
        grouped.setdefault(job.source, []).append(job)
    return grouped


def _priority_specs(specs: Sequence[SourceSpec]) -> List[SourceSpec]:
    """Order specs so India-specific boards win when duplicate roles are merged."""
    order = {group: idx for idx, group in enumerate(GROUP_ORDER)}
    return [
        spec
        for _, spec in sorted(
            enumerate(specs),
            key=lambda pair: (order.get(pair[1].group, len(GROUP_ORDER)), pair[0]),
        )
    ]


def _dedupe_pool(selected_specs: Sequence[SourceSpec], jobs_by_key: Dict[str, List[Job]]) -> List[Job]:
    pool: List[Job] = []
    for spec in _priority_specs(selected_specs):
        pool.extend(jobs_by_key.get(spec.key, []))
    return dedupe_jobs(pool)


def _combine_outcome(
    selected_specs: Sequence[SourceSpec],
    results: Dict[str, SourceResult],
    batch_error: str,
    snapshot: Snapshot,
    *,
    include_rate_limited: bool,
    fetched_at: str,
    context: Optional[FetchContext] = None,
) -> SearchOutcome:
    cached_by_source = _jobs_by_source(snapshot.jobs)
    statuses: List[SourceStatus] = []
    jobs_by_key: Dict[str, List[Job]] = {}
    rate_limited_sources: List[str] = []
    fallback_sources: List[str] = []
    live_specs_count = 0

    for spec in selected_specs:
        cached_jobs = list(cached_by_source.get(spec.key, []))
        if spec.rate_limited and not include_rate_limited:
            rate_limited_sources.append(spec.key)
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_CACHED,
                    count=len(cached_jobs),
                    note="Served from the cached snapshot during live refresh: Remotive asks for "
                    "max ~4 API requests/day. Run scripts/refresh_snapshot.py to update these jobs.",
                )
            )
            jobs_by_key[spec.key] = cached_jobs
            continue

        if spec.requires_key and not source_configured(spec):
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_NOT_CONFIGURED,
                    count=0,
                    note=missing_key_message(spec),
                )
            )
            jobs_by_key[spec.key] = []
            continue
        if spec.requires_key and context is not None and not context.role_queries:
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_SKIPPED,
                    count=0,
                    note="No role keywords in the current filters — add a role to search this source.",
                )
            )
            jobs_by_key[spec.key] = []
            continue

        live_specs_count += 1
        result = results.get(spec.key)
        if result is None:
            error = batch_error or "no result returned"
            if cached_jobs:
                fallback_sources.append(spec.key)
                statuses.append(
                    SourceStatus(
                        source=spec.key,
                        group=spec.group,
                        status=STATUS_FALLBACK,
                        count=len(cached_jobs),
                        note=f"{error}; cached snapshot jobs kept",
                    )
                )
                jobs_by_key[spec.key] = cached_jobs
            else:
                statuses.append(
                    SourceStatus(
                        source=spec.key,
                        group=spec.group,
                        status=STATUS_FAILED,
                        count=0,
                        note=error,
                    )
                )
                jobs_by_key[spec.key] = []
            continue

        if result.ok:
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_LIVE,
                    count=len(result.jobs),
                    note="",
                    elapsed=result.elapsed,
                )
            )
            jobs_by_key[spec.key] = list(result.jobs)
        elif cached_jobs:
            fallback_sources.append(spec.key)
            error = result.error or "fetch failed"
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_FALLBACK,
                    count=len(cached_jobs),
                    note=f"{error}; cached snapshot jobs kept",
                    elapsed=result.elapsed,
                )
            )
            jobs_by_key[spec.key] = cached_jobs
        else:
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_FAILED,
                    count=0,
                    note=result.error or "fetch failed",
                    elapsed=result.elapsed,
                )
            )
            jobs_by_key[spec.key] = []

    jobs = _dedupe_pool(selected_specs, jobs_by_key)
    notes: List[str] = []
    if rate_limited_sources:
        notes.append(
            "Remotive is served from the cached snapshot during live refresh because its API "
            "asks for at most ~4 requests/day."
        )
    if fallback_sources:
        notes.append(
            f"{len(fallback_sources)} source(s) could not be refreshed live; cached snapshot "
            "jobs were kept for them."
        )
    if live_specs_count > 0 and not any(item.status == STATUS_LIVE for item in statuses):
        if jobs:
            notes.append("Live sources were unreachable, so this is the cached snapshot pool.")
        elif not batch_error:
            notes.append("Live sources were unreachable and no cached snapshot jobs were available.")
    if batch_error and live_specs_count > 0:
        notes.append(f"Live refresh error: {batch_error}")

    return SearchOutcome(
        jobs=jobs,
        statuses=statuses,
        fetched_at=fetched_at,
        live=any(item.status == STATUS_LIVE for item in statuses),
        notes=notes,
    )


def refresh_from_live(
    snapshot: Snapshot,
    specs: Optional[Sequence[SourceSpec]] = None,
    fetch_all: Optional[FetchAll] = None,
    *,
    include_rate_limited: bool = False,
    context: Optional[FetchContext] = None,
) -> SearchOutcome:
    """Fetch sources live, falling back to cached snapshot jobs per source.

    ``include_rate_limited=False`` (the default for the app) never calls
    Remotive's API; its cached jobs are used instead. The snapshot refresh
    script passes True because it runs manually and rarely.

    Keyed sources (Adzuna India, Jooble India) are only called when their keys
    are configured and the filter context has at least one role keyword. They
    are reported as "Not configured" or "Skipped" otherwise, never as failures.
    """
    selected = list(SOURCE_SPECS if specs is None else specs)
    fetch_context = context if context is not None else FetchContext()
    live_specs: List[SourceSpec] = []
    for spec in selected:
        if spec.rate_limited and not include_rate_limited:
            continue
        if spec.requires_key and not source_configured(spec):
            continue
        if spec.requires_key and not fetch_context.role_queries:
            continue
        live_specs.append(spec)

    results_map: Dict[str, SourceResult] = {}
    batch_error = ""
    if live_specs:
        fetcher: FetchAll = fetch_all or (
            lambda items: fetch_sources(items, context=fetch_context)
        )
        try:
            results = fetcher(live_specs) or []
        except Exception as exc:  # noqa: BLE001 - fall back to cached jobs on any failure
            results = []
            batch_error = redact_secrets(f"{exc.__class__.__name__}: {exc}".strip())
        for result in results:
            if isinstance(result, SourceResult):
                results_map[result.source] = result

    return _combine_outcome(
        selected,
        results_map,
        batch_error,
        snapshot,
        include_rate_limited=include_rate_limited,
        fetched_at=utc_now_iso(),
        context=fetch_context,
    )


def initial_outcome(
    snapshot: Snapshot,
    specs: Optional[Sequence[SourceSpec]] = None,
) -> SearchOutcome:
    """Build the outcome shown on first load from the cached snapshot."""
    selected = list(SOURCE_SPECS if specs is None else specs)
    cached_by_source = _jobs_by_source(snapshot.jobs)
    statuses: List[SourceStatus] = []
    jobs_by_key: Dict[str, List[Job]] = {}
    snapshot_sources = snapshot.sources if isinstance(snapshot.sources, dict) else {}

    for spec in selected:
        cached_jobs = list(cached_by_source.get(spec.key, []))
        jobs_by_key[spec.key] = cached_jobs
        entry = snapshot_sources.get(spec.key)
        if spec.requires_key and not cached_jobs:
            if source_configured(spec):
                statuses.append(
                    SourceStatus(
                        source=spec.key,
                        group=spec.group,
                        status=STATUS_LIVE_ONLY,
                        count=0,
                        note="Optional keyed source — fetched only when you press “Find live jobs now”.",
                    )
                )
            else:
                statuses.append(
                    SourceStatus(
                        source=spec.key,
                        group=spec.group,
                        status=STATUS_NOT_CONFIGURED,
                        count=0,
                        note=missing_key_message(spec),
                    )
                )
            continue
        if cached_jobs:
            note = ""
            if isinstance(entry, dict) and not entry.get("ok", True):
                error = str(entry.get("error") or "refresh failed")
                note = f"Last refresh issue: {error}"
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_SNAPSHOT,
                    count=len(cached_jobs),
                    note=note,
                )
            )
        elif isinstance(entry, dict) and not entry.get("ok", True):
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_FAILED,
                    count=0,
                    note=str(entry.get("error") or "last refresh failed"),
                )
            )
        elif isinstance(entry, dict):
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_SNAPSHOT,
                    count=0,
                    note="",
                )
            )
        else:
            statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=STATUS_UNAVAILABLE,
                    count=0,
                    note="Not present in the cached snapshot",
                )
            )

    return SearchOutcome(
        jobs=_dedupe_pool(selected, jobs_by_key),
        statuses=statuses,
        fetched_at=snapshot.fetched_at,
        live=False,
        notes=[],
    )


def build_snapshot_from_results(
    previous: Snapshot,
    results: Sequence[SourceResult],
    specs: Optional[Sequence[SourceSpec]] = None,
) -> Tuple[Snapshot, SearchOutcome]:
    """Merge a full refresh into a new snapshot, keeping cached jobs for failures."""
    selected = list(SOURCE_SPECS if specs is None else specs)
    results_map = {result.source: result for result in results if isinstance(result, SourceResult)}
    outcome = _combine_outcome(
        selected,
        results_map,
        "",
        previous,
        include_rate_limited=True,
        fetched_at=utc_now_iso(),
    )
    sources: Dict[str, Dict[str, object]] = {}
    for status in outcome.statuses:
        sources[status.source] = {
            "ok": status.status == STATUS_LIVE,
            "count": status.count,
            "error": "" if status.status == STATUS_LIVE else status.note,
            "status": status.status,
            "elapsed": round(status.elapsed, 2),
        }
    snapshot = Snapshot(fetched_at=outcome.fetched_at, jobs=outcome.jobs, sources=sources)
    return snapshot, outcome


def carry_over_rate_limited(
    previous: Snapshot,
    snapshot: Snapshot,
    outcome: SearchOutcome,
    specs: Optional[Sequence[SourceSpec]] = None,
) -> Tuple[Snapshot, SearchOutcome]:
    """Keep cached jobs for rate-limited sources that were not fetched.

    Used by the snapshot refresh script with ``--skip-rate-limited``: those
    sources are copied from the previous snapshot so their quota is untouched,
    and their last known jobs remain part of the new snapshot.
    """
    selected = [spec for spec in (SOURCE_SPECS if specs is None else specs) if spec.rate_limited]
    if not selected:
        return snapshot, outcome

    previous_by_source = _jobs_by_source(previous.jobs)
    previous_sources = previous.sources if isinstance(previous.sources, dict) else {}
    present = {item.source for item in outcome.statuses}
    extra_jobs: List[Job] = []

    for spec in selected:
        cached = list(previous_by_source.get(spec.key, []))
        extra_jobs.extend(cached)
        previous_entry = previous_sources.get(spec.key)
        entry: Dict[str, object] = (
            dict(previous_entry)
            if isinstance(previous_entry, dict)
            else {"ok": bool(cached), "count": 0, "error": ""}
        )
        entry["count"] = len(cached)
        if cached:
            entry["status"] = STATUS_CACHED
            if not entry.get("ok", True):
                entry["ok"] = False  # keep the previous failure note visible
            snapshot.sources[spec.key] = entry
        else:
            entry["ok"] = False
            entry["status"] = STATUS_UNAVAILABLE
            if not entry.get("error"):
                entry["error"] = "not fetched during the last refresh (rate-limited)"
            snapshot.sources[spec.key] = entry

        if spec.key not in present:
            if cached:
                note = (
                    "Not fetched during this refresh (rate-limited); jobs kept from the "
                    "previous snapshot."
                )
                status = STATUS_CACHED
            else:
                note = "Not fetched during this refresh (rate-limited); no cached jobs yet."
                status = STATUS_UNAVAILABLE
            outcome.statuses.append(
                SourceStatus(
                    source=spec.key,
                    group=spec.group,
                    status=status,
                    count=len(cached),
                    note=note,
                )
            )

    if extra_jobs:
        snapshot.jobs = dedupe_jobs(list(snapshot.jobs) + extra_jobs)

    order = {
        spec.key: index
        for index, spec in enumerate(SOURCE_SPECS if specs is None else specs)
    }
    outcome.statuses.sort(key=lambda item: order.get(item.source, len(order)))
    return snapshot, outcome


def search_jobs(
    resume_text: str,
    jobs: Iterable[Job],
    filters: SearchFilters,
) -> List[RankedJob]:
    """Filter the pool, then score and rank matches against the resume."""
    matching = filter_jobs(jobs, filters)
    profile = build_profile(resume_text)
    return rank_jobs(profile, matching)
