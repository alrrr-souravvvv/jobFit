import re

from jobfit import components as c
from jobfit.filters import SearchFilters
from jobfit.matcher import build_profile, compute_match, fit_label
from jobfit.models import Job, RankedJob
from jobfit.service import (
    STATUS_CACHED,
    STATUS_FAILED,
    STATUS_LIVE,
    STATUS_LIVE_ONLY,
    STATUS_NOT_CONFIGURED,
    STATUS_SKIPPED,
    STATUS_SNAPSHOT,
    STATUS_UNAVAILABLE,
    SearchOutcome,
    SourceStatus,
)
from jobfit.sources import GLOBAL_GROUP, INDIA_GROUP, SOURCE_SPECS

RESUME = "Python, SQL, pandas, scikit-learn, machine learning, Git, Streamlit, NumPy"


def make_job(**overrides):
    base = dict(
        id="abc123def4567890",
        source="Greenhouse · Groww",
        title="Data Analyst",
        company="Groww",
        location="Bengaluru, India",
        description="Analyse data with SQL and Python. Build dashboards and machine learning models.",
        url="https://job-boards.greenhouse.io/groww/jobs/1",
        tags=["Data", "Analytics"],
        published_at="2026-12-16",
        remote=False,
        worldwide=False,
    )
    base.update(overrides)
    return Job(**base)


def ranked_job(resume=RESUME, **overrides):
    job = make_job(**overrides)
    match = compute_match(build_profile(resume), job.title + " " + " ".join(job.tags) + " " + job.description)
    return RankedJob(job=job, match=match)


def sample_outcome(live=False):
    if live:
        statuses = [
            SourceStatus("Greenhouse · Groww", INDIA_GROUP, STATUS_LIVE, 8, elapsed=0.4),
            SourceStatus("Lever · Paytm", INDIA_GROUP, STATUS_FAILED, 0, note="HTTP 503 <script>", elapsed=1.2),
            SourceStatus("Jobicy", GLOBAL_GROUP, STATUS_LIVE, 100, elapsed=2.5),
            SourceStatus("Remotive", GLOBAL_GROUP, STATUS_CACHED, 10, note="Served from snapshot: max ~4 requests/day."),
        ]
        notes = ["Remotive is served from the cached snapshot during live refresh.", "1 source(s) failed."]
    else:
        statuses = [
            SourceStatus("Greenhouse · Groww", INDIA_GROUP, STATUS_SNAPSHOT, 8),
            SourceStatus("Jobicy", GLOBAL_GROUP, STATUS_SNAPSHOT, 100, note="Last refresh issue: timed out"),
            SourceStatus("Remotive", GLOBAL_GROUP, STATUS_UNAVAILABLE, 0, note="Not present in the cached snapshot"),
        ]
        notes = []
    return SearchOutcome(
        jobs=[make_job(), make_job(id="xyz", url="https://example.com/2", title="ML Intern")],
        statuses=statuses,
        fetched_at="2026-12-29T19:18:31Z",
        live=live,
        notes=notes,
    )


def assert_no_blank_lines(html_text):
    assert "\n\n" not in html_text


# --------------------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------------------


def test_format_helpers():
    assert c.format_date("2026-12-29") == "29 Dec 2026"
    assert c.format_date("2026-01-05T10:00:00Z") == "5 Jan 2026"
    assert c.format_date("bad") == ""
    assert c.format_date("") == ""
    assert c.format_timestamp("2026-12-29T19:18:31Z") == "29 Dec 2026, 19:18 UTC"
    assert c.format_timestamp("2026-12-30T00:48:31+05:30") == "29 Dec 2026, 19:18 UTC"
    assert c.format_timestamp("") == ""
    assert c.format_pct(0.663) == "66%"
    assert c.format_pct(0.023) == "2.3%"
    assert c.format_pct(1.0) == "100%"
    assert c.format_pct(None) == "—"


def test_score_tone_boundaries_match_matcher_thresholds():
    assert c.score_tone(None) == "none"
    assert c.score_tone(0) == "low"
    assert c.score_tone(34) == "low"
    assert c.score_tone(35) == "partial"
    assert c.score_tone(54) == "partial"
    assert c.score_tone(55) == "good"
    assert c.score_tone(74) == "good"
    assert c.score_tone(75) == "strong"
    assert c.score_tone(100) == "strong"


# --------------------------------------------------------------------------------------
# Score ring
# --------------------------------------------------------------------------------------


def test_score_ring_with_score():
    ring = c.score_ring(75)
    assert 'role="img"' in ring
    assert 'aria-label="Fit score 75 out of 100, Strong match"' in ring
    assert ">75</text>" in ring
    assert ">Strong</span>" in ring
    assert 'stroke-dashoffset="' in ring
    # 75/100 leaves 25% of the circumference un-filled.
    offset = float(re.search(r'stroke-dashoffset="([0-9.]+)"', ring).group(1))
    assert abs(offset - c.RING_CIRCUMFERENCE * 0.25) < 0.02
    assert_no_blank_lines(ring)


def test_score_ring_without_resume_and_zero():
    ring = c.score_ring(None)
    assert "jf-score--none" in ring
    assert "No fit score yet" in ring
    assert ">–</text>" in ring
    assert "stroke-dashoffset" not in ring
    assert "Add resume" in ring

    zero = c.score_ring(0)
    assert "jf-score--low" in zero
    assert ">0</text>" in zero
    assert "stroke-dashoffset" not in zero  # no progress arc for a zero score

    # Clamps out-of-range values and can omit the label for the big JD ring.
    assert "Fit score 100 out of 100" in c.score_ring(150)
    assert c.score_ring(150).count(">100</text>") == 1
    big = c.score_ring(48, size=88, show_label=False)
    assert 'width="88"' in big
    assert "jf-ring-label" not in big


def test_fit_label_matches_component_short_labels():
    for score in (0, 34, 35, 54, 55, 74, 75, 100):
        assert fit_label(score).replace(" match", "") in c.score_ring(score)


# --------------------------------------------------------------------------------------
# Chips and job cards
# --------------------------------------------------------------------------------------


def test_render_chips_for_none_inside_plain_list_and_overflow():
    assert c.render_chips([]) == ""
    assert c.render_chips(["  ", ""]) == ""
    chips = c.render_chips(["Python", "SQL", "PyTorch"], "missing", limit=2)
    assert chips.count("jf-chip--missing") == 2
    assert "+1 more" in chips
    assert "PyTorch" not in chips


def test_render_job_card_with_resume():
    item = ranked_job()
    card = c.render_job_card(item, has_resume=True)
    assert_no_blank_lines(card)

    assert card.startswith('<article class="jf-card" aria-labelledby="jf-job-abc123def4567890">')
    assert '<p class="jf-title" role="heading" aria-level="3" id="jf-job-abc123def4567890">' in card
    assert 'href="https://job-boards.greenhouse.io/groww/jobs/1"' in card
    assert 'target="_blank" rel="noopener noreferrer"' in card
    assert "rel=\"noopener noreferrer\" aria-label=\"View and apply: Data Analyst at Groww" in card
    assert "Groww" in card and "Bengaluru, India" in card
    assert 'Source: Greenhouse · Groww' in card
    assert "Posted 16 Dec 2026" in card
    assert "jf-badge--remote" not in card
    assert "On your resume" in card
    # Matched chips reflect the real match.
    for skill in item.match.matched_skills[:5]:
        assert skill in card
    assert f"{item.match.fit_score} / 100" in card
    assert "Skill evidence" in card and "Wording" in card
    assert "Why this score &amp; full description" in card
    assert "<details" in card and "<summary>" in card
    assert "Build dashboards and machine learning models." in card
    assert "Analytics" in card  # posting tags in details


def test_render_job_card_without_resume_hides_scores_and_gaps():
    card = c.render_job_card(ranked_job(), has_resume=False)
    assert "No fit score yet" in card
    assert "Add resume" in card
    assert "Why this score" not in card
    assert ">Full description</summary>" in card
    assert "Add your resume in the sidebar" in card
    assert "Skill evidence" not in card
    assert "On your resume" not in card


def test_render_job_card_escapes_untrusted_source_text_and_rejects_bad_urls():
    evil = ranked_job(
        title='<script>alert("x")</script> ML Engineer',
        company="Acme & <b>Sons</b>",
        location='Remote" onmouseover="steal()',
        description='<img src=x onerror=alert(1)> & more',
        tags=["<b>tag</b>"],
        source="Board <i>X</i>",
        url="javascript:alert(1)",
    )
    card = c.render_job_card(evil, has_resume=True)
    assert "<script>" not in card
    assert "<img" not in card
    assert "<b>tag</b>" not in card
    assert "<i>X</i>" not in card
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; ML Engineer" in card
    assert "Acme &amp; &lt;b&gt;Sons&lt;/b&gt;" in card
    assert "javascript:alert" not in card
    assert "Application link unavailable" in card
    assert "jf-apply" in card  # disabled span is styled but has no href
    assert "href=" not in card

    bad_remote = ranked_job(url="ftp://example.com/job", remote=True, worldwide=True)
    card2 = c.render_job_card(bad_remote, has_resume=True)
    assert "ftp://" not in card2
    assert "jf-badge--remote" in card2 and "jf-badge--worldwide" in card2


def test_render_job_card_empty_description_gets_fallback_copy():
    card = c.render_job_card(ranked_job(description="", published_at="", tags=[]), has_resume=True)
    assert "No description was provided by the source." in card
    assert "Posted" not in card
    assert "Posting tags" not in card


def test_render_job_card_missing_skills_listed_when_resume_lacks_them():
    item = ranked_job(resume="Excel, PowerPoint", description="Python, SQL, PyTorch, Docker and Kubernetes.")
    card = c.render_job_card(item, has_resume=True)
    assert "Not found on your resume" in card
    assert "jf-chip--missing" in card


def test_render_job_list_wraps_cards():
    assert c.render_job_list([], has_resume=True) == ""
    html_text = c.render_job_list([ranked_job(), ranked_job(id="zzz", title="Second Role", url="https://example.com/2")], has_resume=True)
    assert html_text.startswith('<div class="jf-list">')
    assert html_text.count('<article class="jf-card"') == 2
    assert no_blank_lines_safe(html_text)


def no_blank_lines_safe(text):
    assert_no_blank_lines(text)
    return True


# --------------------------------------------------------------------------------------
# Result bar, notes, source panel
# --------------------------------------------------------------------------------------


def test_render_result_bar_snapshot_and_live_states():
    snap = sample_outcome(live=False)
    bar = c.render_result_bar(matched_count=1, outcome=snap, has_resume=True)
    assert_no_blank_lines(bar)
    assert "<strong>1</strong> matching role" in bar
    assert "from 2 jobs in the pool" in bar
    assert "2 cached" in bar
    assert "Cached snapshot from 29 Dec 2026, 19:18 UTC" in bar
    assert "live" not in bar

    live = sample_outcome(live=True)
    bar_live = c.render_result_bar(matched_count=12, outcome=live, has_resume=False)
    assert "<strong>12</strong> matching roles" in bar_live
    assert "newest first — add a resume to rank by fit" in bar_live
    assert "2 live" in bar_live and "1 cached" in bar_live and "1 failed" in bar_live
    assert "Refreshed 29 Dec 2026, 19:18 UTC" in bar_live

    empty = SearchOutcome()
    bar_empty = c.render_result_bar(matched_count=0, outcome=empty, has_resume=False)
    assert "No jobs in the pool yet" in bar_empty
    assert "No snapshot loaded yet" in bar_empty


def test_render_notes():
    assert c.render_notes(sample_outcome(live=False)) == ""
    notes = c.render_notes(sample_outcome(live=True))
    assert "How this job pool was built" in notes
    assert "Remotive is served from the cached snapshot" in notes
    assert_no_blank_lines(notes)


def test_render_source_panel_groups_statuses_and_escapes_notes():
    panel = c.render_source_panel(sample_outcome(live=True))
    assert_no_blank_lines(panel)
    assert "4 sources · 2 live · 1 cached · 1 failed" in panel
    assert "India company boards" in panel and "Global remote boards" in panel
    assert "1/2 live · 8 jobs" in panel  # Groww live + Paytm failed, counts summed
    assert "Live" in panel and "Cached (limit)" in panel and "Failed" in panel
    assert "HTTP 503 &lt;script&gt;" in panel
    assert "<script>" not in panel
    assert "0.4s" in panel and "2.5s" in panel
    assert "jf-status--failed" in panel and "jf-status--live" in panel

    no_statuses = c.render_source_panel(SearchOutcome())
    assert "No source information available." in no_statuses

    snapshot_panel = c.render_source_panel(sample_outcome(live=False))
    assert "From snapshot" in snapshot_panel and "Not in snapshot" in snapshot_panel
    assert "Last refresh issue: timed out" in snapshot_panel


def test_render_board_links_markup_and_safety():
    from jobfit.ui import BoardLink, BoardSearch

    searches = [
        BoardSearch(
            "Machine Learning",
            "India",
            (
                BoardLink(
                    "LinkedIn",
                    "LinkedIn",
                    "https://www.linkedin.com/jobs/search/?keywords=Machine%20Learning&location=India",
                ),
                BoardLink(
                    "Internshala",
                    "Internshala internships",
                    "https://internshala.com/internships/keywords-machine-learning/",
                ),
            ),
        ),
        BoardSearch(
            '<script>"x"',
            "Remote",
            (
                BoardLink("Evil", "Evil", "javascript:alert(1)"),
                BoardLink("LinkedIn", "LinkedIn", "https://www.linkedin.com/jobs/search/?keywords=%3Cscript%3E"),
            ),
        ),
    ]
    html = c.render_board_links(searches)
    assert_no_blank_lines(html)
    assert "Search this role on other boards" in html
    assert "JobFit does not fetch these sites" in html
    assert 'role="heading" aria-level="3"' in html
    assert html.count('target="_blank" rel="noopener noreferrer"') == 3  # unsafe URL dropped
    assert "javascript:alert" not in html
    assert 'href="https://internshala.com/internships/keywords-machine-learning/"' in html
    assert "Internshala internships" in html
    assert "&lt;script&gt;&quot;x&quot;" in html and "<script>" not in html
    assert "<strong>Machine Learning</strong><span> · India</span>" in html
    assert "opens in a new tab" in html
    assert html.count("jf-boards-group") == 2
    assert c.render_board_links([]) == ""


def test_render_callout_escapes_content():
    block = c.render_callout("<b>Careful</b>", "warn", title="Heads up")
    assert "&lt;b&gt;Careful&lt;/b&gt;" in block
    assert "jf-callout--warn" in block
    assert "Heads up" in block
    assert "role=" not in block
    assert_no_blank_lines(block)
    alert = c.render_callout("Fix this", "warn", role="alert")
    assert 'class="jf-callout jf-callout--warn" role="alert"' in alert


# --------------------------------------------------------------------------------------
# Empty states and suggestions
# --------------------------------------------------------------------------------------


def test_empty_suggestions_are_counted_and_ordered():
    jobs = [
        make_job(id="1", title="Data Analyst Intern", location="Bengaluru, India", description="Python SQL", remote=False, tags=[]),
        make_job(id="2", title="Senior Data Scientist", location="Bengaluru, India", description="Python SQL", remote=False, tags=[]),
        make_job(id="3", title="ML Engineer", location="Remote", description="Python, machine learning", remote=True, worldwide=True, tags=[]),
    ]
    filters = SearchFilters(
        role_queries=["machine learning"],
        location="Pune",
        experience_level="entry",
        remote_only=True,
        include_worldwide_remote=False,
    )
    suggestions = c.empty_suggestions(jobs, filters)
    assert suggestions == []  # nothing matches at all, so no misleading hints

    filters2 = SearchFilters(role_queries=["machine learning"], location="India", experience_level="entry", remote_only=False)
    suggestions2 = c.empty_suggestions(jobs, filters2)
    assert any("Removing the role keywords" in item and "1 role" in item for item in suggestions2)
    assert any("Entry + mid-level (no senior)" in item and "1 role" in item for item in suggestions2)

    filters3 = SearchFilters(
        role_queries=["data"],
        location="Pune",
        experience_level="any",
        remote_only=False,
    )
    suggestions3 = c.empty_suggestions(jobs, filters3)
    assert any("Clearing the location filter (“Pune”)" in item and "2 roles" in item for item in suggestions3)
    assert len(suggestions3) <= 3

    filters4 = SearchFilters(experience_level="any", remote_only=True)
    assert any("Turning off “Remote only” would show 3 roles." in item for item in c.empty_suggestions(jobs, filters4))


def test_render_empty_results_lists_filters_and_suggestions():
    filters = SearchFilters(role_queries=["machine learning"], location="India", experience_level="entry_or_mid")
    block = c.render_empty_results(filters, ["Removing the role keywords would show 4 roles."])
    assert "No roles match these filters right now." in block
    assert "Roles: machine learning · Location: India · Experience: Entry + mid-level (no senior) · Worldwide remote included" in block
    assert "<li>Removing the role keywords would show 4 roles.</li>" in block
    assert_no_blank_lines(block)

    no_hints = c.render_empty_results(SearchFilters(location="India"), [])
    assert "reset the filters in the sidebar" in no_hints


def test_result_signature_changes_with_any_input():
    outcome = sample_outcome()
    filters = SearchFilters(role_queries=["ml"], location="India")
    base = c.result_signature("resume A", filters, outcome)
    assert base == c.result_signature("resume A", SearchFilters(role_queries=["ml"], location="India"), outcome)
    assert base != c.result_signature("resume B", filters, outcome)
    assert base != c.result_signature("resume A", SearchFilters(role_queries=["ml"], location="Pune"), outcome)
    assert base != c.result_signature("resume A", SearchFilters(role_queries=["ml"], location="India", remote_only=True), outcome)
    other = sample_outcome()
    other.fetched_at = "2026-12-30T00:00:00Z"
    assert base != c.result_signature("resume A", filters, other)
    live = sample_outcome(live=True)
    assert base != c.result_signature("resume A", filters, live)
    fewer = SearchOutcome(jobs=outcome.jobs[:1], statuses=outcome.statuses, fetched_at=outcome.fetched_at)
    assert base != c.result_signature("resume A", filters, fewer)


# --------------------------------------------------------------------------------------
# Hero, sidebar resume card, footer, JD, how it works
# --------------------------------------------------------------------------------------


def test_render_hero_uses_real_counts():
    hero = c.render_hero(sample_outcome())
    assert_no_blank_lines(hero)
    assert "<h1>See which open roles <em>actually</em> fit your resume.</h1>" in hero
    assert ">2<" in hero and "open roles in the pool" in hero
    assert f">{len(SOURCE_SPECS)}<" in hero
    keyless_live = sum(
        1 for spec in SOURCE_SPECS if not spec.rate_limited and not spec.requires_key
    )
    keyed = sum(1 for spec in SOURCE_SPECS if spec.requires_key)
    assert f"{keyless_live} fetchable live + {keyed} keyed + 1 cached" in hero
    assert "29 Dec 2026" in hero
    empty = c.render_hero(SearchOutcome())
    assert "0<" in empty and "—" in empty


def test_render_sidebar_resume_card():
    with_skills = c.render_sidebar_resume("resume.pdf", "Python SQL " * 10, ["Python", "SQL", "PyTorch", "Docker", "Kubernetes", "Git", "Linux", "AWS", "Redis", "Kafka"])
    assert "resume.pdf" in with_skills
    assert "110 characters" in with_skills
    assert "10 skills detected" in with_skills
    assert "+2 more" in with_skills  # limited to 8 chips
    assert_no_blank_lines(with_skills)

    without = c.render_sidebar_resume("<paste>", "x" * 25, [])
    assert "&lt;paste&gt;" in without
    assert "25 characters" in without
    assert "No recognized technical skills found yet" in without


def test_render_footer():
    footer = c.render_footer()
    assert "never sent to job boards" in footer
    assert_no_blank_lines(footer)


def test_render_jd_panel_with_skills_and_stale_notice():
    match = compute_match(build_profile(RESUME), "We need Python, SQL, pandas, PyTorch, Docker and AWS for this ML role.")
    panel = c.render_jd_panel(match, stale=True)
    assert_no_blank_lines(panel)
    assert "The description or your resume changed since this analysis" in panel
    assert f"{match.fit_score} / 100" not in panel  # ring shows the number directly
    assert f">{match.fit_score}</text>" in panel
    assert (
        f'<p class="jf-jd-title" role="heading" aria-level="3">{fit_label(match.fit_score)}</p>' in panel
    )
    assert "Skill evidence" in panel and "Wording similarity" in panel
    assert f"{len(match.matched_skills)} of {len(match.job_skills)} recognized skills" in panel
    assert "On your resume" in panel
    assert "In the description, not on your resume" in panel
    assert "PyTorch" in panel and "Docker" in panel and "AWS" in panel
    assert "Only add a missing skill to your resume if you can back it up" in panel


def test_render_jd_panel_without_recognized_job_skills_and_empty_resume():
    match = compute_match(build_profile(RESUME), "We are hiring a friendly retail sales associate for our weekend team.")
    panel = c.render_jd_panel(match)
    assert "No recognized technical skills were found in this description" in panel
    assert "Skill evidence" not in panel
    assert "Wording similarity" in panel
    assert "jf-stale-note" not in panel

    empty_resume_match = compute_match(build_profile(""), "Python, SQL, pandas, PyTorch, Docker and AWS.")
    panel2 = c.render_jd_panel(empty_resume_match)
    assert "No recognized technical skills were found on your resume." in panel2
    assert "None of the recognized skills in this description appear on your resume yet." in panel2


def test_render_jd_header_and_placeholder():
    header = c.render_jd_header()
    placeholder = c.render_jd_placeholder()
    assert (
        '<p class="jf-tab-title" role="heading" aria-level="2">Match your resume to a specific job '
        "description.</p>" in header
    )
    assert "What you will get" in placeholder
    assert "Nothing is sent anywhere" in placeholder
    assert_no_blank_lines(header)
    assert_no_blank_lines(placeholder)


def test_render_how_it_works_has_sources_limits_and_snapshot_facts():
    how = c.render_how_it_works(sample_outcome())
    assert_no_blank_lines(how)
    for spec in SOURCE_SPECS:
        assert c.esc(spec.key) in how
    assert "Not an ATS" not in how
    assert "not an ATS score" in how
    assert "India internships are under-represented" in how
    assert "Search this role on other boards" in how
    assert "never requests those sites" in how
    assert "SmartRecruiters, Workable" in how
    assert "scripts/refresh_snapshot.py --skip-rate-limited" in how
    assert "Snapshot built 29 Dec 2026, 19:18 UTC with 2 unique jobs" in how
    assert "Strong" in how and "75–100" in how and "55–74" in how and "35–54" in how and "0–34" in how
    assert "never sent to job boards" in how
    empty = c.render_how_it_works(SearchOutcome())
    assert "Snapshot built not built yet" in empty


# --------------------------------------------------------------------------------------
# Keyed sources: attribution label and statuses
# --------------------------------------------------------------------------------------


def test_render_job_card_shows_linked_attribution_label_when_present():
    rj = ranked_job(
        source="Adzuna · India",
        url="https://www.adzuna.in/land/ad/123",
        attribution_label="Adzuna",
        attribution_url="https://www.adzuna.in/",
    )
    card = c.render_job_card(rj, has_resume=True)
    assert_no_blank_lines(card)
    assert '<a class="jf-attribution" href="https://www.adzuna.in/"' in card
    assert 'target="_blank" rel="noopener noreferrer"' in card
    assert ">Adzuna</a>" in card
    assert card.count("jf-attribution") == 1
    # The label sits in the footer meta block next to the source name.
    foot = card[card.index('class="jf-foot"') :]
    assert 'class="jf-source"' in foot and 'class="jf-attribution"' in foot


def test_render_job_card_attribution_requires_safe_url_and_label():
    no_url = ranked_job(attribution_label="Adzuna", attribution_url="")
    assert "jf-attribution" not in c.render_job_card(no_url, has_resume=False)

    bad_url = ranked_job(attribution_label="Adzuna", attribution_url="javascript:alert(1)")
    assert "jf-attribution" not in c.render_job_card(bad_url, has_resume=False)
    assert "javascript:" not in c.render_job_card(bad_url, has_resume=False)

    no_label = ranked_job(attribution_label="", attribution_url="https://www.adzuna.in/")
    assert "jf-attribution" not in c.render_job_card(no_label, has_resume=False)

    escaped = ranked_job(
        attribution_label='<b>Adzuna</b>', attribution_url="https://www.adzuna.in/"
    )
    html = c.render_job_card(escaped, has_resume=False)
    assert "&lt;b&gt;Adzuna&lt;/b&gt;" in html
    assert "<b>Adzuna</b>" not in html

    plain = ranked_job()
    assert "jf-attribution" not in c.render_job_card(plain, has_resume=False)


def test_keyed_source_statuses_render_in_panel_summary_and_result_bar():
    statuses = [
        SourceStatus("Adzuna · India", "India job boards (optional keys)", STATUS_NOT_CONFIGURED, 0, note="Set ADZUNA_APP_ID and ADZUNA_APP_KEY in .env to enable this optional source."),
        SourceStatus("Jooble · India", "India job boards (optional keys)", STATUS_LIVE_ONLY, 0, note="Optional keyed source — fetched only when you press “Find live jobs now”."),
        SourceStatus("Test Skipped", "India job boards (optional keys)", STATUS_SKIPPED, 0, note="No role keywords in the current filters — add a role to search this source."),
    ]
    outcome = SearchOutcome(
        jobs=[],
        statuses=statuses,
        fetched_at="2026-12-29T19:18:31Z",
        live=False,
        notes=[],
    )
    summary = c.source_summary(outcome)
    assert summary == "3 sources · 0 live · 0 cached · 0 failed · 1 not configured · 1 skipped · 1 live only"
    assert c.source_summary(outcome, include_total=False).startswith("0 live")
    assert (
        c.source_summary(SearchOutcome(statuses=[SourceStatus("X", GLOBAL_GROUP, STATUS_LIVE, 1)]))
        == "1 sources · 1 live · 0 cached · 0 failed"
    )

    panel = c.render_source_panel(outcome)
    assert_no_blank_lines(panel)
    assert summary in panel
    assert "India job boards (optional keys)" in panel
    assert "Keys missing" in panel and "Live only" in panel and "No keywords" in panel
    assert "0/3 live · 0 jobs" in panel
    assert "jf-status--unavailable" in panel and "jf-status--keyed" in panel
    assert "ADZUNA_APP_ID and ADZUNA_APP_KEY" in panel

    bar = c.render_result_bar(matched_count=0, outcome=outcome, has_resume=False)
    assert_no_blank_lines(bar)
    assert "1 not configured" in bar
    assert "1 skipped" in bar
    assert "1 live only" in bar
    assert "jf-pill--muted" in bar and "jf-pill--keyed" in bar
    assert "failed" not in bar
    assert "Refreshed" not in bar and "Cached snapshot" in bar


def test_render_how_it_works_mentions_optional_keyed_sources():
    html = c.render_how_it_works(sample_outcome(live=False))
    assert f"{len(SOURCE_SPECS)} public sources" in html
    assert "Adzuna India and Jooble India" in html
    assert "ADZUNA_APP_ID" in html and "ADZUNA_APP_KEY" in html and "JOOBLE_API_KEY" in html
    assert "never stored in the snapshot" in html
    assert "100 requests/day" in html
    assert "local quota guard" in html
    assert "JOOBLE_DAILY_LIMIT" in html and "2,400/month" in html
    assert "Adzuna cards carry the linked" in html
