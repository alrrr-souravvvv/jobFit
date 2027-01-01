import pytest

from jobfit.filters import (
    EXPERIENCE_LEVELS,
    MAX_ROLE_QUERIES,
    SearchFilters,
    classify_experience,
    filter_jobs,
    has_entry_intent,
    is_entry_title,
    is_india_location,
    is_senior_title,
    is_worldwide_location,
    location_matches,
    parse_role_queries,
    query_matches_job,
)
from jobfit.models import Job


def make_job(
    title,
    description="",
    tags=None,
    location="Remote",
    remote=True,
    worldwide=False,
    job_id=None,
):
    return Job(
        id=job_id or title.lower().replace(" ", "-"),
        source="Test",
        title=title,
        company="Acme",
        location=location,
        description=description,
        url="https://example.com/job",
        tags=list(tags or []),
        remote=remote,
        worldwide=worldwide,
    )


def test_parse_role_queries_splits_trims_dedupes_and_limits():
    raw = "Machine Learning Intern, software engineer; data analyst\nmachine learning intern"
    queries = parse_role_queries(raw)
    assert queries == ["Machine Learning Intern", "software engineer", "data analyst"]
    many = parse_role_queries("a, b, c, d, e, f")
    assert len(many) == MAX_ROLE_QUERIES
    assert parse_role_queries("") == []
    assert parse_role_queries(" , ; \n ") == []


def test_has_entry_intent():
    assert has_entry_intent("machine learning intern") is True
    assert has_entry_intent("junior data analyst") is True
    assert has_entry_intent("software engineer") is False


def test_software_engineer_query_matches_developer_titles():
    job = make_job("Software Developer", "Build backend services in Python.")
    assert query_matches_job("software engineer intern", job) is True
    assert query_matches_job("swe intern", job) is True


def test_ml_and_ai_queries_expand_to_phrases():
    ml_job = make_job("Data Scientist", "Build machine learning models and run experiments.")
    ai_job = make_job("AI Engineer", "Work on artificial intelligence agents.")
    assert query_matches_job("ml intern", ml_job) is True
    assert query_matches_job("machine learning", ml_job) is True
    assert query_matches_job("ai intern", ai_job) is True
    assert query_matches_job("artificial intelligence", ai_job) is True


def test_all_core_tokens_are_required():
    clerk = make_job("Data Entry Clerk", "Enter data accurately into spreadsheets.")
    assert query_matches_job("data scientist", clerk) is False
    assert query_matches_job("data", clerk) is True


def test_entry_related_words_are_ignored_for_role_matching():
    job = make_job("Software Engineer", "Python backend role.")
    assert query_matches_job("software engineer intern", job) is True
    assert query_matches_job("intern", job) is True
    assert query_matches_job("remote software engineer job", job) is True


def test_data_science_matches_data_scientist():
    job = make_job("Data Scientist", "Machine learning and statistics.")
    assert query_matches_job("data science", job) is True


def test_full_stack_and_frontend_queries_match_hyphenated_titles():
    full_stack = make_job("Full-Stack Engineer", "React and Node.js")
    frontend = make_job("Front-End Developer", "React and CSS")
    backend = make_job("Back-End Developer", "Python and PostgreSQL")
    assert query_matches_job("full stack", full_stack) is True
    assert query_matches_job("fullstack", full_stack) is True
    assert query_matches_job("frontend", frontend) is True
    assert query_matches_job("front end developer", frontend) is True
    assert query_matches_job("backend", backend) is True
    assert query_matches_job("back end", backend) is True


def test_ml_token_does_not_match_inside_html():
    job = make_job("HTML Email Designer", "Build HTML email templates with CSS.")
    assert query_matches_job("ml", job) is False


def test_classify_experience():
    assert classify_experience("Software Engineering Intern") == "entry"
    assert classify_experience("Junior Software Engineer") == "entry"
    assert classify_experience("Graduate Data Analyst") == "entry"
    assert classify_experience("Werkstudent:in Data Science") == "entry"
    assert classify_experience("Senior Software Engineer") == "senior"
    assert classify_experience("Staff Machine Learning Engineer") == "senior"
    assert classify_experience("Engineering Manager") == "senior"
    assert classify_experience("Software Engineer") == "mid"
    assert classify_experience("International Sales Manager") == "senior"
    assert classify_experience("Staff Software Engineer, Backend (Identity International)") == "senior"
    # Entry keywords take precedence over senior keywords.
    assert classify_experience("Junior Marketing Manager") == "entry"


def test_entry_and_senior_helpers():
    assert is_entry_title("Software Engineering Intern") is True
    assert is_entry_title("International Sales Manager") is False
    assert is_entry_title("Staff Software Engineer, Backend (Identity International)") is False
    assert is_senior_title("Senior Software Engineer") is True
    assert is_senior_title("Engineering Manager") is True
    assert is_senior_title("Software Engineer") is False
    assert is_senior_title("Junior Marketing Manager") is False


def test_experience_levels_are_all_supported():
    assert set(EXPERIENCE_LEVELS) == {"entry_or_mid", "entry", "mid", "senior", "any"}
    with pytest.raises(ValueError):
        SearchFilters(experience_level="intern")


def test_entry_level_filter():
    jobs = [
        make_job("Data Science Intern"),
        make_job("Junior ML Engineer"),
        make_job("ML Engineer"),
        make_job("Senior ML Engineer"),
    ]
    filtered = filter_jobs(jobs, SearchFilters(experience_level="entry"))
    assert [job.title for job in filtered] == ["Data Science Intern", "Junior ML Engineer"]


def test_entry_or_mid_filter_keeps_mid_level_roles_and_drops_senior():
    jobs = [
        make_job("Software Engineer"),
        make_job("Senior Software Engineer"),
        make_job("Staff Software Engineer, Backend (Identity International)"),
        make_job("Engineering Manager"),
        make_job("Junior Software Engineer"),
    ]
    filtered = filter_jobs(jobs, SearchFilters())  # default: entry_or_mid
    assert [job.title for job in filtered] == ["Software Engineer", "Junior Software Engineer"]


def test_mid_any_and_senior_filters():
    jobs = [
        make_job("Data Science Intern"),
        make_job("Software Engineer"),
        make_job("Senior Software Engineer"),
    ]
    assert [job.title for job in filter_jobs(jobs, SearchFilters(experience_level="mid"))] == [
        "Software Engineer"
    ]
    assert [job.title for job in filter_jobs(jobs, SearchFilters(experience_level="senior"))] == [
        "Senior Software Engineer"
    ]
    assert len(filter_jobs(jobs, SearchFilters(experience_level="any"))) == 3


def test_remote_only_filter():
    onsite = make_job("ML Engineer", location="Bengaluru, India", remote=False)
    hybrid = make_job("Data Scientist", location="Hyderabad, India", remote=True)
    filtered = filter_jobs([onsite, hybrid], SearchFilters(remote_only=True))
    assert [job.title for job in filtered] == ["Data Scientist"]


def test_is_india_location():
    assert is_india_location("Bengaluru, India") is True
    assert is_india_location("Remote - India") is True
    assert is_india_location("Bangalore") is True
    assert is_india_location("Hyderabad") is True
    assert is_india_location("Indiana, USA") is False
    assert is_india_location("Indianapolis, IN") is False
    assert is_india_location("Berlin, Germany") is False
    assert is_india_location("") is False


def test_is_india_location_recognizes_states_and_older_spellings():
    for location in [
        "Tamil Nadu",
        "Karnataka",
        "Remote - India",
        "Lucknow, Uttar Pradesh",
        "Navi Mumbai",
        "Poona",
        "Bombay",
        "Allahabad",
        "Pondicherry",
        "Orissa",
    ]:
        assert is_india_location(location) is True, location
    for location in ["Indiana, USA", "Indianapolis, IN", "Indian Wells, CA", "Berlin, Germany"]:
        assert is_india_location(location) is False, location


def test_is_worldwide_location():
    for location in ["Worldwide", "Anywhere in the World", "Remote - Worldwide", "Global", "Anywhere"]:
        assert is_worldwide_location(location) is True, location
    for location in ["Remote", "Remote - India", "USA Only", "Europe", "", "Work from home"]:
        assert is_worldwide_location(location) is False, location


def test_location_filter_global_and_remote_roles():
    india_job = make_job("Data Analyst", location="Bengaluru, India", remote=False)
    worldwide_job = make_job("ML Engineer", location="Worldwide", worldwide=True)
    us_job = make_job("Software Engineer", location="United States", remote=True)

    assert location_matches(india_job, "India", True) is True
    assert location_matches(us_job, "India", True) is False

    assert location_matches(worldwide_job, "India", True) is True
    assert location_matches(worldwide_job, "India", False) is False

    assert location_matches(worldwide_job, "Worldwide", False) is True
    assert location_matches(us_job, "Remote", False) is True
    assert location_matches(india_job, "Remote", False) is False
    assert location_matches(us_job, "", False) is True


def test_location_filter_india_matches_city_only_jobs_and_spellings():
    city_only = make_job("ML Engineer", location="Bengaluru", remote=False)
    gurgaon = make_job("Data Analyst", location="Gurgaon, Haryana", remote=False)
    indiana = make_job("Software Engineer", location="Indiana, USA", remote=False)
    pune_old = make_job("Backend Developer", location="Poona, Maharashtra", remote=False)

    assert location_matches(city_only, "India", False) is True
    assert location_matches(city_only, "Bangalore", False) is True
    assert location_matches(city_only, "Bengaluru, India", False) is True
    assert location_matches(indiana, "India", False) is False

    assert location_matches(gurgaon, "Gurugram", False) is True
    assert location_matches(gurgaon, "India", False) is True
    assert location_matches(pune_old, "Pune", False) is True


def test_filter_jobs_role_union_and_empty_queries():
    jobs = [
        make_job("Machine Learning Engineer", "Python and PyTorch"),
        make_job("Software Developer", "Java and SQL"),
        make_job("Registered Nurse", "Patient care"),
    ]
    filters = SearchFilters(
        role_queries=["machine learning", "software engineer"],
        experience_level="entry_or_mid",
    )
    assert [job.title for job in filter_jobs(jobs, filters)] == [
        "Machine Learning Engineer",
        "Software Developer",
    ]

    no_roles = SearchFilters(role_queries=[], experience_level="any")
    assert len(filter_jobs(jobs, no_roles)) == 3


def test_filter_jobs_combines_all_predicates():
    jobs = [
        make_job("Machine Learning Intern", location="Bengaluru, India", remote=True),
        make_job("Machine Learning Intern", location="Berlin, Germany", remote=True),
        make_job("Senior Machine Learning Engineer", location="Bengaluru, India", remote=True),
        make_job("ML Engineer", location="Bengaluru, India", remote=True),
        make_job("Software Engineering Intern", location="Bengaluru, India", remote=True),
    ]
    filters = SearchFilters(
        role_queries=["machine learning intern"],
        location="India",
        experience_level="entry",
        remote_only=False,
        include_worldwide_remote=True,
    )
    filtered = filter_jobs(jobs, filters)
    assert len(filtered) == 1
    assert filtered[0].title == "Machine Learning Intern"
    assert filtered[0].location == "Bengaluru, India"


def test_entry_only_with_intern_only_query_returns_entry_roles():
    jobs = [make_job("Software Engineering Intern"), make_job("Software Engineer")]
    filters = SearchFilters(role_queries=["intern"], experience_level="entry")
    assert [job.title for job in filter_jobs(jobs, filters)] == ["Software Engineering Intern"]
