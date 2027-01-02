"""JobFit — Streamlit entry point.

Run locally:
    .venv/bin/streamlit run app.py
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import streamlit as st

from jobfit import components as ui, workspace, extra_boards
from jobfit.filters import EXPERIENCE_LABELS, EXPERIENCE_LEVELS, SearchFilters
from jobfit.matcher import MatchResult, order_skills_by_weight
from jobfit.models import RankedJob, Snapshot
from jobfit.resume import (
    MAX_RESUME_BYTES,
    ResumeError,
    extract_resume_text,
    normalize_resume_text,
)
from jobfit.service import SearchOutcome, initial_outcome, refresh_from_live
from jobfit.skills import extract_skills
from jobfit.sources import SOURCE_SPECS, build_fetch_context, source_configured
from jobfit.storage import load_snapshot
from jobfit.ui import (
    DEFAULT_EXPERIENCE_LEVEL,
    DEFAULT_INCLUDE_WORLDWIDE,
    DEFAULT_LOCATION,
    DEFAULT_REMOTE_ONLY,
    DEFAULT_ROLE_QUERIES_TEXT,
    FILTER_DEFAULTS,
    JD_MAX_CHARS,
    PAGE_SIZE,
    analyze_jd,
    build_board_links,
    build_filters,
    has_active_resume,
    jd_signature,
    location_toggle_enabled,
    paginate,
    rank_or_browse,
)

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
TAB_FIND = "Find jobs"
TAB_JD = "Match JD"
TAB_HOW = "Guide"
KEYLESS_LIVE_SOURCES = sum(
    1 for spec in SOURCE_SPECS if not spec.rate_limited and not spec.requires_key
)
KEYED_SOURCES = sum(1 for spec in SOURCE_SPECS if spec.requires_key)


def _live_source_count(role_queries: List[str] = ()) -> Tuple[int, int]:
    """Return (sources a live refresh will call now, keyed sources ready to use)."""
    if not role_queries:
        return KEYLESS_LIVE_SOURCES, 0
    keyed_ready = sum(
        1 for spec in SOURCE_SPECS if spec.requires_key and source_configured(spec)
    )
    return KEYLESS_LIVE_SOURCES + keyed_ready, keyed_ready


# --------------------------------------------------------------------------------------
# Cached resources and session state
# --------------------------------------------------------------------------------------


@st.cache_resource(show_spinner=False)
def _snapshot() -> Snapshot:
    """Load the snapshot from disk once per server process."""
    return load_snapshot()


def _bootstrap() -> Tuple[Snapshot, SearchOutcome]:
    """Return the cached snapshot with a fresh initial outcome.

    The outcome is recomputed so editing ``.env`` (adding or removing keys)
    shows up on the next page load without restarting the server.
    """
    snapshot = _snapshot()
    return snapshot, initial_outcome(snapshot)


def _stylesheet() -> str:
    try:
        return (ASSETS_DIR / "style.css").read_text(encoding="utf-8")
    except OSError:
        return ""


def _init_state() -> None:
    defaults: Dict[str, Any] = {
        "role_queries": DEFAULT_ROLE_QUERIES_TEXT,
        "location": DEFAULT_LOCATION,
        "experience_level": DEFAULT_EXPERIENCE_LEVEL,
        "remote_only": DEFAULT_REMOTE_ONLY,
        "include_worldwide": DEFAULT_INCLUDE_WORLDWIDE,
        "resume_text": "",
        "resume_label": "",
        "resume_error": "",
        "processed_file_id": None,
        "uploader_nonce": 0,
        "resume_paste_input": "",
        "jd_input": "",
        "jd_result": None,
        "jd_signature": "",
        "jd_error": "",
        "visible_jobs": PAGE_SIZE,
        "page_signature": "",
        "rank_cache": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    if "outcome" not in st.session_state:
        _, outcome = _bootstrap()
        st.session_state["outcome"] = outcome


def _reset_filters() -> None:
    for key, value in FILTER_DEFAULTS.items():
        st.session_state[key] = value
    st.session_state["visible_jobs"] = PAGE_SIZE
    st.session_state["page_signature"] = ""


def _clear_resume() -> None:
    for key in list(st.session_state):
        if key.startswith("prof_") or key == "rank_cache":
            del st.session_state[key]
    st.session_state["resume_text"] = ""
    st.session_state["resume_label"] = ""
    st.session_state["resume_error"] = ""
    st.session_state["processed_file_id"] = None
    st.session_state["uploader_nonce"] = int(st.session_state.get("uploader_nonce", 0)) + 1
    st.session_state["resume_paste_input"] = ""
    st.session_state["jd_result"] = None
    st.session_state["jd_signature"] = ""
    st.session_state["jd_error"] = ""


# --------------------------------------------------------------------------------------
# Sidebar: resume and filters
# --------------------------------------------------------------------------------------


def _render_resume_panel() -> None:
    st.markdown(
        '<p class="jf-side-title"><span>01</span>Your resume</p>',
        unsafe_allow_html=True,
    )
    had_resume = has_active_resume(st.session_state.get("resume_text", ""))

    uploader_key = f"resume_upload_{st.session_state['uploader_nonce']}"
    uploaded = st.file_uploader(
        "Upload resume",
        type=["pdf", "docx", "txt", "md"],
        key=uploader_key,
        help=(
            "PDF, DOCX, TXT, or MD, up to 5 MB. The file is read in memory by this app "
            "and never sent to a job board or saved to disk."
        ),
    )
    if uploaded is not None:
        file_id = getattr(uploaded, "file_id", None) or f"{uploaded.name}:{uploaded.size}"
        if st.session_state.get("processed_file_id") != file_id:
            st.session_state["processed_file_id"] = file_id
            try:
                size = int(getattr(uploaded, "size", 0) or 0)
                if size > MAX_RESUME_BYTES:
                    raise ResumeError(
                        "That file is larger than 5 MB. Upload a smaller file or paste the text instead."
                    )
                text = extract_resume_text(uploaded.name, uploaded.getvalue())
            except ResumeError as exc:
                kept = " Your previous resume is still active." if had_resume else ""
                st.session_state["resume_error"] = f"{exc}{kept}"
            else:
                st.session_state["resume_text"] = text
                st.session_state["resume_label"] = uploaded.name
                st.session_state["resume_error"] = ""
                st.session_state["resume_paste_input"] = ""
                st.session_state["jd_error"] = ""

    with st.expander("Or paste resume text", expanded=False):
        st.text_area(
            "Resume text",
            key="resume_paste_input",
            height=180,
            label_visibility="collapsed",
            placeholder="Paste your full resume — skills, projects, internships, education.",
        )
        if st.button("Use pasted text", key="use_pasted_resume", width="stretch"):
            try:
                pasted = normalize_resume_text(st.session_state.get("resume_paste_input", ""))
            except ResumeError as exc:
                kept = " Your previous resume is still active." if had_resume else ""
                st.session_state["resume_error"] = f"{exc}{kept}"
            else:
                st.session_state["resume_text"] = pasted
                st.session_state["resume_label"] = "Pasted resume"
                st.session_state["resume_error"] = ""
                st.session_state["jd_error"] = ""
                # Clear any uploaded file so the sidebar shows one active source.
                st.session_state["processed_file_id"] = None
                st.session_state["uploader_nonce"] = int(st.session_state.get("uploader_nonce", 0)) + 1
                st.rerun()

    error = st.session_state.get("resume_error", "")
    if error:
        st.error(error)

    resume_text = st.session_state.get("resume_text", "")
    if has_active_resume(resume_text):
        skills = order_skills_by_weight(extract_skills(resume_text))
        st.markdown(
            ui.render_sidebar_resume(
                st.session_state.get("resume_label") or "Resume",
                resume_text,
                skills,
            ),
            unsafe_allow_html=True,
        )
        st.button(
            "Remove resume",
            key="remove_resume",
            on_click=_clear_resume,
            width="stretch",
            help="Clears the active resume, pasted text, and any saved JD analysis from this session.",
        )


def _render_filters_panel() -> SearchFilters:
    st.markdown(
        '<p class="jf-side-title"><span>02</span>Search filters</p>',
        unsafe_allow_html=True,
    )
    st.text_input(
        "Role keywords",
        key="role_queries",
        placeholder="Machine Learning, Data Analyst…",
        help=(
            "Comma-separated, up to four. A job matches when it contains any one of these role "
            "keywords (common synonyms like ML ↔ machine learning are understood). Leave empty "
            "to see every role."
        ),
    )
    st.text_input(
        "Location",
        key="location",
        placeholder="India, Bengaluru, Remote…",
        help=(
            "Country, city, or “Remote”. Indian cities and states are recognised, including older "
            "spellings such as Bangalore and Bombay. Leave empty for anywhere."
        ),
    )
    st.selectbox(
        "Experience level",
        options=list(EXPERIENCE_LEVELS),
        format_func=lambda value: EXPERIENCE_LABELS.get(value, value),
        key="experience_level",
        help=(
            "Inferred from the job title only. Intern, junior, graduate, and trainee count as "
            "entry; senior, staff, lead, manager, and architect count as senior; the rest are "
            "mid-level."
        ),
    )
    st.toggle("Remote only", key="remote_only", width="stretch")
    st.toggle(
        "Include worldwide remote roles",
        key="include_worldwide",
        width="stretch",
        disabled=not location_toggle_enabled(st.session_state.get("location", "")),
    )
    st.markdown(
        '<p class="jf-side-note">“Remote only” keeps roles the source marks remote. “Worldwide '
        "remote” adds roles open anywhere when you filter by a country or city; it has no effect "
        "for an empty, Remote, or Worldwide location.</p>",
        unsafe_allow_html=True,
    )
    st.button(
        "Reset filters",
        key="reset_filters",
        on_click=_reset_filters,
        width="stretch",
    )
    return build_filters(
        st.session_state.get("role_queries", ""),
        st.session_state.get("location", ""),
        st.session_state.get("experience_level", DEFAULT_EXPERIENCE_LEVEL),
        bool(st.session_state.get("remote_only", DEFAULT_REMOTE_ONLY)),
        bool(st.session_state.get("include_worldwide", DEFAULT_INCLUDE_WORLDWIDE)),
    )


# --------------------------------------------------------------------------------------
# Ranking cache
# --------------------------------------------------------------------------------------


def _ranked_jobs(
    outcome: SearchOutcome,
    resume_text: str,
    filters: SearchFilters,
) -> List[RankedJob]:
    signature = ui.result_signature(resume_text, filters, outcome)
    cache = st.session_state.get("rank_cache")
    if isinstance(cache, dict) and cache.get("signature") == signature:
        return cache["items"]
    items = rank_or_browse(resume_text, outcome.jobs, filters)
    st.session_state["rank_cache"] = {"signature": signature, "items": items}
    return items


# --------------------------------------------------------------------------------------
# Tab 1: Find jobs
# --------------------------------------------------------------------------------------


def _render_find_tab(outcome: SearchOutcome, filters: SearchFilters, _active_profile=None) -> None:
    resume_text = st.session_state.get("resume_text", "")
    has_resume = has_active_resume(resume_text)

    summary_col, action_col = st.columns([3.4, 1.2], vertical_alignment="center", gap="medium")
    with summary_col:
        st.markdown(
            '<p class="jf-toolbar-summary"><span class="jf-toolbar-label">Active filters</span>'
            f"{ui.esc(ui.describe_filters(filters))}</p>",
            unsafe_allow_html=True,
        )
    keyed_configured = sum(
        1 for spec in SOURCE_SPECS if spec.requires_key and source_configured(spec)
    )
    live_count, keyed_ready = _live_source_count(filters.role_queries)
    estimate = "10–20 seconds" if keyed_ready else "10 seconds"
    if not filters.role_queries and keyed_configured:
        keyed_note = (
            " Keyed sources need at least one role keyword — add a role under Search filters to "
            "include them."
        )
    elif keyed_ready == KEYED_SOURCES and KEYED_SOURCES:
        keyed_note = f" Keyed sources enabled: {keyed_ready} of {KEYED_SOURCES}."
    elif keyed_configured:
        keyed_note = (
            f" {keyed_configured} of {KEYED_SOURCES} optional keyed sources are enabled — add the "
            "missing keys to .env to enable the rest."
        )
    else:
        keyed_note = (
            " Adzuna India and Jooble India are optional keyed sources — add keys to .env to enable them."
        )
    with action_col:
        refresh_clicked = st.button(
            "Find live jobs now",
            key="refresh_live",
            type="primary",
            width="stretch",
            help=(
                f"Fetch the {live_count} live sources (usually about {estimate}). Remotive is "
                "served from the cached snapshot to respect its limit of about 4 requests per day. "
                "If a source fails, its cached jobs are kept. Keyed requests are counted locally and "
                "blocked before the free-plan limits (Jooble 100/day; Adzuna 200/day by default)." + keyed_note
            ),
        )

    if refresh_clicked:
        snapshot, _ = _bootstrap()
        context = build_fetch_context(filters.role_queries, filters.location)
        with st.spinner(f"Fetching {live_count} live job sources — usually about {estimate}…"):
            fresh = refresh_from_live(snapshot, context=context)
        st.session_state["outcome"] = fresh
        st.rerun()

    if not outcome.jobs:
        st.markdown(
            ui.render_callout(
                "No jobs are loaded yet. Press “Find live jobs now” to fetch the public sources, or "
                "run “.venv/bin/python scripts/refresh_snapshot.py” to build data/jobs_snapshot.json.",
                "info",
                title="The job pool is empty",
            ),
            unsafe_allow_html=True,
        )
        return

    if st.session_state.get("mode") == "Evidence v2":
        with st.expander("Source status"):
            st.markdown(ui.render_source_panel(outcome), unsafe_allow_html=True)
        with st.expander("Additional India boards · optional"):
            st.caption("The header covers the original pool. These seven boards are added to Evidence search for this session only. No resume data is sent.")
            st.text(" · ".join(spec.company for spec in extra_boards.BOARDS))
            if st.button("Load additional roles") :
                with st.spinner("Checking public boards…"):
                    extra, notes = extra_boards.refresh(st.session_state.get("extra_jobs", {}))
                    st.session_state.update(extra_jobs=extra, extra_notes=notes)
                st.rerun()
            for note in st.session_state.get("extra_notes", []):
                st.text(note)
            if st.session_state.get("extra_jobs") and st.button("Remove extra boards"):
                st.session_state.update(extra_jobs={}, extra_notes=[])
                st.rerun()
        pool = extra_boards.merged(outcome.jobs, st.session_state.get("extra_jobs"))
        workspace.quality(pool)
        workspace.search(pool, filters, resume_text, _active_profile)
        return

    signature = ui.result_signature(resume_text, filters, outcome)
    if st.session_state.get("page_signature") != signature:
        st.session_state["page_signature"] = signature
        st.session_state["visible_jobs"] = PAGE_SIZE
    ranked = _ranked_jobs(outcome, resume_text, filters)
    visible_items, remaining = paginate(ranked, st.session_state.get("visible_jobs", PAGE_SIZE))

    st.markdown(
        ui.render_result_bar(matched_count=len(ranked), outcome=outcome, has_resume=has_resume),
        unsafe_allow_html=True,
    )
    notes_html = ui.render_notes(outcome)
    if notes_html:
        st.markdown(notes_html, unsafe_allow_html=True)

    board_links_html = ui.render_board_links(build_board_links(filters))
    if board_links_html:
        st.markdown(board_links_html, unsafe_allow_html=True)

    expander_label = f"Source status · {ui.source_summary(outcome)}"
    with st.expander(expander_label, expanded=False):
        st.markdown(ui.render_source_panel(outcome), unsafe_allow_html=True)

    if not ranked:
        suggestions = ui.empty_suggestions(outcome.jobs, filters)
        st.markdown(ui.render_empty_results(filters, suggestions), unsafe_allow_html=True)
        return

    st.markdown(ui.render_job_list(visible_items, has_resume=has_resume), unsafe_allow_html=True)

    if remaining > 0:
        step = min(PAGE_SIZE, remaining)
        if st.button(
            f"Show {step} more {'job' if step == 1 else 'jobs'} ({remaining:,} remaining)",
            key="show_more_jobs",
            width="stretch",
        ):
            st.session_state["visible_jobs"] = len(visible_items) + PAGE_SIZE
            st.rerun()

    total = len(ranked)
    noun = "role" if total == 1 else "roles"
    if has_resume:
        foot = (
            f"Showing {len(visible_items):,} of {total:,} matching {noun} · ranked by fit score "
            "(65% skill evidence + 35% wording), then skill coverage, wording similarity, newest "
            "posting, and title."
        )
    else:
        foot = (
            f"Showing {len(visible_items):,} of {total:,} matching {noun} · newest postings first. "
            "Add your resume in the sidebar to rank them by fit."
        )
    st.markdown(
        f'<p class="jf-list-foot">{foot}</p>'
        '<p class="jf-coverage-note"><strong>Coverage note:</strong> this pool comes from public '
        "ATS career boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workable), remote-first "
        "job boards, and — only when API keys are configured — the optional Adzuna India and "
        "Jooble India feeds. India board roles skew mid-level and senior, and internships are "
        "sparse here — use the “Search this role on other boards” links above to check LinkedIn, "
        "Naukri, Indeed, Internshala, Unstop, foundit, and Google Jobs yourself. Every apply link "
        "opens the original posting.</p>",
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------------------
# Tab 2: Match a pasted job description
# --------------------------------------------------------------------------------------


def _render_jd_tab(resume_text: str) -> None:
    st.markdown(ui.render_jd_header(), unsafe_allow_html=True)
    has_resume = has_active_resume(resume_text)

    form_col, result_col = st.columns([1, 1.12], gap="large")
    with form_col:
        jd_text = st.text_area(
            "Job description",
            key="jd_input",
            height=280,
            max_chars=JD_MAX_CHARS,
            placeholder=(
                "Paste the full job description — responsibilities, requirements, and nice-to-haves."
            ),
        )
        analyze_clicked = st.button(
            "Analyze this job description",
            key="analyze_jd",
            type="primary",
            width="stretch",
            disabled=not has_resume,
            help="Compares this description with your active resume. Nothing is sent anywhere.",
        )
        if analyze_clicked:
            match, error = analyze_jd(resume_text, jd_text)
            if error:
                st.session_state["jd_error"] = error
                st.session_state["jd_result"] = None
                st.session_state["jd_signature"] = ""
            else:
                st.session_state["jd_result"] = match
                st.session_state["jd_signature"] = jd_signature(resume_text, jd_text)
                st.session_state["jd_error"] = ""

        if not has_resume:
            st.markdown(
                '<p class="jf-jd-note">Add your resume in the sidebar first — JobFit needs both '
                "texts to compare.</p>",
                unsafe_allow_html=True,
            )
        elif st.session_state.get("jd_error"):
            st.markdown(
                ui.render_callout(st.session_state["jd_error"], "warn", role="alert"),
                unsafe_allow_html=True,
            )

    with result_col:
        result: MatchResult = st.session_state.get("jd_result")
        if result is None:
            st.markdown(ui.render_jd_placeholder(), unsafe_allow_html=True)
        else:
            current_jd = st.session_state.get("jd_input", "")
            stale = st.session_state.get("jd_signature", "") != jd_signature(resume_text, current_jd)
            st.markdown(ui.render_jd_panel(result, stale=stale), unsafe_allow_html=True)


# --------------------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------------------


def main() -> None:
    st.set_page_config(
        page_title="JobFit — resume to open roles",
        page_icon=":material/track_changes:",
        layout="wide",
        initial_sidebar_state="auto",
    )
    css = _stylesheet()
    if css:
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    _init_state()
    outcome: SearchOutcome = st.session_state["outcome"]

    mode = st.radio("Search method", ["Classic", "Evidence v2"], horizontal=True, key="mode")
    with st.sidebar:
        st.markdown(
            '<div class="jf-brand"><span class="jf-brand-mark" aria-hidden="true">J</span>'
            '<div><p class="jf-brand-name">JobFit</p>'
            '<p class="jf-brand-tag">Resume-to-role fit</p></div></div>',
            unsafe_allow_html=True,
        )
        _render_resume_panel()
        filters = _render_filters_panel()
        st.markdown(
            '<p class="jf-side-foot">Local app · no account · no auto-apply. '
            "Your resume stays in this session.</p>",
            unsafe_allow_html=True,
        )

    st.markdown(ui.render_hero(outcome), unsafe_allow_html=True)
    text = st.session_state.get("resume_text", "")
    active = workspace.profile(text) if text and mode == "Evidence v2" else None
    tab_find, tab_jd, tab_how, tracker = st.tabs([TAB_FIND, TAB_JD, TAB_HOW, "Saved jobs"])
    with tracker:
        workspace.board(extra_boards.merged(outcome.jobs, st.session_state.get("extra_jobs")))
    with tab_find:
        _render_find_tab(outcome, filters, active)
    with tab_jd:
        if mode == "Classic":
            _render_jd_tab(text)
        else:
            workspace.pasted(text, active)
    with tab_how:
        st.info("Evidence v2 uses section cues, minimum years and stable vocabulary overlap. Review profile to correct estimated years. Limited evidence means fewer than three skill groups. The scoring formula below applies to Classic.")
        st.markdown(ui.render_how_it_works(outcome), unsafe_allow_html=True)
    st.markdown(ui.render_footer(), unsafe_allow_html=True)


if __name__ == "__main__":
    main()
