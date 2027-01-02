"""Build optional public-only features and report source quality."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from jobfit.evidence import age, feature_key, region, requirements
from jobfit.sources import dedupe_jobs
from jobfit.storage import load_snapshot


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true")
    opts = parser.parse_args()
    snap = load_snapshot()
    sources = defaultdict(Counter)
    cache = {}
    for j in snap.jobs:
        r = requirements(j.title, j.description)
        cache[feature_key(j.title, j.description)] = asdict(r)
        s = sources[j.source]
        for k in ("jobs", r.level, region(j)):
            s[k] += 1
        s["short"] += len(j.description) < 200
        a = age(j)
        s["undated"] += a is None
        s["over_30_days"] += a is not None and a > 30
    if opts.build:
        Path("data/features.json").write_text(
            json.dumps(cache, separators=(",", ":")), encoding="utf8"
        )
    print(
        json.dumps(
            dict(
                snapshot=snap.fetched_at,
                companies=len({j.company for j in snap.jobs}),
                duplicates=len(snap.jobs) - len(dedupe_jobs(snap.jobs)),
                totals=sum(sources.values(), Counter()),
                sources=sources,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
