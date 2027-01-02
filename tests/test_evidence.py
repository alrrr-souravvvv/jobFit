from dataclasses import replace

import pytest

from jobfit.evidence import age, candidate, public_requirements, region, requirements
from jobfit.models import Job
from jobfit.ranking import assess, bm25, pair, priority, semantic
from jobfit.sources import dedupe_jobs
from jobfit.storage import load_snapshot


@pytest.mark.parametrize(
    "body,expected",
    [
        ("0–2 years of experience", 0),
        ("At least five years of experience", 5),
        ("Experience: 2+ years", 2),
        ("3 years ago", None),
        ("Graduating in 2026", None),
        ("Fresh graduates welcome", 0),
        ("5 years experience preferred", None),
    ],
)
def test_years(body, expected):
    assert requirements("", body).low == expected


def test_or():
    q = requirements("", "Required: Python or Java and SQL. Preferred: Docker")
    assert len(q.required) == 2 and q.preferred == (("Docker",),)
    r = pair(
        "Python SQL",
        "",
        "Required: Python or Java and SQL. Preferred: Docker",
        {"Python", "SQL"},
    )
    assert not r.missing and r.preferred_gaps == ["Docker"]


def test_dates():
    ev, y = candidate(
        "Experience\nJan 2020 - Dec 2020 Python\nJul 2020 - Jun 2021 Java\nEducation\n2016 - 2019"
    )
    assert y == 1.5 and ev["Python"][0][0] == "Experience"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Python",
        "Python SQL Docker",
        "Mandatory: Python and Java",
        "C++ C# Python",
        "SQL " * 200,
    ],
)
def test_stable(text):
    args = ("Python SQL", "", text, ["Python"])
    r = pair(*args)
    pair("other", "other", "Java", [])
    assert r == pair(*args, public=True)
    assert 0 <= r.score <= 100
    if not text:
        assert r.confidence == "Insufficient"


def test_restrictions():
    j = Job(
        "1",
        "src",
        "Engineer",
        "org",
        "Remote",
        "US only",
        "https://example.com/?id=1",
        worldwide=True,
    )
    assert region(j) == "Restricted" and age(j) is None
    assert (
        len(dedupe_jobs([j, replace(j, id="2", url="https://example.com/?id=2")])) == 2
    )


def test_robust():
    q = requirements("", "Python")
    assert assess(q, [], 0, float("nan"), float("inf")).score == 0
    assert bm25("C++", ["Java", "C++"])[1] > 0
    assert priority(pair("Python", "", "Python", ["Python"])) > priority(
        pair("Python", "", "Python 5 years experience", ["Python"], 0)
    )


def test_model_absent(monkeypatch):
    monkeypatch.delenv("JOBFIT_MODEL_DIR", raising=False)
    with pytest.raises(ValueError):
        semantic("query", ["job"])


def test_bundled():
    for j in load_snapshot().jobs[::200]:
        assert public_requirements(j.title, j.description) == requirements(
            j.title, j.description
        )


def test_app():
    from streamlit.testing.v1 import AppTest

    a = AppTest.from_file("app.py", default_timeout=60).run()
    assert not a.exception
    a.radio(key="mode").set_value("Evidence v2").run()
    a.text_area(key="resume_paste_input").input(
        "Projects\nBuilt a Python and SQL service in Docker for backend software engineering."
    ).run()
    a.button(key="use_pasted_resume").click().run()
    assert not a.exception
    next(x for x in a.button if x.label == "Save job").click().run()
    assert len(a.session_state["records"]) == 1
    next(x for x in a.button if x.label == "Clear all saved jobs").click().run()
    assert not a.session_state["records"]
    a.radio(key="mode").set_value("Classic").run()
    assert not a.exception
    next(x for x in a.button if "Remove resume" in x.label).click().run()
    assert not a.session_state["resume_text"]


def test_extra_boards():
    from jobfit.extra_boards import merged, refresh
    from jobfit.models import SourceResult

    j = Job("1", "A", "Intern", "org", "India", "SQL", "https://example.com/1")
    data, notes = refresh(
        {"A": [j]},
        lambda specs: [
            SourceResult("A", ok=False),
            SourceResult("B", ok=True, jobs=[j]),
        ],
    )
    assert "cached" in notes[0] and merged([], data) == [j]


def test_conflicting_requirements():
    assert requirements("Senior Engineer", "0–1 years of experience").level == "unknown"
    assert not requirements("", "About us\nWe use Java\nRequirements:\nSQL").mentioned


def test_tracker_import():
    import json
    from jobfit.workspace import read_records

    data = {
        "0" * 20: {
            "title": "ML Intern",
            "status": "Saved",
            "url": "https://example.com/1",
        }
    }
    assert read_records(json.dumps(data)) == data
    with pytest.raises(ValueError):
        read_records("[]")
