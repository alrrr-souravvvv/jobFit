"""Real postings, synthetic probes. Title-family retrieval is only a proxy."""

import json
import random
import re
from collections import Counter
from statistics import mean

from jobfit.evidence import candidate, early_signal, public_requirements
from jobfit.ranking import applied_skills, pair
from jobfit.storage import load_snapshot

PROBES = [
    (
        r"\b(?:data scientist|machine learning|ml engineer)\b",
        "Python pandas PyTorch statistical modeling scikit-learn predictive models",
    ),
    (
        r"\b(?:backend|back.end)\b",
        "Java REST APIs Spring SQL Redis distributed services microservices",
    ),
    (
        r"\b(?:front.end|frontend)\b",
        "TypeScript React JavaScript CSS HTML accessible interfaces",
    ),
    (
        r"\b(?:data engineer|data engineering)\b",
        "SQL Python ETL Spark data pipelines warehouses",
    ),
    (
        r"\b(?:devops|site reliability|sre)\b",
        "Kubernetes Linux Terraform AWS Docker CI/CD operations",
    ),
]


def main():
    jobs = load_snapshot().jobs
    rng = random.Random(42)
    sample = []
    for i, (pattern, _) in enumerate(PROBES):
        pool = [
            j
            for j in jobs
            if re.search(pattern, j.title, re.I)
            and sum(bool(re.search(p, j.title, re.I)) for p, _ in PROBES) == 1
        ]
        sample.extend((i, j) for j in rng.sample(pool, min(15, len(pool))))
    rng.shuffle(sample)
    rows = []
    for i, (_, query) in enumerate(PROBES):
        text = "Projects\n" + query
        ev, _ = candidate(text)
        # Hide title, and avoid using the title-derived skill in the precomputed features.
        ranked = sorted(
            sample,
            key=lambda x: (
                pair(
                    text,
                    "",
                    x[1].description,
                    ev,
                    None,
                    applied_skills(ev),
                    public=True,
                ).score
            ),
            reverse=True,
        )
        rows.append(
            dict(
                query=query,
                available=sum(k == i for k, _ in sample),
                precision5=sum(k == i for k, _ in ranked[:5]) / 5,
                top5=[j.id for _, j in ranked[:5]],
            )
        )
    print(
        json.dumps(
            dict(
                scope="Title-family diagnostic only. No human labels or eligibility assessment.",
                pool=len(sample),
                macro_precision5=mean(r["precision5"] for r in rows),
                queries=rows,
                early=Counter(
                    s
                    for j in jobs
                    if (s := early_signal(public_requirements(j.title, j.description)))
                ),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
