import pytest

from jobfit.matcher import (
    build_profile,
    compute_match,
    fit_label,
    match_documents,
    rank_jobs,
    skill_weight,
)
from jobfit.models import Job


def make_job(title, description="", tags=None, published_at="2026-12-01", job_id=None):
    return Job(
        id=job_id or title.lower().replace(" ", "-"),
        source="Test",
        title=title,
        company="Acme",
        location="Remote",
        description=description,
        url="https://example.com/job",
        tags=list(tags or []),
        published_at=published_at,
    )


def test_identical_documents_score_100():
    text = "Python SQL machine learning pandas scikit-learn Git Docker data analysis"
    result = match_documents(text, text)
    assert result.fit_score == 100
    assert result.fit_label == "Strong match"
    assert result.skill_score == pytest.approx(1.0)
    assert result.adjusted_skill_score == pytest.approx(1.0)
    assert result.text_similarity == pytest.approx(1.0)
    assert result.matched_skills == result.job_skills
    assert result.missing_skills == []


def test_formula_with_known_inputs():
    job = "Python, SQL, Docker, Kubernetes"
    resume = build_profile("Python, SQL")
    result = compute_match(resume, job, text_similarity=0.7 / 12.0)
    # Raw coverage 0.5, text score = 0.7 / 12 * 12 = 0.7. With 2 of 4 equal
    # weights, prior 4.0 and damping by raw coverage:
    # adjusted = (2 + 4 * 0.5 * 0.7) / (4 + 4) = 0.425.
    # Fit = 0.65 * 0.425 + 0.35 * 0.7 = 0.52125 -> 52.
    assert result.skill_score == pytest.approx(0.5)
    assert result.adjusted_skill_score == pytest.approx(0.425)
    assert result.matched_weight == pytest.approx(2.0)
    assert result.total_weight == pytest.approx(4.0)
    assert result.text_score == pytest.approx(0.7)
    assert result.fit_score == 52
    assert result.fit_label == "Partial match"

    strong_resume = build_profile("Python, SQL, Docker, Kubernetes")
    strong = compute_match(strong_resume, job, text_similarity=0.7 / 12.0)
    # Raw coverage 1.0: adjusted = (4 + 4 * 1.0 * 0.7) / (4 + 4) = 0.85;
    # fit = 0.65 * 0.85 + 0.35 * 0.7 = 0.7975 -> 80.
    assert strong.skill_score == pytest.approx(1.0)
    assert strong.adjusted_skill_score == pytest.approx(0.85)
    assert strong.fit_score == 80
    assert strong.fit_label == "Strong match"


def test_text_similarity_is_scaled_and_capped():
    job = "Python SQL"
    resume = build_profile("Python SQL")
    result = compute_match(resume, job, text_similarity=0.8)
    assert result.text_score == pytest.approx(1.0)
    assert result.fit_score == 100

    # A raw cosine of 0.05 is scaled by 12 to 0.6; full skill coverage with a
    # modest wording score stays below Strong.
    modest = compute_match(resume, job, text_similarity=0.05)
    assert modest.text_score == pytest.approx(0.6)
    assert modest.adjusted_skill_score == pytest.approx((2 + 4 * 0.6) / 6.0)
    assert modest.fit_score == 69
    assert modest.fit_label == "Good match"


def test_job_without_skills_uses_raw_text_similarity_only():
    resume = build_profile("Python and SQL")
    result = compute_match(resume, "Registered nurse providing patient care", job_counts={}, text_similarity=0.4)
    assert result.skill_score is None
    assert result.adjusted_skill_score is None
    assert result.matched_weight == 0.0
    assert result.total_weight == 0.0
    assert result.text_score == pytest.approx(0.4)
    assert result.fit_score == 40
    assert result.fit_label == "Partial match"
    assert result.matched_skills == []
    assert result.missing_skills == []
    assert result.job_skills == []


def test_skill_weight_caps_after_three_mentions():
    assert skill_weight(1) == 1.0
    assert skill_weight(2) == 1.5
    assert skill_weight(3) == 2.0
    assert skill_weight(10) == 2.0


def test_skill_frequency_changes_coverage():
    job_counts = {"Python": 5, "Docker": 1}
    python_only = compute_match(build_profile("Python"), "job", job_counts=job_counts, text_similarity=0.0)
    docker_only = compute_match(build_profile("Docker"), "job", job_counts=job_counts, text_similarity=0.0)

    assert python_only.skill_score == pytest.approx(2.0 / 3.0)
    assert docker_only.skill_score == pytest.approx(1.0 / 3.0)
    # Text score is 0, so adjusted coverage is matched / (total + 4):
    # python = 2 / 7 -> 0.65 * 2 / 7 = 0.1857 -> 19; docker = 1 / 7 -> 9.
    assert python_only.adjusted_skill_score == pytest.approx(2.0 / 7.0)
    assert docker_only.adjusted_skill_score == pytest.approx(1.0 / 7.0)
    assert python_only.fit_score == 19
    assert docker_only.fit_score == 9
    assert python_only.fit_score > docker_only.fit_score


def test_single_skill_job_needs_text_alignment_to_score_well():
    resume = build_profile("Python, SQL, machine learning")
    only_python = {"Python": 1}

    cold = compute_match(resume, "job", job_counts=only_python, text_similarity=0.0)
    assert cold.skill_score == pytest.approx(1.0)  # 1 of 1 recognized skills
    assert cold.adjusted_skill_score == pytest.approx(0.2)  # (1 + 0) / (1 + 4)
    assert cold.fit_score == 13
    assert cold.fit_label == "Low match"

    aligned = compute_match(resume, "job", job_counts=only_python, text_similarity=0.05)
    # Text score 0.6; adjusted = (1 + 4 * 1.0 * 0.6) / 5 = 0.68;
    # fit = 0.65 * 0.68 + 0.35 * 0.6 = 0.652 -> 65.
    assert aligned.adjusted_skill_score == pytest.approx(0.68)
    assert aligned.fit_score == 65
    assert aligned.fit_label == "Good match"


def test_more_matched_skills_beat_a_single_keyword_at_equal_text_similarity():
    resume = build_profile("Python, SQL, pandas, NumPy, scikit-learn, Git")
    one_keyword = compute_match(resume, "job", job_counts={"Python": 1}, text_similarity=0.025)
    six_skills = compute_match(
        resume,
        "job",
        job_counts={
            "Python": 1,
            "SQL": 1,
            "pandas": 1,
            "NumPy": 1,
            "scikit-learn": 1,
            "Git / GitHub": 1,
        },
        text_similarity=0.025,
    )
    # Text score 0.3. One keyword: adjusted = (1 + 1.2) / 5 = 0.44 -> 39.
    # Six skills: adjusted = (6 + 1.2) / 10 = 0.72 -> 0.65*0.72 + 0.35*0.3 = 0.573 -> 57.
    assert one_keyword.skill_score == pytest.approx(1.0)
    assert six_skills.skill_score == pytest.approx(1.0)
    assert one_keyword.fit_score == 39
    assert six_skills.fit_score == 57
    assert six_skills.fit_label == "Good match"
    assert one_keyword.fit_label == "Partial match"


def test_no_matched_skills_earn_no_skill_evidence_however_well_wording_aligns():
    resume = build_profile("Python, SQL")
    missing = {"Java": 1, "Kubernetes": 1, "AWS": 1}
    result = compute_match(resume, "job", job_counts=missing, text_similarity=1.0)
    assert result.skill_score == pytest.approx(0.0)
    assert result.adjusted_skill_score == pytest.approx(0.0)
    assert result.text_score == pytest.approx(1.0)
    # Only the 35% wording component remains: 0.35 -> 35.
    assert result.fit_score == 35
    assert result.fit_label == "Partial match"


def test_thin_boilerplate_skills_stay_low_without_wording_alignment():
    resume = build_profile("Python, SQL, pandas, scikit-learn, machine learning, Artificial Intelligence, Git and GitHub")
    boilerplate = {"Artificial Intelligence": 1, "Git / GitHub": 1}
    result = compute_match(resume, "job", job_counts=boilerplate, text_similarity=0.01)
    # Raw coverage is 100%, but text score is 0.12 and the 4-unit prior damps
    # the thin list: adjusted = (2 + 4 * 1.0 * 0.12) / 6 = 0.4133 -> 31.
    assert result.skill_score == pytest.approx(1.0)
    assert result.adjusted_skill_score == pytest.approx(2.48 / 6.0)
    assert result.fit_score == 31
    assert result.fit_label == "Low match"


def test_matched_and_missing_skills_are_ordered_by_weight():
    job_counts = {"Python": 3, "SQL": 1, "Docker": 1}
    profile = build_profile("Python Docker")
    result = compute_match(profile, "job", job_counts=job_counts, text_similarity=0.0)
    assert result.job_skills == ["Python", "SQL", "Docker"]
    assert result.matched_skills == ["Python", "Docker"]
    assert result.missing_skills == ["SQL"]


def test_fit_labels():
    assert fit_label(100) == "Strong match"
    assert fit_label(75) == "Strong match"
    assert fit_label(74) == "Good match"
    assert fit_label(55) == "Good match"
    assert fit_label(54) == "Partial match"
    assert fit_label(35) == "Partial match"
    assert fit_label(34) == "Low match"
    assert fit_label(0) == "Low match"


def test_rank_jobs_orders_best_match_first():
    resume = build_profile(
        "Python, pandas, scikit-learn, machine learning, SQL, Git, data analysis"
    )
    strong = make_job(
        "Machine Learning Intern",
        "Build machine learning models with Python, pandas and scikit-learn. Use SQL and Git.",
        tags=["Python", "ML"],
        published_at="2026-12-01",
    )
    partial = make_job(
        "Backend Developer",
        "Build Python and SQL APIs. Docker is a plus.",
        published_at="2026-12-02",
    )
    unrelated = make_job(
        "Graphic Designer",
        "Create brand visuals and illustrations for print campaigns.",
        published_at="2026-12-03",
    )

    ranked = rank_jobs(resume, [unrelated, partial, strong])
    assert [item.job.title for item in ranked] == [
        "Machine Learning Intern",
        "Backend Developer",
        "Graphic Designer",
    ]
    assert ranked[0].match.fit_score >= 75
    assert ranked[0].match.fit_score > ranked[1].match.fit_score > ranked[2].match.fit_score
    assert all(0 <= item.match.fit_score <= 100 for item in ranked)


def test_rank_jobs_handles_empty_resume_and_empty_job_list():
    profile = build_profile("")
    jobs = [make_job("Python Developer", "Python SQL"), make_job("Data Analyst", "pandas SQL")]
    ranked = rank_jobs(profile, jobs)
    assert len(ranked) == 2
    assert all(item.match.fit_score == 0 for item in ranked)
    assert rank_jobs(profile, []) == []


def test_rank_jobs_tie_breaks_by_date_then_title():
    profile = build_profile("")
    jobs = [
        make_job("Beta", "General office responsibilities.", published_at="2026-01-01"),
        make_job("Gamma", "General office responsibilities.", published_at="2026-01-02"),
        make_job("Alpha", "General office responsibilities.", published_at="2026-01-02"),
    ]
    ranked = rank_jobs(profile, jobs)
    assert [item.job.title for item in ranked] == ["Alpha", "Gamma", "Beta"]


def test_empty_resume_scores_zero_even_with_matching_skills():
    job = "Python SQL machine learning"
    result = compute_match(build_profile(""), job)
    assert result.fit_score == 0
    assert result.fit_label == "Low match"
