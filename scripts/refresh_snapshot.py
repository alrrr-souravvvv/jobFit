#!/usr/bin/env python3
"""Refresh the cached JobFit job snapshot from the live sources.

Usage:
    .venv/bin/python scripts/refresh_snapshot.py
    .venv/bin/python scripts/refresh_snapshot.py --skip-rate-limited

Notes:
- A full run (the default) is the ONLY place Remotive's API is called. Remotive
  asks for at most ~4 requests/day, so the Streamlit app serves its cached
  snapshot instead.
- With --skip-rate-limited, rate-limited sources (Remotive) are not called at
  all; their jobs are carried over from the previous snapshot.
- Optional keyed sources (Adzuna India, Jooble India) are live-refresh only
  and are never fetched or stored by this snapshot script.
- If a source fails, its jobs from the previous snapshot are kept.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from jobfit.models import Snapshot  # noqa: E402
from jobfit.service import (  # noqa: E402
    STATUS_LIVE,
    SearchOutcome,
    build_snapshot_from_results,
    carry_over_rate_limited,
)
from jobfit.sources import (  # noqa: E402
    SNAPSHOT_SOURCE_SPECS,
    SOURCE_SPECS,
    fetch_sources,
    group_sources_by_group,
)
from jobfit.storage import load_snapshot, resolve_snapshot_path, save_snapshot  # noqa: E402


def _print_report(
    snapshot: Snapshot,
    outcome: SearchOutcome,
    path: Path,
    elapsed: float,
) -> None:
    statuses = {item.source: item for item in outcome.statuses}
    print("")
    for group, specs in group_sources_by_group(SNAPSHOT_SOURCE_SPECS):
        print(group)
        for spec in specs:
            status = statuses.get(spec.key)
            if status is None:
                continue
            note = status.note
            if len(note) > 72:
                note = note[:69].rstrip() + "..."
            timing = f"{status.elapsed:4.1f}s" if status.elapsed else "  -  "
            state = status.status if status.status == STATUS_LIVE else status.status.upper()
            print(f"  {spec.key:<28} {state:<9} {status.count:>4} jobs  {timing}  {note}")
        print("")

    size_kb = path.stat().st_size / 1024 if path.exists() else 0
    print(
        f"Snapshot: {len(snapshot.jobs)} unique jobs from {outcome.live_sources}/"
        f"{len(outcome.statuses)} live sources | {elapsed:.1f}s network time | "
        f"{size_kb:.0f} KB"
    )
    print(f"Saved:    {path}")
    for note in outcome.notes:
        print(f"Note:     {note}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Refresh the cached JobFit job snapshot.")
    parser.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Snapshot path (default: data/jobs_snapshot.json or $JOBFIT_SNAPSHOT_PATH)",
    )
    parser.add_argument("--max-workers", type=int, default=8, help="Concurrent source fetches")
    parser.add_argument(
        "--skip-rate-limited",
        action="store_true",
        help="Do not call rate-limited sources (Remotive); carry their previous jobs over",
    )
    args = parser.parse_args(argv)

    path = resolve_snapshot_path(args.path)
    previous = load_snapshot(path)
    if previous.jobs:
        print(f"Loaded previous snapshot: {len(previous.jobs)} jobs (used as fallback)")
    else:
        print("No usable previous snapshot; building a fresh one.")

    snapshot_specs = list(SNAPSHOT_SOURCE_SPECS)
    fetched_specs = [
        spec for spec in snapshot_specs if not (args.skip_rate_limited and spec.rate_limited)
    ]
    skipped = [spec.key for spec in snapshot_specs if spec not in fetched_specs]
    if skipped:
        print(f"Fetching {len(fetched_specs)} sources (skipping rate-limited: {', '.join(skipped)})...")
    else:
        print(f"Fetching {len(fetched_specs)} sources...")
    keyed = [spec.key for spec in SOURCE_SPECS if spec.requires_key]
    if keyed:
        print(f"Not in the snapshot (optional keyed sources, live refresh only): {', '.join(keyed)}")

    started = time.perf_counter()
    results = fetch_sources(fetched_specs, max_workers=args.max_workers)
    elapsed = time.perf_counter() - started

    snapshot, outcome = build_snapshot_from_results(previous, results, fetched_specs)
    if skipped:
        snapshot, outcome = carry_over_rate_limited(previous, snapshot, outcome, snapshot_specs)

    written = save_snapshot(snapshot, path)
    _print_report(snapshot, outcome, written, elapsed)
    return 0 if outcome.live_sources > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
