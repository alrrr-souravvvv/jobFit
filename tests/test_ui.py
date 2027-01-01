from jobfit import ui
from jobfit.filters import SearchFilters
from jobfit.models import Job


def make_job(**overrides):
    base = dict(
        id="job-1",
        source="Greenhouse · Groww",
        title="Data Analyst",
        company="Groww",
        location="Bengaluru, India",
        description="SQL, Python, dashboards and machine learning.",
        url="https://example.com/jobs/1",
        tags=[],
        published_at="2026-12-20",
        remote=False,
        worldwide=False,
    )
    base.update(overrides)
    return Job(**base)


def test_default_filters_match_the_apps_opening_view():
    filters = ui.default_filters()
    assert filters.role_queries == [
        "Machine Learning",
        "Data Science",
        "Software Engineer",
        "Data Analyst",
    ]
    assert filters.location == "India"
    assert filters.experience_level == "entry_or_mid"
    assert filters.remote_only is False
    assert filters.include_worldwide_remote is True


def test_build_filters_parses_and_normalises_widget_values():
    filters = ui.build_filters(
        "  Machine Learning ; data science,\nmachine learning, , SWE ",
        "  Bengaluru,   India  ",
        "mid",
        remote_only=1,
        include_worldwide=0,
    )
    assert filters.role_queries == ["Machine Learning", "data science", "SWE"]
    assert filters.location == "Bengaluru, India"
    assert filters.experience_level == "mid"
    assert filters.remote_only is True
    assert filters.include_worldwide_remote is False

    empty = ui.build_filters("", "", "not-a-level", remote_only=False, include_worldwide=True)
    assert empty.role_queries == []
    assert empty.location == ""
    assert empty.experience_level == ui.DEFAULT_EXPERIENCE_LEVEL


def test_location_toggle_enabled_only_for_specific_places():
    for value in ("India", "Bengaluru", "Pune, India", "Berlin"):
        assert ui.location_toggle_enabled(value) is True
    for value in ("", "   ", "Remote", "remote only", "Work from home", "Worldwide", "Anywhere", "Global"):
        assert ui.location_toggle_enabled(value) is False


def test_browse_jobs_without_resume_filters_and_sorts_newest_first():
    jobs = [
        make_job(id="a", title="Zeta Analyst", published_at="2026-12-01"),
        make_job(id="b", title="Alpha Analyst", published_at="2026-12-20"),
        make_job(id="c", title="Alpha Analyst", published_at="2026-12-20"),
        make_job(id="d", title="Senior Data Scientist", published_at="2026-12-25"),
        make_job(id="e", title="Remote ML Engineer", location="Remote", remote=True, worldwide=True, published_at="2026-12-10"),
    ]
    filters = SearchFilters(location="India", experience_level="entry_or_mid", role_queries=["analyst"])
    items = ui.rank_or_browse("   ", jobs, filters)
    assert [item.job.id for item in items] == ["b", "c", "a"]
    assert all(item.match.fit_score == 0 for item in items)


def test_rank_or_browse_with_resume_ranks_by_fit():
    resume = "Python, SQL, pandas, scikit-learn, machine learning, Git, Streamlit, NumPy"
    strong = make_job(
        id="strong",
        title="Data Analyst",
        description="Python SQL pandas machine learning scikit-learn Git Streamlit NumPy dashboards.",
        published_at="2026-12-01",
    )
    weak = make_job(
        id="weak",
        title="Data Analyst",
        description="Excel, PowerPoint and Figma for weekly reports.",
        published_at="2026-12-28",
    )
    filters = SearchFilters(experience_level="entry_or_mid")
    items = ui.rank_or_browse(resume, [weak, strong], filters)
    assert [item.job.id for item in items] == ["strong", "weak"]
    assert items[0].match.fit_score > items[1].match.fit_score


def test_rank_or_browse_applies_filters_with_a_resume():
    resume = "Python, SQL, pandas, machine learning"
    jobs = [
        make_job(id="india", title="Data Analyst"),
        make_job(id="senior", title="Senior Data Scientist"),
        make_job(id="remote", title="Data Analyst", location="Remote", remote=True, worldwide=True),
        make_job(id="usa", title="Data Analyst", location="New York, USA", remote=False),
    ]
    filters = SearchFilters(role_queries=["data analyst"], location="India", experience_level="entry_or_mid")
    items = ui.rank_or_browse(resume, jobs, filters)
    assert {item.job.id for item in items} == {"india", "remote"}


def test_paginate_slices_and_reports_remaining():
    items = [object() for _ in range(25)]
    shown, remaining = ui.paginate(items, 12)
    assert len(shown) == 12 and remaining == 13

    shown, remaining = ui.paginate(items, 24)
    assert len(shown) == 24 and remaining == 1

    shown, remaining = ui.paginate(items, 100)
    assert len(shown) == 25 and remaining == 0

    # Zero or negative values fall back to one page rather than showing nothing.
    shown, remaining = ui.paginate(items, 0)
    assert len(shown) == ui.PAGE_SIZE and remaining == 13

    shown, remaining = ui.paginate([], 12)
    assert shown == [] and remaining == 0


def test_jd_signature_changes_with_either_text():
    base = ui.jd_signature("resume A", "job description one")
    assert base == ui.jd_signature("resume A", "job description one")
    assert base != ui.jd_signature("resume B", "job description one")
    assert base != ui.jd_signature("resume A", "job description two")
    assert len(base) == 40


def test_validate_jd_requires_resume_and_enough_text():
    assert "Add your resume" in ui.validate_jd("", "We need a Python developer with SQL experience.")
    assert "Add your resume" in ui.validate_jd("   ", "x" * 200)
    assert "Paste a fuller job description" in ui.validate_jd("Python SQL", "too short")
    assert "Paste a fuller job description" in ui.validate_jd("Python SQL", "   \n  " + "short " * 3)
    assert ui.validate_jd("Python SQL", "We need a data analyst with Python, SQL, and pandas experience.") == ""


def test_analyze_jd_returns_match_or_error():
    match, error = ui.analyze_jd("", "We need Python, SQL and pandas.")
    assert match is None and "Add your resume" in error

    match, error = ui.analyze_jd("Python SQL", "tiny")
    assert match is None and "Paste a fuller" in error

    resume = "Python, SQL, pandas, scikit-learn, machine learning, Git"
    jd = "Data Analyst: Python and SQL are required; Power BI and Tableau are a plus."
    match, error = ui.analyze_jd(resume, jd)
    assert error == ""
    assert match is not None
    assert set(match.matched_skills) == {"python", "sql"} or {"Python", "SQL"} & set(match.matched_skills)
    assert {"Power BI", "Tableau"} & set(match.missing_skills)
    assert 0 <= match.fit_score <= 100

    # Very long descriptions are truncated before scoring.
    long_jd = ("Python SQL pandas machine learning " * 900)
    match_long, error_long = ui.analyze_jd(resume, long_jd)
    assert error_long == "" and match_long is not None


# --------------------------------------------------------------------------------------
# Deep links to boards JobFit does not fetch
# --------------------------------------------------------------------------------------


def test_build_board_links_for_default_filters():
    searches = ui.build_board_links(ui.default_filters())
    assert [search.query for search in searches] == [
        "Machine Learning",
        "Data Science",
        "Software Engineer",
        "Data Analyst",
    ]
    first = searches[0]
    assert first.scope == "India"
    assert [link.board for link in first.links] == [
        "LinkedIn",
        "Naukri",
        "Indeed",
        "Internshala",
        "Unstop",
        "foundit",
        "Google Jobs",
    ]
    by_board = {link.board: link for link in first.links}
    assert by_board["LinkedIn"].url == (
        "https://www.linkedin.com/jobs/search/?keywords=Machine%20Learning&location=India"
    )
    assert by_board["Naukri"].url == (
        "https://www.naukri.com/machine-learning-jobs-in-india?k=Machine%20Learning&l=india"
    )
    assert by_board["Indeed"].url == "https://in.indeed.com/jobs?q=Machine%20Learning&l=India"
    assert by_board["Internshala"].label == "Internshala internships"
    assert by_board["Internshala"].url == "https://internshala.com/internships/keywords-machine-learning/"
    assert by_board["Unstop"].url == "https://unstop.com/job?searchTerm=Machine%20Learning"
    assert by_board["foundit"].url == (
        "https://www.foundit.in/srp/results?query=Machine%20Learning&locations=India"
    )
    assert by_board["Google Jobs"].url == (
        "https://www.google.com/search?q=Machine%20Learning%20jobs%20in%20India&ibp=htl%3Bjobs"
    )
    assert all(link.url.startswith("https://") for search in searches for link in search.links)
    assert [link.url for link in searches[1].links][1] == (
        "https://www.naukri.com/data-science-jobs-in-india?k=Data%20Science&l=india"
    )


def test_build_board_links_remote_and_experience_variants():
    filters = SearchFilters(
        role_queries=["Data Analyst"],
        location="Bengaluru",
        experience_level="mid",
        remote_only=True,
    )
    searches = ui.build_board_links(filters)
    assert len(searches) == 1
    search = searches[0]
    assert search.scope == "Bengaluru · remote only"
    by_board = {link.board: link for link in search.links}
    assert by_board["LinkedIn"].url == (
        "https://www.linkedin.com/jobs/search/?keywords=Data%20Analyst&location=Bengaluru&f_WT=2"
    )
    assert by_board["Naukri"].url == (
        "https://www.naukri.com/data-analyst-jobs-in-bengaluru?k=Data%20Analyst&l=bengaluru&wfhType=2"
    )
    assert by_board["Indeed"].url == "https://in.indeed.com/jobs?q=Data%20Analyst%20remote&l=Bengaluru"
    assert by_board["Internshala"].label == "Internshala jobs"
    assert by_board["Internshala"].url == "https://internshala.com/jobs/keywords-data-analyst/"
    assert by_board["foundit"].url == (
        "https://www.foundit.in/srp/results?query=Data%20Analyst%20remote&locations=Bengaluru"
    )
    assert by_board["Google Jobs"].url == (
        "https://www.google.com/search?q=Data%20Analyst%20remote%20jobs%20in%20Bengaluru&ibp=htl%3Bjobs"
    )
    assert by_board["Unstop"].url == "https://unstop.com/job?searchTerm=Data%20Analyst"


def test_build_board_links_location_remote_and_empty_queries():
    remote_filters = SearchFilters(role_queries=["ML Engineer"], location="Remote")
    searches = ui.build_board_links(remote_filters)
    assert searches[0].scope == "Remote"
    by_board = {link.board: link for link in searches[0].links}
    assert by_board["LinkedIn"].url == (
        "https://www.linkedin.com/jobs/search/?keywords=ML%20Engineer&f_WT=2"
    )
    assert by_board["Naukri"].url == (
        "https://www.naukri.com/ml-engineer-jobs?k=ML%20Engineer&wfhType=2"
    )
    assert by_board["Indeed"].url == "https://in.indeed.com/jobs?q=ML%20Engineer%20remote&l=Remote"
    assert by_board["foundit"].url == (
        "https://www.foundit.in/srp/results?query=ML%20Engineer&locations=Remote"
    )
    assert by_board["Google Jobs"].url == (
        "https://www.google.com/search?q=ML%20Engineer%20remote%20jobs&ibp=htl%3Bjobs"
    )

    anywhere = ui.build_board_links(SearchFilters(role_queries=["Data Analyst"], location=""))
    assert anywhere[0].scope == "anywhere"
    anywhere_boards = {link.board: link for link in anywhere[0].links}
    assert anywhere_boards["LinkedIn"].url == (
        "https://www.linkedin.com/jobs/search/?keywords=Data%20Analyst"
    )
    assert anywhere_boards["Naukri"].url == "https://www.naukri.com/data-analyst-jobs?k=Data%20Analyst"
    assert anywhere_boards["Indeed"].url == "https://in.indeed.com/jobs?q=Data%20Analyst"
    assert anywhere_boards["foundit"].url == "https://www.foundit.in/srp/results?query=Data%20Analyst"
    assert anywhere_boards["Google Jobs"].url == (
        "https://www.google.com/search?q=Data%20Analyst%20jobs&ibp=htl%3Bjobs"
    )

    assert ui.build_board_links(SearchFilters(role_queries=[], location="India")) == []
    capped = ui.build_board_links(
        SearchFilters(role_queries=["A Role", "A Role", "B Role", "C Role", "D Role", "E Role"])
    )
    assert [search.query for search in capped] == ["A Role", "B Role", "C Role", "D Role"]
