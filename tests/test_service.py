from jobfit.filters import SearchFilters
from jobfit.models import Job, Snapshot, SourceResult
from jobfit import service
from jobfit.service import (
    STATUS_CACHED,
    STATUS_FAILED,
    STATUS_FALLBACK,
    STATUS_LIVE,
    STATUS_LIVE_ONLY,
    STATUS_NOT_CONFIGURED,
    STATUS_SKIPPED,
    STATUS_SNAPSHOT,
    STATUS_UNAVAILABLE,
    SourceStatus,
    build_snapshot_from_results,
    carry_over_rate_limited,
    initial_outcome,
    refresh_from_live,
    search_jobs,
)
from jobfit.sources import (
    GLOBAL_GROUP,
    INDIA_BOARDS_GROUP,
    INDIA_GROUP,
    FetchContext,
    SourceSpec,
    build_fetch_context,
)

SPEC_A = SourceSpec("Greenhouse · Acme", "greenhouse", INDIA_GROUP, company="Acme", token="acme")
SPEC_B = SourceSpec("Test Global Board", "jobicy", GLOBAL_GROUP)
SPEC_R = SourceSpec("Remotive", "remotive", GLOBAL_GROUP, rate_limited=True)
SPEC_ADZUNA = SourceSpec("Adzuna · India", "adzuna", INDIA_BOARDS_GROUP, requires_key=True)
SPEC_JOOBLE = SourceSpec("Jooble · India", "jooble", INDIA_BOARDS_GROUP, requires_key=True)
TEST_SPECS = [SPEC_A, SPEC_B, SPEC_R]


def make_job(
    source,
    title="Data Analyst",
    company="Acme",
    url="https://example.com/job",
    location="Bengaluru, India",
    description="Python SQL",
    published_at="2026-12-01",
    remote=False,
    worldwide=False,
):
    return Job(
        id=f"{source}-{url}",
        source=source,
        title=title,
        company=company,
        location=location,
        description=description,
        url=url,
        published_at=published_at,
        remote=remote,
        worldwide=worldwide,
    )


def base_snapshot():
    return Snapshot(
        fetched_at="2026-12-29T00:00:00Z",
        jobs=[
            make_job(SPEC_A.key, url="https://cached.example/a-old", title="Old India Role"),
            make_job(SPEC_B.key, url="https://cached.example/b-old", title="Old Global Role", location="Remote", remote=True),
            make_job(SPEC_R.key, url="https://cached.example/r-old", title="Old Remotive Role", location="Worldwide", remote=True, worldwide=True),
        ],
        sources={
            SPEC_A.key: {"ok": True, "count": 1, "error": ""},
            SPEC_B.key: {"ok": True, "count": 1, "error": ""},
            SPEC_R.key: {"ok": True, "count": 1, "error": ""},
        },
    )


def test_refresh_statuses_and_notes_are_transparent():
    snapshot = base_snapshot()
    calls = []
    new_a = make_job(SPEC_A.key, url="https://live.example/a-new", title="New India Role")

    def fake_fetch(specs):
        calls.append([spec.key for spec in specs])
        return [
            SourceResult(source=SPEC_A.key, jobs=[new_a], ok=True, elapsed=0.3),
            SourceResult(source=SPEC_B.key, ok=False, error="HTTP 503", elapsed=1.2),
        ]

    outcome = refresh_from_live(snapshot, specs=TEST_SPECS, fetch_all=fake_fetch)
    statuses = {item.source: item for item in outcome.statuses}

    # Remotive is never called during in-app live refresh (API rate limit).
    assert calls == [[SPEC_A.key, SPEC_B.key]]

    assert statuses[SPEC_A.key].status == STATUS_LIVE
    assert statuses[SPEC_A.key].elapsed == 0.3
    assert statuses[SPEC_A.key].note == ""
    assert statuses[SPEC_A.key].count == 1
    assert statuses[SPEC_B.key].status == STATUS_FALLBACK
    assert statuses[SPEC_B.key].count == 1
    assert "HTTP 503" in statuses[SPEC_B.key].note
    assert statuses[SPEC_R.key].status == STATUS_CACHED
    assert statuses[SPEC_R.key].count == 1
    assert "Remotive" in statuses[SPEC_R.key].note

    assert [job.url for job in outcome.jobs] == [
        "https://live.example/a-new",
        "https://cached.example/b-old",
        "https://cached.example/r-old",
    ]
    assert outcome.live is True
    assert outcome.total_sources == 3
    assert outcome.live_sources == 1
    assert outcome.cached_sources == 2
    assert outcome.failed_sources == 0
    assert outcome.fetched_at.endswith("Z")
    assert any("Remotive" in note for note in outcome.notes)
    assert any("1 source(s) could not be refreshed" in note for note in outcome.notes)


def test_refresh_missing_results_fall_back_per_source():
    outcome = refresh_from_live(base_snapshot(), specs=TEST_SPECS, fetch_all=lambda specs: [])
    statuses = {item.source: item for item in outcome.statuses}

    assert statuses[SPEC_A.key].status == STATUS_FALLBACK
    assert "no result returned" in statuses[SPEC_A.key].note
    assert statuses[SPEC_B.key].status == STATUS_FALLBACK
    assert statuses[SPEC_R.key].status == STATUS_CACHED
    assert outcome.live is False
    assert outcome.live_sources == 0
    assert outcome.cached_sources == 3
    assert outcome.failed_sources == 0
    assert [job.url for job in outcome.jobs] == [
        "https://cached.example/a-old",
        "https://cached.example/b-old",
        "https://cached.example/r-old",
    ]
    assert any("cached snapshot pool" in note for note in outcome.notes)


def test_refresh_with_empty_snapshot_and_failures_marks_sources_failed():
    snapshot = Snapshot(fetched_at="", jobs=[], sources={})
    new_a = make_job(SPEC_A.key, url="https://live.example/a-new")

    def fake_fetch(specs):
        return [
            SourceResult(source=SPEC_A.key, jobs=[new_a], ok=True),
            SourceResult(source=SPEC_B.key, ok=False, error="timed out"),
        ]

    outcome = refresh_from_live(snapshot, specs=TEST_SPECS, fetch_all=fake_fetch)
    statuses = {item.source: item for item in outcome.statuses}

    assert statuses[SPEC_A.key].status == STATUS_LIVE
    assert statuses[SPEC_B.key].status == STATUS_FAILED
    assert statuses[SPEC_B.key].count == 0
    assert statuses[SPEC_B.key].note == "timed out"
    assert statuses[SPEC_R.key].status == STATUS_CACHED
    assert statuses[SPEC_R.key].count == 0
    assert outcome.jobs == [new_a]
    assert outcome.live is True
    assert outcome.failed_sources == 1

    # Now nothing succeeds and no cache exists.
    outcome2 = refresh_from_live(
        snapshot,
        specs=TEST_SPECS,
        fetch_all=lambda specs: [SourceResult(source=SPEC_B.key, ok=False, error="timed out")],
    )
    statuses2 = {item.source: item for item in outcome2.statuses}
    assert statuses2[SPEC_A.key].status == STATUS_FAILED
    assert statuses2[SPEC_A.key].note == "no result returned"
    assert outcome2.jobs == []
    assert outcome2.live is False
    assert outcome2.failed_sources == 2
    assert any("no cached snapshot jobs were available" in note for note in outcome2.notes)


def test_refresh_survives_fetcher_exception_and_uses_snapshot():
    def exploding_fetch(specs):
        raise RuntimeError("network down")

    outcome = refresh_from_live(base_snapshot(), specs=TEST_SPECS, fetch_all=exploding_fetch)
    statuses = {item.source: item for item in outcome.statuses}

    assert statuses[SPEC_A.key].status == STATUS_FALLBACK
    assert "RuntimeError: network down" in statuses[SPEC_A.key].note
    assert statuses[SPEC_B.key].status == STATUS_FALLBACK
    assert statuses[SPEC_R.key].status == STATUS_CACHED
    assert outcome.live is False
    assert len(outcome.jobs) == 3
    assert any("Live refresh error: RuntimeError: network down" in note for note in outcome.notes)
    assert any("cached snapshot pool" in note for note in outcome.notes)


def test_refresh_can_include_rate_limited_source_when_explicitly_requested():
    calls = []
    new_r = make_job(SPEC_R.key, url="https://live.example/r-new", location="Worldwide", remote=True, worldwide=True)

    def fake_fetch(specs):
        calls.append([spec.key for spec in specs])
        return [
            SourceResult(source=SPEC_A.key, jobs=[], ok=True),
            SourceResult(source=SPEC_B.key, jobs=[], ok=True),
            SourceResult(source=SPEC_R.key, jobs=[new_r], ok=True),
        ]

    outcome = refresh_from_live(
        base_snapshot(),
        specs=TEST_SPECS,
        fetch_all=fake_fetch,
        include_rate_limited=True,
    )
    assert calls == [[SPEC_A.key, SPEC_B.key, SPEC_R.key]]
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_R.key].status == STATUS_LIVE
    assert [job.url for job in outcome.jobs] == ["https://live.example/r-new"]
    assert not any("Remotive" in note for note in outcome.notes)


def test_duplicate_roles_prefer_india_company_boards_over_global_boards():
    # Deliberately put the global board first in the specs list.
    global_spec = SourceSpec("Global Board", "jobicy", GLOBAL_GROUP)
    india_spec = SourceSpec("India Board", "greenhouse", INDIA_GROUP, company="Acme", token="acme")
    global_job = make_job("Global Board", title="ML Engineer", company="Acme", url="https://global.example/ml", location="Remote", remote=True, worldwide=True)
    india_job = make_job("India Board", title="ML Engineer", company="Acme", url="https://india.example/ml", location="Remote", remote=True, worldwide=True)

    def fake_fetch(specs):
        return [
            SourceResult(source="Global Board", jobs=[global_job], ok=True),
            SourceResult(source="India Board", jobs=[india_job], ok=True),
        ]

    outcome = refresh_from_live(
        Snapshot(fetched_at="", jobs=[], sources={}),
        specs=[global_spec, india_spec],
        fetch_all=fake_fetch,
    )
    assert [job.url for job in outcome.jobs] == ["https://india.example/ml"]
    assert [item.source for item in outcome.statuses] == ["Global Board", "India Board"]


def test_initial_outcome_from_snapshot():
    snapshot = base_snapshot()
    snapshot.sources[SPEC_B.key] = {"ok": False, "count": 1, "error": "HTTP 500"}
    outcome = initial_outcome(snapshot, TEST_SPECS)
    statuses = {item.source: item for item in outcome.statuses}

    assert outcome.live is False
    assert outcome.fetched_at == "2026-12-29T00:00:00Z"
    assert outcome.notes == []
    assert statuses[SPEC_A.key].status == STATUS_SNAPSHOT
    assert statuses[SPEC_A.key].label == "Cached snapshot"
    assert statuses[SPEC_A.key].note == ""
    assert statuses[SPEC_B.key].status == STATUS_SNAPSHOT
    assert "HTTP 500" in statuses[SPEC_B.key].note
    assert statuses[SPEC_R.key].status == STATUS_SNAPSHOT
    assert [job.url for job in outcome.jobs] == [
        "https://cached.example/a-old",
        "https://cached.example/b-old",
        "https://cached.example/r-old",
    ]
    assert outcome.live_sources == 0
    assert outcome.cached_sources == 3


def test_initial_outcome_handles_missing_entries_and_failed_sources():
    snapshot = Snapshot(
        fetched_at="2026-12-29T00:00:00Z",
        jobs=[],
        sources={
            SPEC_A.key: {"ok": False, "count": 0, "error": "timed out"},
            SPEC_B.key: {"ok": True, "count": 0, "error": ""},
        },
    )
    outcome = initial_outcome(snapshot, TEST_SPECS)
    statuses = {item.source: item for item in outcome.statuses}

    assert statuses[SPEC_A.key].status == STATUS_FAILED
    assert statuses[SPEC_A.key].note == "timed out"
    assert statuses[SPEC_B.key].status == STATUS_SNAPSHOT
    assert statuses[SPEC_B.key].count == 0
    assert statuses[SPEC_R.key].status == STATUS_UNAVAILABLE
    assert "Not present" in statuses[SPEC_R.key].note
    assert outcome.jobs == []

    empty = initial_outcome(Snapshot(fetched_at="", jobs=[], sources={}), TEST_SPECS)
    assert empty.fetched_at == ""
    assert all(item.status == STATUS_UNAVAILABLE for item in empty.statuses)


def test_build_snapshot_from_results_keeps_cached_jobs_on_failure():
    previous = base_snapshot()
    new_a = make_job(SPEC_A.key, url="https://live.example/a-new", title="New India Role")
    new_r = make_job(SPEC_R.key, url="https://live.example/r-new", location="Worldwide", remote=True, worldwide=True)
    results = [
        SourceResult(source=SPEC_A.key, jobs=[new_a], ok=True, elapsed=0.4),
        SourceResult(source=SPEC_B.key, ok=False, error="timed out", elapsed=15.0),
        SourceResult(source=SPEC_R.key, jobs=[new_r], ok=True, elapsed=0.2),
    ]

    snapshot, outcome = build_snapshot_from_results(previous, results, TEST_SPECS)
    assert snapshot.fetched_at == outcome.fetched_at
    assert snapshot.fetched_at.endswith("Z")
    assert [job.url for job in snapshot.jobs] == [
        "https://live.example/a-new",
        "https://cached.example/b-old",
        "https://live.example/r-new",
    ]
    assert snapshot.sources[SPEC_A.key]["ok"] is True
    assert snapshot.sources[SPEC_A.key]["status"] == STATUS_LIVE
    assert snapshot.sources[SPEC_A.key]["count"] == 1
    assert snapshot.sources[SPEC_B.key]["ok"] is False
    assert snapshot.sources[SPEC_B.key]["status"] == STATUS_FALLBACK
    assert snapshot.sources[SPEC_B.key]["count"] == 1
    assert "timed out" in snapshot.sources[SPEC_B.key]["error"]
    assert snapshot.sources[SPEC_R.key]["ok"] is True
    assert snapshot.sources[SPEC_R.key]["status"] == STATUS_LIVE
    assert outcome.live is True
    assert all(item.status == STATUS_LIVE for item in outcome.statuses if item.source != SPEC_B.key)

    # Reopening the freshly built snapshot shows the cached fallback plus the failure note.
    reopened = initial_outcome(snapshot, TEST_SPECS)
    statuses = {item.source: item for item in reopened.statuses}
    assert statuses[SPEC_B.key].status == STATUS_SNAPSHOT
    assert "Last refresh issue: timed out" in statuses[SPEC_B.key].note
    assert reopened.live is False
    assert len(reopened.jobs) == 3


def test_build_snapshot_marks_missing_results_as_failures_without_cache():
    old = Snapshot(fetched_at="", jobs=[], sources={})
    snapshot, outcome = build_snapshot_from_results(old, [], TEST_SPECS)
    assert snapshot.jobs == []
    for spec in TEST_SPECS:
        assert snapshot.sources[spec.key]["ok"] is False
        assert snapshot.sources[spec.key]["status"] == STATUS_FAILED
        assert snapshot.sources[spec.key]["error"] == "no result returned"
    assert outcome.live is False


def test_carry_over_rate_limited_keeps_previous_jobs_and_status_order():
    previous = base_snapshot()
    fetched_specs = [SPEC_A, SPEC_B]
    new_a = make_job(SPEC_A.key, url="https://live.example/a-new", title="New India Role")

    # Simulate a refresh that skipped Remotive entirely.
    partial, outcome = build_snapshot_from_results(
        previous,
        [
            SourceResult(source=SPEC_A.key, jobs=[new_a], ok=True, elapsed=0.4),
            SourceResult(source=SPEC_B.key, ok=False, error="HTTP 503"),
        ],
        fetched_specs,
    )
    assert SPEC_R.key not in partial.sources
    assert [job.url for job in partial.jobs] == [
        "https://live.example/a-new",
        "https://cached.example/b-old",
    ]

    snapshot, full_outcome = carry_over_rate_limited(previous, partial, outcome, TEST_SPECS)
    assert [item.source for item in full_outcome.statuses] == [
        SPEC_A.key,
        SPEC_B.key,
        SPEC_R.key,
    ]
    statuses = {item.source: item for item in full_outcome.statuses}
    assert statuses[SPEC_R.key].status == STATUS_CACHED
    assert statuses[SPEC_R.key].count == 1
    assert "rate-limited" in statuses[SPEC_R.key].note
    assert full_outcome.live_sources == 1
    assert full_outcome.cached_sources == 2
    assert snapshot.sources[SPEC_R.key]["status"] == STATUS_CACHED
    assert snapshot.sources[SPEC_R.key]["count"] == 1
    assert snapshot.sources[SPEC_R.key]["ok"] is True
    assert [job.url for job in snapshot.jobs] == [
        "https://live.example/a-new",
        "https://cached.example/b-old",
        "https://cached.example/r-old",
    ]

    reopened = initial_outcome(snapshot, TEST_SPECS)
    assert len(reopened.jobs) == 3
    assert all(item.status in {STATUS_SNAPSHOT, STATUS_FAILED} for item in reopened.statuses)

    # Extra call with a fresh snapshot would not duplicate carried-over jobs.
    again, _ = carry_over_rate_limited(previous, snapshot, type("O", (), {"statuses": list(full_outcome.statuses)})(), TEST_SPECS)
    assert len(again.jobs) == 3


def test_carry_over_rate_limited_without_previous_cache_marks_unavailable():
    previous = Snapshot(fetched_at="", jobs=[], sources={})
    new_a = make_job(SPEC_A.key, url="https://live.example/a-new")
    snapshot, outcome = build_snapshot_from_results(
        previous,
        [
            SourceResult(source=SPEC_A.key, jobs=[new_a], ok=True),
            SourceResult(source=SPEC_B.key, jobs=[], ok=True),
        ],
        [SPEC_A, SPEC_B],
    )
    snapshot, outcome = carry_over_rate_limited(previous, snapshot, outcome, TEST_SPECS)
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_R.key].status == STATUS_UNAVAILABLE
    assert statuses[SPEC_R.key].count == 0
    assert "no cached jobs yet" in statuses[SPEC_R.key].note
    assert snapshot.sources[SPEC_R.key]["ok"] is False
    assert snapshot.sources[SPEC_R.key]["status"] == STATUS_UNAVAILABLE

    reopened = initial_outcome(snapshot, TEST_SPECS)
    reopened_statuses = {item.source: item for item in reopened.statuses}
    assert reopened_statuses[SPEC_R.key].status == STATUS_FAILED
    assert "rate-limited" in reopened_statuses[SPEC_R.key].note

    # No rate-limited specs selected: returns inputs unchanged.
    same_snapshot, same_outcome = carry_over_rate_limited(previous, snapshot, outcome, [SPEC_A, SPEC_B])
    assert same_snapshot is snapshot
    assert same_outcome is outcome


def test_search_jobs_applies_filters_then_ranks():
    resume = "Python, pandas, scikit-learn, SQL, Git, machine learning, data analysis"
    jobs = [
        make_job(
            SPEC_A.key,
            title="Machine Learning Intern",
            company="Acme",
            url="https://x/1",
            location="Bengaluru, India",
            description="Build machine learning models with Python, pandas, scikit-learn, SQL and Git.",
            published_at="2026-12-10",
            remote=False,
        ),
        make_job(
            SPEC_B.key,
            title="Machine Learning Engineer",
            company="Beta",
            url="https://x/2",
            location="Berlin, Germany",
            description="Python machine learning with PyTorch.",
            published_at="2026-12-11",
            remote=True,
        ),
        make_job(
            SPEC_B.key,
            title="Data Analyst",
            company="Gamma",
            url="https://x/3",
            location="Remote",
            description="SQL and data analysis with Python and Tableau.",
            published_at="2026-12-09",
            remote=True,
            worldwide=True,
        ),
        make_job(
            SPEC_A.key,
            title="Senior Machine Learning Engineer",
            company="Delta",
            url="https://x/4",
            location="Bengaluru, India",
            description="Python machine learning SQL.",
            published_at="2026-12-12",
            remote=False,
        ),
        make_job(
            SPEC_A.key,
            title="Graphic Designer",
            company="Epsilon",
            url="https://x/5",
            location="Bengaluru, India",
            description="Create brand illustrations.",
            published_at="2026-12-12",
            remote=False,
        ),
    ]

    india_filters = SearchFilters(
        role_queries=["machine learning", "data analyst"],
        location="India",
        experience_level="entry_or_mid",
        remote_only=False,
        include_worldwide_remote=True,
    )
    ranked = search_jobs(resume, jobs, india_filters)
    assert [item.job.title for item in ranked] == ["Machine Learning Intern", "Data Analyst"]
    assert ranked[0].match.fit_score > ranked[1].match.fit_score
    assert ranked[0].match.fit_score >= 55

    india_only = SearchFilters(
        role_queries=["machine learning", "data analyst"],
        location="India",
        experience_level="entry_or_mid",
        include_worldwide_remote=False,
    )
    assert [item.job.title for item in search_jobs(resume, jobs, india_only)] == ["Machine Learning Intern"]

    remote_only = SearchFilters(role_queries=[], experience_level="any", remote_only=True)
    assert [item.job.title for item in search_jobs(resume, jobs, remote_only)] == [
        "Data Analyst",
        "Machine Learning Engineer",
    ]

    senior_only = SearchFilters(role_queries=[], experience_level="senior")
    assert [item.job.title for item in search_jobs(resume, jobs, senior_only)] == [
        "Senior Machine Learning Engineer"
    ]


def test_source_status_label():
    assert SourceStatus("X", GLOBAL_GROUP, STATUS_CACHED, 3).label == "Cached (rate limit)"
    assert SourceStatus("X", GLOBAL_GROUP, STATUS_LIVE, 3).label == "Live"
    assert SourceStatus("X", GLOBAL_GROUP, "something-new", 3).label == "Something New"


# --------------------------------------------------------------------------------------
# Optional keyed sources (Adzuna India, Jooble India)
# --------------------------------------------------------------------------------------


def test_initial_outcome_marks_keyed_sources_not_configured_without_keys():
    outcome = initial_outcome(base_snapshot(), [SPEC_A, SPEC_ADZUNA, SPEC_JOOBLE])
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_A.key].status == STATUS_SNAPSHOT
    assert statuses[SPEC_ADZUNA.key].status == STATUS_NOT_CONFIGURED
    assert statuses[SPEC_JOOBLE.key].status == STATUS_NOT_CONFIGURED
    assert "ADZUNA_APP_ID and ADZUNA_APP_KEY" in statuses[SPEC_ADZUNA.key].note
    assert "JOOBLE_API_KEY" in statuses[SPEC_JOOBLE.key].note
    assert outcome.not_configured_sources == 2
    assert outcome.failed_sources == 0
    assert outcome.live is False
    assert all(job.source != SPEC_ADZUNA.key for job in outcome.jobs)


def test_initial_outcome_marks_configured_keyed_sources_live_only(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    outcome = initial_outcome(base_snapshot(), [SPEC_A, SPEC_ADZUNA, SPEC_JOOBLE])
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_ADZUNA.key].status == STATUS_LIVE_ONLY
    assert statuses[SPEC_JOOBLE.key].status == STATUS_NOT_CONFIGURED
    assert "Find live jobs now" in statuses[SPEC_ADZUNA.key].note
    assert outcome.live_only_sources == 1
    assert outcome.not_configured_sources == 1
    assert outcome.failed_sources == 0

    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-key")
    both = initial_outcome(base_snapshot(), [SPEC_ADZUNA, SPEC_JOOBLE])
    assert both.live_only_sources == 2
    assert both.not_configured_sources == 0
    assert not any("id" == item.note or "key" == item.note for item in both.statuses)


def test_refresh_does_not_call_unconfigured_keyed_sources():
    snapshot = base_snapshot()
    seen_specs = []
    live_a = make_job(SPEC_A.key, url="https://live.example/a-new", title="New India Role")

    def fake_fetch_all(items):
        seen_specs.extend(spec.key for spec in items)
        return [
            SourceResult(source=SPEC_A.key, jobs=[live_a], ok=True, elapsed=0.1),
        ]

    outcome = refresh_from_live(
        snapshot,
        [SPEC_A, SPEC_ADZUNA, SPEC_JOOBLE],
        fetch_all=fake_fetch_all,
    )
    assert seen_specs == [SPEC_A.key]
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_ADZUNA.key].status == STATUS_NOT_CONFIGURED
    assert statuses[SPEC_JOOBLE.key].status == STATUS_NOT_CONFIGURED
    assert outcome.failed_sources == 0
    assert outcome.live_sources == 1
    assert "ADZUNA_APP_KEY" in statuses[SPEC_ADZUNA.key].note


def test_refresh_passes_filter_context_to_configured_keyed_sources(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-key")
    calls = []

    def fake_fetch_sources(items, timeout=None, max_workers=None, context=None):
        calls.append(([spec.key for spec in items], context))
        return [
            SourceResult(source=SPEC_A.key, jobs=[make_job(SPEC_A.key)], ok=True, elapsed=0.2),
            SourceResult(
                source=SPEC_ADZUNA.key,
                jobs=[
                    make_job(
                        SPEC_ADZUNA.key,
                        url="https://www.adzuna.in/land/ad/1",
                        title="Adzuna Data Analyst",
                    )
                ],
                ok=True,
                elapsed=0.5,
            ),
            SourceResult(
                source=SPEC_JOOBLE.key,
                jobs=[
                    make_job(
                        SPEC_JOOBLE.key,
                        url="https://in.jooble.org/jdp/1",
                        title="Jooble ML Intern",
                        location="Pune, India",
                    )
                ],
                ok=True,
                elapsed=0.7,
            ),
        ]

    monkeypatch.setattr(service, "fetch_sources", fake_fetch_sources)
    context = build_fetch_context(["Data Analyst", "ML Intern"], "Pune")
    outcome = refresh_from_live(
        base_snapshot(), [SPEC_A, SPEC_ADZUNA, SPEC_JOOBLE], context=context
    )

    assert len(calls) == 1
    assert calls[0][0] == [SPEC_A.key, SPEC_ADZUNA.key, SPEC_JOOBLE.key]
    assert calls[0][1] == FetchContext(role_queries=("Data Analyst", "ML Intern"), location="Pune")
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_ADZUNA.key].status == STATUS_LIVE
    assert statuses[SPEC_ADZUNA.key].count == 1
    assert statuses[SPEC_JOOBLE.key].status == STATUS_LIVE
    assert statuses[SPEC_JOOBLE.key].count == 1
    assert outcome.live is True
    assert outcome.live_sources == 3
    titles = {job.title for job in outcome.jobs}
    assert {"Adzuna Data Analyst", "Jooble ML Intern"} <= titles
    assert outcome.not_configured_sources == 0 and outcome.skipped_sources == 0


def test_refresh_skips_configured_keyed_sources_without_role_keywords(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-key")
    calls = []

    def fake_fetch_sources(items, timeout=None, max_workers=None, context=None):
        calls.append(([spec.key for spec in items], context))
        return [SourceResult(source=SPEC_A.key, jobs=[make_job(SPEC_A.key)], ok=True, elapsed=0.2)]

    monkeypatch.setattr(service, "fetch_sources", fake_fetch_sources)
    outcome = refresh_from_live(
        base_snapshot(),
        [SPEC_A, SPEC_ADZUNA, SPEC_JOOBLE],
        context=build_fetch_context([], "India"),
    )
    assert calls[0][0] == [SPEC_A.key]
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_ADZUNA.key].status == STATUS_SKIPPED
    assert statuses[SPEC_JOOBLE.key].status == STATUS_SKIPPED
    assert "No role keywords" in statuses[SPEC_ADZUNA.key].note
    assert outcome.skipped_sources == 2
    assert outcome.failed_sources == 0


def test_refresh_reports_keyed_source_failure_without_fallback(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    snapshot = base_snapshot()
    error = "HTTP 429 — quota or rate limit reached; try again later"

    def fake_fetch_all(items):
        return [
            SourceResult(source=SPEC_A.key, jobs=[make_job(SPEC_A.key)], ok=True, elapsed=0.1),
            SourceResult(source=SPEC_ADZUNA.key, ok=False, error=error, elapsed=2.0),
        ]

    outcome = refresh_from_live(
        snapshot,
        [SPEC_A, SPEC_ADZUNA],
        fetch_all=fake_fetch_all,
        context=build_fetch_context(["Data Analyst"]),
    )
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_ADZUNA.key].status == STATUS_FAILED
    assert statuses[SPEC_ADZUNA.key].count == 0
    assert "HTTP 429" in statuses[SPEC_ADZUNA.key].note
    assert outcome.failed_sources == 1
    assert all(job.source != SPEC_ADZUNA.key for job in outcome.jobs)


def test_refresh_redacts_keys_from_batch_errors_and_notes(monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-super-secret")
    snapshot = base_snapshot()

    def failing_fetch_all(items):
        raise RuntimeError("POST https://in.jooble.org/api/jooble-super-secret failed")

    outcome = refresh_from_live(
        snapshot,
        [SPEC_A, SPEC_JOOBLE],
        fetch_all=failing_fetch_all,
        context=build_fetch_context(["Data Analyst"]),
    )
    for status in outcome.statuses:
        assert "jooble-super-secret" not in status.note
    for note in outcome.notes:
        assert "jooble-super-secret" not in note
    assert any("[redacted]" in note for note in outcome.notes)
    statuses = {item.source: item for item in outcome.statuses}
    assert statuses[SPEC_A.key].status == STATUS_FALLBACK
    assert statuses[SPEC_JOOBLE.key].status == STATUS_FAILED


def test_source_status_labels_for_keyed_states():
    assert SourceStatus("X", INDIA_BOARDS_GROUP, STATUS_NOT_CONFIGURED, 0).label == "Not configured"
    assert SourceStatus("X", INDIA_BOARDS_GROUP, STATUS_LIVE_ONLY, 0).label == "Live only"
    assert SourceStatus("X", INDIA_BOARDS_GROUP, STATUS_SKIPPED, 0).label == "Skipped"
