"""Experimental search and session-only application workspace."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import replace

import streamlit as st

from .evidence import (
    age,
    candidate,
    early_signal,
    public_requirements,
    region,
    requirements,
)
from .filters import filter_jobs
from .ranking import applied_skills, pair, priority, semantic_scores
from .skills import SKILL_PATTERNS
from .sources import clean_url


def ident(j):
    return hashlib.sha256(repr((j.source, j.id, j.url)).encode()).hexdigest()[:20]


def profile(text):
    ev, yrs = candidate(text)
    suffix = hashlib.sha256(text.encode()).hexdigest()[:12]
    with st.sidebar.expander("Review profile", expanded=False):
        st.caption(
            "Edits affect Evidence search only. Employment estimates include internships and count overlapping months once."
        )
        chosen = st.multiselect(
            "Skills", list(SKILL_PATTERNS), default=list(ev), key="prof_skills" + suffix
        )
        years = st.number_input(
            "Years of experience",
            min_value=0.0,
            max_value=100.0,
            value=yrs,
            step=0.5,
            placeholder="Unknown",
            key="prof_years" + suffix,
        )
        for s in chosen:
            if s in ev:
                sec, line = ev[s][0]
                st.text(f"{s} · {sec}\n{line}")
            else:
                st.text(s + " · Added manually")
    return chosen, years, applied_skills(ev)


def detail(r, q):
    if r.conflict:
        st.warning("Your entered experience falls below the detected minimum.")
    st.text("Skills found in both · " + (", ".join(r.matched) or "None detected"))
    if r.missing:
        st.text("Required gaps · " + ", ".join(r.missing))
    if r.preferred_gaps:
        st.text("Preferred gaps · " + ", ".join(r.preferred_gaps))
    if q.education:
        st.text("Check education criteria · " + ", ".join(q.education))
    if q.preferred_years:
        st.text("Preferred experience · " + ", ".join(q.preferred_years))
    st.caption(
        "Weighted mean of available signals. Unknown requirements are omitted. These are estimates, not hiring probabilities."
    )
    st.table(
        [dict(Signal=k, Value=f"{x:.1%}", Weight=w) for k, (x, w) in r.parts.items()]
    )


statuses = [
    "Saved",
    "Planning to apply",
    "Applied",
    "Interview",
    "Offer",
    "Rejected",
    "Archived",
]


def read_records(raw):
    items = json.loads(raw)
    if not isinstance(items, dict) or len(items) > 500:
        raise ValueError
    for key, d in items.items():
        if (
            not re.fullmatch("[a-f0-9]{20}", key)
            or not isinstance(d, dict)
            or not all(isinstance(v, str) for v in d.values())
        ):
            raise ValueError
        if (
            not d.get("title")
            or d.get("status") not in statuses
            or not clean_url(d.get("url"))
        ):
            raise ValueError
        if d.get("credit") and not clean_url(d.get("credit_url")):
            raise ValueError
    return items


def board(jobs):
    records = st.session_state.setdefault("records", {})
    live = {ident(j) for j in jobs}
    st.subheader("Application tracker")
    st.caption(
        "Session only. Export a copy before leaving. No resume text is exported."
    )
    with st.expander("Restore an exported tracker"):
        upload = st.file_uploader("Tracker JSON", type=["json"], key="tracker_upload")
        if upload and st.button("Import missing records"):
            try:
                incoming = read_records(upload.getvalue())
            except (ValueError, TypeError, RecursionError):
                st.error(
                    "Choose a JobFit tracker export with valid links and statuses."
                )
            else:
                for k, v in incoming.items():
                    records.setdefault(k, v)
                st.success("Restored saved jobs without replacing current notes.")
    if not records:
        st.info("Save a job from Evidence search to track it here.")
        return
    for key, d in list(records.items()):
        with st.expander(d["title"]):
            if key not in live:
                st.warning("Missing from this pool. Check the original listing.")
            if d["url"]:
                st.link_button("Open listing", d["url"])
            if d.get("credit"):
                st.link_button(d["credit"], d["credit_url"])
            d["status"] = st.selectbox(
                "Status",
                statuses,
                index=statuses.index(d["status"]),
                key="status" + key,
            )
            d["date"] = st.text_input(
                "Date (YYYY-MM-DD)", value=d.get("date", ""), key="date" + key
            )
            d["note"] = st.text_area("Notes", value=d.get("note", ""), key="note" + key)
            if st.button("Remove", key="remove" + key):
                del records[key]
                st.rerun()
    st.download_button(
        "Export tracker",
        json.dumps(records, indent=2),
        "applications.json",
        "application/json",
    )
    if st.button("Clear all saved jobs"):
        records.clear()
        st.rerun()


def quality(jobs):
    with st.expander("Source quality · current pool"):
        if st.checkbox("Calculate source breakdown"):
            rows = defaultdict(Counter)
            for j in jobs:
                row = rows[j.source]
                row["Jobs"] += 1
                row[public_requirements(j.title, j.description).level] += 1
                row["Undated"] += age(j) is None
                row["Over 30 days"] += (age(j) or 0) > 30
            st.dataframe([{"Source": s, **c} for s, c in rows.items()], hide_index=True)


def search(jobs, filters, text, profile_data):
    st.caption(
        "Evidence v2 · Check explicit requirements first. Unknown levels are included in the default search. Select All experience levels to browse every level."
    )
    with st.expander("Refine evidence search"):
        cols = st.columns(2)
        early = cols[0].multiselect(
            "Early-career signals",
            ["Explicit zero minimum", "Entry title only", "One year minimum"],
            help="Narrows the current sidebar filters. A title alone does not establish eligibility.",
        )
        india = cols[0].checkbox("India or worldwide labels only")
        strict = cols[0].checkbox("Hide detected experience conflicts")
        must = cols[0].checkbox("Hide known required skill gaps")
        fresh = cols[1].selectbox(
            "Posted within (days)",
            [None, 7, 14, 30],
            format_func=lambda x: str(x or "Any"),
        )
        source = cols[1].multiselect("Sources", sorted({j.source for j in jobs}))
        company = cols[1].text_input("Company contains")
        saved = cols[1].checkbox("Saved only")
        hybrid = st.selectbox(
            "Semantic signal",
            ["Off", "Offline LSA", "Local transformer"],
            disabled=not text,
            key="semantic_option",
        )
    records = st.session_state.setdefault("records", {})
    feedback = st.session_state.setdefault("feedback", {})
    pool = []
    for j in filter_jobs(jobs, replace(filters, experience_level="any")):
        if source and j.source not in source:
            continue
        if company.lower() not in j.company.lower():
            continue
        if saved and ident(j) not in records:
            continue
        if fresh and (age(j) is None or age(j) > fresh):
            continue
        loc = region(j)
        if india and loc not in ("India", "Worldwide"):
            continue
        q = public_requirements(j.title, j.description)
        if early and early_signal(q) not in early:
            continue
        level = filters.experience_level
        if level == "entry_or_mid" and q.level == "senior":
            continue
        if level not in ("entry_or_mid", "any") and q.level != level:
            continue
        pool.append((j, q, loc))
    sims = [None] * len(pool)
    if hybrid != "Off" and text and pool:
        try:
            sims = semantic_scores(
                hybrid, text, [j.title + "\n" + j.description for j, _, _ in pool]
            )
        except Exception:
            st.warning("Local model unavailable. Using Evidence v2 without embeddings.")
        else:
            st.success("Local hybrid scoring active")
    rows = {}
    for (j, q, loc), sim in zip(pool, sims):
        r = (
            pair(text, j.title, j.description, *profile_data, semantic=sim, public=True)
            if text
            else None
        )
        if r and ((strict and r.conflict) or (must and r.missing)):
            continue
        rows[ident(j)] = (j, q, loc, r)
    order = sorted(rows, key=lambda k: rows[k][0].published_at, reverse=True)
    if text:
        order.sort(
            key=lambda k: (rows[k][2] != "Restricted", priority(rows[k][3])),
            reverse=True,
        )
    st.subheader(f"{len(order):,} matching roles")
    if not order:
        st.info(
            "Try widening the location or experience filters. Undated posts are excluded by date filters."
        )
        return
    if text:
        st.caption(
            "India restrictions, experience conflicts, insufficient evidence, required gaps and limited evidence affect order before the score. Confirm eligibility on the original listing."
        )
    chosen = st.multiselect(
        "Compare up to three roles",
        order,
        max_selections=3,
        format_func=lambda k: (
            rows[k][0].title
            + " · "
            + rows[k][0].company
            + " · "
            + rows[k][0].location
            + " · "
            + k[:5]
        ),
    )
    if chosen:
        st.dataframe(
            [
                dict(
                    Role=j.title,
                    Company=j.company,
                    Location=loc,
                    Level=q.level,
                    Experience=q.reason,
                    Fit=r.label() if r else "—",
                    Required_gaps=", ".join(r.missing) if r else "—",
                    Preferred_gaps=", ".join(r.preferred_gaps) if r else "—",
                    Posted=j.published_at,
                    Source=j.source,
                )
                for j, q, loc, r in (rows[k] for k in chosen)
            ],
            hide_index=True,
        )
    page = st.selectbox("Results page", range(1, (len(order) + 9) // 10 + 1))
    for k in order[(page - 1) * 10 : page * 10]:
        j, q, loc, r = rows[k]
        with st.container(border=True):
            st.subheader(j.title)
            st.text(f"{j.company}  ·  {j.display_location}  ·  {j.source}")
            st.caption(
                f"{q.level.title()} · {q.reason} | Region: {loc} | Posted: {j.published_at or 'unknown'} | Retrieved: {j.fetched_at[:10] or 'unknown'}"
            )
            if r:
                st.write(r.label())
                coverage = []
                for name, groups in (
                    ("Required", q.required),
                    ("Preferred", q.preferred),
                ):
                    if groups:
                        coverage.append(
                            f"{name} {round(r.parts[name][0] * len(groups))}/{len(groups)}"
                        )
                if coverage:
                    st.caption(" · ".join(coverage))
                if r.missing:
                    st.text("Required gaps · " + ", ".join(r.missing))
                if r.conflict:
                    st.warning("Below detected experience minimum")
            a, b, c = st.columns(3)
            url = clean_url(j.url)
            if url:
                a.link_button("View listing", url)
            if j.attribution_label and clean_url(j.attribution_url):
                a.link_button(j.attribution_label, clean_url(j.attribution_url))
            if b.button(
                "Unsave" if k in records else "Save job",
                key="save" + k,
                disabled=not url,
            ):
                if k in records:
                    del records[k]
                else:
                    records[k] = dict(
                        title=j.title + " · " + j.company,
                        url=url,
                        status="Saved",
                        credit=j.attribution_label,
                        credit_url=clean_url(j.attribution_url),
                    )
                st.rerun()
            opts = [
                "No feedback",
                "Relevant",
                "Not relevant",
                "Wrong level",
                "Wrong location",
                "Skill error",
                "Expired",
                "Duplicate",
            ]
            vote = c.selectbox(
                "Feedback",
                opts,
                index=opts.index(feedback.get(k, opts[0])),
                key="vote" + k,
                label_visibility="collapsed",
            )
            if vote != opts[0]:
                feedback[k] = vote
            else:
                feedback.pop(k, None)
            with st.expander("Evidence and original description"):
                if r:
                    detail(r, q)
                st.text(j.description or "Description unavailable.")
    if feedback:
        st.download_button(
            "Export feedback", json.dumps(feedback), "feedback.json", "application/json"
        )


def pasted(text, p):
    st.subheader("Check a description with Evidence v2")
    title = st.text_input("Job title (optional)")
    jd = st.text_area("Job description for Evidence v2", max_chars=20000, height=220)
    if not text:
        st.info("Add your resume in the sidebar.")
    elif jd.strip():
        mode = st.session_state.get("semantic_option", "Off")
        try:
            sim = semantic_scores(mode, text, [title + "\n" + jd])[0]
        except Exception:
            st.warning("Semantic model unavailable. Showing the base score.")
            sim = None
        r = pair(text, title, jd, *p, semantic=sim)
        st.write(r.label())
        detail(r, requirements(title, jd))
