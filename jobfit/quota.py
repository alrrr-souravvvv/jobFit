"""Local request budgets for the optional keyed sources.

Adzuna and Jooble have free-plan request limits. Jooble's free plan allows
100 requests per day per key (resetting at midnight UTC). Adzuna shows the
limits for your plan in your account; its free tier is commonly reported as
25 requests/minute, 250/day, 1,000/week and 2,500/month.

JobFit keeps a tiny local ledger in ``.jobfit_usage.json`` (gitignored) and
refuses to send a keyed request that would exceed a conservative budget, so
repeated refreshes cannot accidentally burn through a free quota. The ledger
stores request counts only -- never key values. Every limit can be lowered
(or raised) through environment variables or the ``.env`` file.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .config import PROJECT_ROOT, load_env

USAGE_FILE = PROJECT_ROOT / ".jobfit_usage.json"

# Conservative defaults that stay below the commonly reported free tiers.
DEFAULT_LIMITS: Dict[str, Dict[str, int]] = {
    "adzuna": {"minute": 20, "day": 200, "week": 900, "month": 2400},
    "jooble": {"day": 100},
}

LIMIT_ENV_VARS: Dict[str, Dict[str, str]] = {
    "adzuna": {
        "minute": "ADZUNA_PER_MINUTE_LIMIT",
        "day": "ADZUNA_DAILY_LIMIT",
        "week": "ADZUNA_WEEKLY_LIMIT",
        "month": "ADZUNA_MONTHLY_LIMIT",
    },
    "jooble": {"day": "JOOBLE_DAILY_LIMIT"},
}

_PLATFORM_NAMES = {"adzuna": "Adzuna", "jooble": "Jooble"}
_WINDOW_LABELS = {"minute": "per-minute", "day": "daily", "week": "weekly", "month": "monthly"}
_WINDOW_RESETS = {
    "minute": "wait a minute",
    "day": "resets 00:00 UTC",
    "week": "resets Monday 00:00 UTC",
    "month": "resets on the 1st (UTC)",
}

_LOCK = threading.Lock()


class QuotaExceeded(RuntimeError):
    """Raised when a keyed request would exceed the local request budget."""


def _utc(moment: Optional[datetime] = None) -> datetime:
    current = moment or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _windows(moment: datetime) -> Dict[str, str]:
    iso = moment.isocalendar()
    return {
        "minute": moment.strftime("%Y-%m-%dT%H:%M"),
        "day": moment.strftime("%Y-%m-%d"),
        "week": "%d-W%02d" % (iso[0], iso[1]),
        "month": moment.strftime("%Y-%m"),
    }


def limit_for(
    platform: str,
    window: str,
    environ: Optional[Mapping[str, str]] = None,
) -> int:
    """Return the active limit for one platform/window (env/.env override wins)."""
    default = DEFAULT_LIMITS.get(platform, {}).get(window, 0)
    name = LIMIT_ENV_VARS.get(platform, {}).get(window, "")
    if not name:
        return default
    raw = (load_env(environ).get(name) or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return default


def load_usage(path: Optional[Path] = None) -> Dict[str, Any]:
    """Read the usage ledger; a missing or corrupt file counts as empty."""
    target = Path(path) if path is not None else USAGE_FILE
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_usage(state: Dict[str, Any], path: Optional[Path] = None) -> None:
    target = Path(path) if path is not None else USAGE_FILE
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        raise QuotaExceeded(
            "Local quota guard: could not write .jobfit_usage.json — request blocked to protect your key."
        ) from exc


def _current_counts(entry: Any, windows: Mapping[str, str], limits: Mapping[str, int]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for window in limits:
        slot = entry.get(window) if isinstance(entry, dict) else None
        used = 0
        if isinstance(slot, dict) and slot.get("key") == windows[window]:
            try:
                used = max(0, int(slot.get("count") or 0))
            except (TypeError, ValueError):
                used = 0
        counts[window] = used
    return counts


def consume(
    platform: str,
    count: int = 1,
    now: Optional[datetime] = None,
) -> Dict[str, int]:
    """Reserve ``count`` request(s) for ``platform``, or raise QuotaExceeded.

    Returns the updated counts per window. Call this immediately before each
    HTTP request so failed requests are counted too (the conservative choice).
    """
    limits = DEFAULT_LIMITS.get(platform, {})
    if not limits:
        return {}
    amount = max(1, int(count))
    windows = _windows(_utc(now))
    with _LOCK:
        state = load_usage()
        counts = _current_counts(state.get(platform), windows, limits)
        for window, limit in limits.items():
            active_limit = limit_for(platform, window)
            used = counts[window]
            if used + amount > active_limit:
                name = _PLATFORM_NAMES.get(platform, platform.title())
                env_name = LIMIT_ENV_VARS.get(platform, {}).get(window, "")
                raise QuotaExceeded(
                    "Local quota guard: %s %s limit reached (%d/%d) — %s. Adjust %s to change."
                    % (name, _WINDOW_LABELS[window], used, active_limit, _WINDOW_RESETS[window], env_name)
                )
        updated: Dict[str, Any] = {}
        for window in limits:
            updated[window] = {"key": windows[window], "count": counts[window] + amount}
        state[platform] = updated
        _save_usage(state)
        return {window: updated[window]["count"] for window in limits}
