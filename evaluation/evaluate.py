"""Run complete, graded pools with no training or fitting of scoring weights."""

import json
import sys
from pathlib import Path
from statistics import mean

from sklearn.feature_extraction.text import TfidfVectorizer

from jobfit.evidence import candidate
from jobfit.matcher import build_profile, rank_jobs
from jobfit.models import Job
from jobfit.ranking import (
    applied_skills,
    bm25,
    latent,
    pair,
    priority,
    semantic,
    tokens,
)

from .metrics import metrics


def evaluate(data, hybrid=False):
    docs = ["\n".join(j) for j in data["jobs"]]
    jobs = [
        Job(str(i), "test", t, "", "", d, "") for i, (t, d) in enumerate(data["jobs"])
    ]
    scores = {}
    errors = []
    for index, (text, years, grades) in enumerate(data["profiles"]):
        if len(grades) != len(jobs):
            raise ValueError("Incomplete judgements")
        profile = build_profile(text)
        skills = list(candidate(text)[0])
        applied = applied_skills(candidate(text)[0])
        v = TfidfVectorizer().fit_transform([text] + docs)
        terms = set(tokens(text))
        sets = [set(tokens(d)) for d in docs]
        legacy = rank_jobs(profile, jobs)
        runs = {
            "overlap": [len(terms & s) for s in sets],
            "jaccard": [len(terms & s) / max(1, len(terms | s)) for s in sets],
            "tfidf": (v[1:] @ v[0].T).toarray().ravel(),
            "bm25": bm25(text, docs),
            "classic": [
                -next(i for i, x in enumerate(legacy) if x.job.id == str(k))
                for k in range(len(docs))
            ],
        }
        runs["lsa"] = latent(text, docs)
        if hybrid:
            runs["semantic"] = semantic(text, docs)
        for name in ["evidence", "without_years", "without_context", "evidence_lsa"] + (
            ["hybrid"] if hybrid else []
        ):
            runs[name] = [
                priority(
                    pair(
                        text,
                        j.title,
                        j.description,
                        skills,
                        None if name == "without_years" else years,
                        () if name == "without_context" else applied,
                        runs["semantic"][i]
                        if name == "hybrid"
                        else runs["lsa"][i]
                        if name == "evidence_lsa"
                        else None,
                    )
                )
                for i, j in enumerate(jobs)
            ]
        for name, values in runs.items():
            order = sorted(range(len(jobs)), key=lambda k: values[k], reverse=True)
            scores.setdefault(name, []).append(metrics([grades[k] for k in order]))
            errors.append(
                dict(
                    profile=index,
                    method=name,
                    low_grade_top3=[k for k in order[:3] if grades[k] < 2],
                    missed_top5=[k for k in order[5:] if grades[k] >= 2],
                )
            )
    return {
        "kind": data["kind"],
        "profiles": len(data["profiles"]),
        "jobs": len(jobs),
        "mean": {
            m: {k: round(mean(x[k] for x in rows), 4) for k in rows[0]}
            for m, rows in scores.items()
        },
        "errors": errors,
    }


if __name__ == "__main__":
    path = next(
        (Path(p) for p in sys.argv[1:] if not p.startswith("--")),
        Path(__file__).with_name("synthetic.json"),
    )
    print(
        json.dumps(
            evaluate(json.loads(path.read_text()), "--hybrid" in sys.argv), indent=2
        )
    )
