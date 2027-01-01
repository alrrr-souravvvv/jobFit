"""Core data models shared across JobFit."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Job:
    """A normalized job posting from any source."""

    id: str
    source: str
    title: str
    company: str
    location: str
    description: str
    url: str
    tags: List[str] = field(default_factory=list)
    published_at: str = ""
    remote: bool = True
    worldwide: bool = False
    fetched_at: str = ""
    # Optional source-mandated label (for example Adzuna's linked "Adzuna" label).
    attribution_label: str = ""
    attribution_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Job":
        tags = data.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        return cls(
            id=str(data.get("id") or ""),
            source=str(data.get("source") or ""),
            title=str(data.get("title") or ""),
            company=str(data.get("company") or ""),
            location=str(data.get("location") or ""),
            description=str(data.get("description") or ""),
            url=str(data.get("url") or ""),
            tags=[str(tag) for tag in tags if str(tag).strip()],
            published_at=str(data.get("published_at") or ""),
            remote=bool(data.get("remote", True)),
            worldwide=bool(data.get("worldwide", False)),
            fetched_at=str(data.get("fetched_at") or ""),
            attribution_label=str(data.get("attribution_label") or ""),
            attribution_url=str(data.get("attribution_url") or ""),
        )

    @property
    def display_location(self) -> str:
        return self.location.strip() or ("Remote" if self.remote else "Not specified")


@dataclass
class DocumentProfile:
    """Extracted features of a resume or job description."""

    text: str
    skills: List[str]
    skill_counts: Dict[str, int]


@dataclass
class MatchResult:
    """How well a resume matches a single job description.

    ``fit_score`` is a 0–100 heuristic. When the job contains recognized
    skills, it blends evidence-adjusted skill coverage (65%) with a scaled
    TF-IDF text similarity component (35%). Raw coverage (``skill_score``) is
    damped toward zero by a fixed prior when a job lists very few recognized
    skills (see ``matcher.py``), so a single shared keyword cannot create a
    high score. When no skills are recognized, the raw TF-IDF similarity is
    used on its own. ``text_score`` is the 0–1 text component used in the
    blend, while ``text_similarity`` is the raw cosine.
    """

    fit_score: int
    fit_label: str
    skill_score: Optional[float]
    matched_skills: List[str]
    missing_skills: List[str]
    resume_skills: List[str]
    job_skills: List[str]
    text_similarity: float
    text_score: float
    adjusted_skill_score: Optional[float] = None
    matched_weight: float = 0.0
    total_weight: float = 0.0


@dataclass
class RankedJob:
    """A job paired with its resume match result."""

    job: Job
    match: MatchResult


@dataclass
class SourceResult:
    """Outcome of fetching a single job source."""

    source: str
    jobs: List[Job] = field(default_factory=list)
    ok: bool = True
    error: str = ""
    elapsed: float = 0.0

    def status_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "count": len(self.jobs), "error": self.error}


@dataclass
class Snapshot:
    """Cached set of jobs saved to disk for offline fallback."""

    fetched_at: str
    jobs: List[Job] = field(default_factory=list)
    sources: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fetched_at": self.fetched_at,
            "sources": self.sources,
            "jobs": [job.to_dict() for job in self.jobs],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Snapshot":
        raw_jobs = data.get("jobs") or []
        sources = data.get("sources") or {}
        return cls(
            fetched_at=str(data.get("fetched_at") or ""),
            jobs=[Job.from_dict(item) for item in raw_jobs if isinstance(item, dict)],
            sources=sources if isinstance(sources, dict) else {},
        )
