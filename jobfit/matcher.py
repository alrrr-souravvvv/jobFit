"""Explainable resume-to-job matching.

Fit score (0–100) = 65% evidence-adjusted skill coverage + 35% scaled TF-IDF
text similarity. It is a heuristic for prioritising roles, not an ATS score.

Evidence adjustment: thin skill evidence is shrunk toward zero by four units
of prior weight, damped by how much of the wording also aligns. A posting that
names only two recognized skills (for example "Artificial Intelligence" and
"Git / GitHub" in company boilerplate) therefore cannot reach a "Good match"
score on those keywords alone; a posting with no matched skills gets no
skill-evidence credit at all. Wording similarity is the TF-IDF cosine scaled
by 12 and capped at 100%, because raw cosines between a one-page resume and a
long posting are small (typically below 0.10).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .models import DocumentProfile, Job, MatchResult, RankedJob
from .skills import SKILL_INDEX, extract_skills
from .text import normalize_whitespace

SKILL_WEIGHT = 0.65
TEXT_WEIGHT = 0.35
TEXT_SIMILARITY_SCALE = 12.0
SKILL_EVIDENCE_PRIOR_WEIGHT = 4.0

STRONG_MATCH_THRESHOLD = 75
GOOD_MATCH_THRESHOLD = 55
PARTIAL_MATCH_THRESHOLD = 35


def build_profile(text: str) -> DocumentProfile:
    """Extract skills and counts from a resume or job description."""
    value = text or ""
    counts = extract_skills(value)
    return DocumentProfile(text=value, skills=list(counts.keys()), skill_counts=counts)


def skill_weight(count: int) -> float:
    """Weight a skill by how often a job mentions it (capped at 3 mentions)."""
    return 1.0 + 0.5 * min(max(int(count) - 1, 0), 2)


def order_skills_by_weight(counts: Dict[str, int]) -> List[str]:
    """Order skills by weight (desc), then taxonomy order for deterministic ties."""
    return sorted(
        counts.keys(),
        key=lambda name: (-skill_weight(counts[name]), SKILL_INDEX.get(name, 10**6), name.lower()),
    )


def fit_label(score: int) -> str:
    """Map a numeric fit score to a human-readable label."""
    if score >= STRONG_MATCH_THRESHOLD:
        return "Strong match"
    if score >= GOOD_MATCH_THRESHOLD:
        return "Good match"
    if score >= PARTIAL_MATCH_THRESHOLD:
        return "Partial match"
    return "Low match"


def job_text(job: Job) -> str:
    """Text used to compare a job against a resume (title + tags + description)."""
    parts = [job.title, " ".join(job.tags), job.description]
    return "\n".join(part for part in parts if part)


def _tfidf_similarities(resume_text: str, texts: Sequence[str]) -> List[float]:
    """Compute TF-IDF cosine similarity between the resume and each text."""
    if not texts:
        return []
    if not normalize_whitespace(resume_text):
        return [0.0] * len(texts)
    vectorizer = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2),
        sublinear_tf=True,
    )
    try:
        matrix = vectorizer.fit_transform([resume_text, *texts])
    except ValueError:
        # Empty vocabulary (e.g. only stop words or punctuation).
        return [0.0] * len(texts)
    similarities = cosine_similarity(matrix[0:1], matrix[1:])[0]
    return [max(0.0, min(1.0, float(value))) for value in similarities]


def tfidf_cosine(text_a: str, text_b: str) -> float:
    """TF-IDF cosine similarity for a single pair of documents (0–1)."""
    if not normalize_whitespace(text_a) or not normalize_whitespace(text_b):
        return 0.0
    return _tfidf_similarities(text_a, [text_b])[0]


def compute_match(
    resume_profile: DocumentProfile,
    text: str,
    job_counts: Optional[Dict[str, int]] = None,
    text_similarity: Optional[float] = None,
) -> MatchResult:
    """Score a resume profile against a job text.

    ``job_counts`` and ``text_similarity`` can be supplied by batch callers to
    avoid recomputing extraction and TF-IDF for every job.
    """
    counts = extract_skills(text) if job_counts is None else dict(job_counts)
    similarity = tfidf_cosine(resume_profile.text, text) if text_similarity is None else float(text_similarity)
    similarity = max(0.0, min(1.0, similarity))

    resume_set = set(resume_profile.skills)
    adjusted_skill_score: Optional[float] = None
    matched_weight = 0.0
    total_weight = 0.0

    if counts:
        ordered = order_skills_by_weight(counts)
        weights = {name: skill_weight(count) for name, count in counts.items()}
        total_weight = sum(weights.values())
        matched = [name for name in ordered if name in resume_set]
        missing = [name for name in ordered if name not in resume_set]
        matched_weight = sum(weights[name] for name in matched)
        skill_score: Optional[float] = matched_weight / total_weight if total_weight > 0 else None
        text_score = min(1.0, similarity * TEXT_SIMILARITY_SCALE)
        # Shrink thin skill evidence toward zero. The prior is damped by raw
        # coverage so a posting with no matched skills gets no skill credit.
        raw_coverage = matched_weight / total_weight if total_weight > 0 else 0.0
        adjusted_skill_score = (
            matched_weight + SKILL_EVIDENCE_PRIOR_WEIGHT * raw_coverage * text_score
        ) / (total_weight + SKILL_EVIDENCE_PRIOR_WEIGHT)
        adjusted_skill_score = max(0.0, min(1.0, adjusted_skill_score))
        raw = SKILL_WEIGHT * adjusted_skill_score + TEXT_WEIGHT * text_score
        job_skills = ordered
    else:
        # No recognized technical skills: rely on raw text similarity only,
        # rather than inflating it with the skill-weighted scale factor.
        matched = []
        missing = []
        job_skills = []
        skill_score = None
        text_score = similarity
        raw = text_score

    if not normalize_whitespace(resume_profile.text):
        raw = 0.0

    fit_score = min(100, max(0, int(raw * 100 + 0.5)))
    return MatchResult(
        fit_score=fit_score,
        fit_label=fit_label(fit_score),
        skill_score=skill_score,
        matched_skills=matched,
        missing_skills=missing,
        resume_skills=list(resume_profile.skills),
        job_skills=job_skills,
        text_similarity=similarity,
        text_score=text_score,
        adjusted_skill_score=adjusted_skill_score,
        matched_weight=matched_weight,
        total_weight=total_weight,
    )


def match_documents(resume_text: str, job_description: str) -> MatchResult:
    """Convenience helper for matching a resume against one pasted JD."""
    profile = build_profile(resume_text)
    text = job_description or ""
    return compute_match(profile, text)


def rank_jobs(resume_profile: DocumentProfile, jobs: Sequence[Job]) -> List[RankedJob]:
    """Score and rank jobs against a resume profile.

    Sorting: fit score desc, skill coverage desc, text similarity desc,
    published date desc, then title asc.
    """
    if not jobs:
        return []
    texts = [job_text(job) for job in jobs]
    similarities = _tfidf_similarities(resume_profile.text, texts)

    ranked: List[RankedJob] = []
    for job, text, similarity in zip(jobs, texts, similarities):
        counts = extract_skills(text)
        match = compute_match(
            resume_profile,
            text,
            job_counts=counts,
            text_similarity=similarity,
        )
        ranked.append(RankedJob(job=job, match=match))

    # Stable multi-pass sort keeps tie-breaking explicit and Python 3.9 friendly.
    ranked.sort(key=lambda item: item.job.title.lower())
    ranked.sort(key=lambda item: item.job.published_at, reverse=True)
    ranked.sort(
        key=lambda item: (
            item.match.fit_score,
            item.match.skill_score if item.match.skill_score is not None else -1.0,
            item.match.text_similarity,
        ),
        reverse=True,
    )
    return ranked
