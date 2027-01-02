"""Time actual pair scoring on a repeated snapshot. No network."""

import json
import platform
import statistics
import time

from jobfit.matcher import build_profile, rank_jobs
from jobfit.ranking import pair
from jobfit.storage import load_snapshot


def main():
    t = time.perf_counter()
    jobs = load_snapshot().jobs
    p = build_profile("Python SQL Docker AWS backend development software engineer")
    data = dict(
        python=platform.python_version(),
        load_seconds=time.perf_counter() - t,
        unique=len(jobs),
        timings=[],
    )
    for n in (100, 1000, 5000, 10000):
        batch = (jobs * 10)[:n]

        def run():
            return [
                pair(p.text, j.title, j.description, p.skills, public=True)
                for j in batch
            ]

        times = []
        for _ in range(5):
            t = time.perf_counter()
            run()
            times.append(time.perf_counter() - t)
        row = dict(
            n=n,
            first=times[0],
            median_warm=statistics.median(times[1:]),
            max_warm=max(times[1:]),
        )
        if n <= 1000:
            t = time.perf_counter()
            rank_jobs(p, batch)
            row["classic"] = time.perf_counter() - t
        data["timings"].append(row)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
