from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from jobfit import config, quota

UTC = timezone.utc


def test_consume_tracks_all_adzuna_windows_and_persists():
    moment = datetime(2027, 1, 1, 10, 0, tzinfo=UTC)
    counts = quota.consume("adzuna", now=moment)
    assert counts["minute"] == 1 and counts["day"] == 1 and counts["week"] == 1 and counts["month"] == 1
    quota.consume("adzuna", now=moment)

    usage = quota.load_usage()
    assert usage["adzuna"]["minute"] == {"key": "2027-01-01T10:00", "count": 2}
    assert usage["adzuna"]["day"] == {"key": "2027-01-01", "count": 2}
    assert usage["adzuna"]["month"] == {"key": "2027-01", "count": 2}
    assert set(usage["adzuna"]) == {"minute", "day", "week", "month"}


def test_jooble_uses_daily_budget_only():
    quota.consume("jooble", now=datetime(2027, 1, 1, 23, 59, tzinfo=UTC))
    usage = quota.load_usage()
    assert list(usage["jooble"]) == ["day"]
    assert usage["jooble"]["day"] == {"key": "2027-01-01", "count": 1}


def test_windows_roll_over_independently():
    start = datetime(2027, 1, 1, 10, 0, tzinfo=UTC)
    quota.consume("adzuna", now=start)
    quota.consume("adzuna", now=start + timedelta(minutes=1))
    counts = {w: slot["count"] for w, slot in quota.load_usage()["adzuna"].items()}
    assert counts == {"minute": 1, "day": 2, "week": 2, "month": 2}

    # A new day resets the day counter but not the week/month counters.
    quota.consume("adzuna", now=start + timedelta(days=1))
    counts = {w: slot["count"] for w, slot in quota.load_usage()["adzuna"].items()}
    assert counts == {"minute": 1, "day": 1, "week": 3, "month": 3}

    # A new month resets day and month (and the week if it changed).
    quota.consume("adzuna", now=datetime(2027, 2, 1, 9, 0, tzinfo=UTC))
    usage = quota.load_usage()["adzuna"]
    assert usage["day"] == {"key": "2027-02-01", "count": 1}
    assert usage["month"] == {"key": "2027-02", "count": 1}


def test_jooble_daily_limit_blocks_before_exceeding(monkeypatch):
    monkeypatch.setenv("JOOBLE_DAILY_LIMIT", "3")
    moment = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    for _ in range(3):
        quota.consume("jooble", now=moment)

    with pytest.raises(quota.QuotaExceeded) as info:
        quota.consume("jooble", now=moment)
    message = str(info.value)
    assert "Jooble daily limit reached (3/3)" in message
    assert "resets 00:00 UTC" in message
    assert "JOOBLE_DAILY_LIMIT" in message
    assert quota.load_usage()["jooble"]["day"]["count"] == 3

    # The next UTC day starts fresh.
    assert quota.consume("jooble", now=moment + timedelta(days=1)) == {"day": 1}


def test_adzuna_minute_limit_and_rollover(monkeypatch):
    monkeypatch.setenv("ADZUNA_PER_MINUTE_LIMIT", "2")
    moment = datetime(2027, 1, 1, 12, 0, 5, tzinfo=UTC)
    quota.consume("adzuna", now=moment)
    quota.consume("adzuna", now=moment)

    with pytest.raises(quota.QuotaExceeded) as info:
        quota.consume("adzuna", now=moment + timedelta(seconds=10))
    message = str(info.value)
    assert "Adzuna per-minute limit reached (2/2)" in message
    assert "ADZUNA_PER_MINUTE_LIMIT" in message
    assert quota.consume("adzuna", now=moment + timedelta(minutes=1))["minute"] == 1


def test_adzuna_daily_weekly_and_monthly_limits(monkeypatch):
    monkeypatch.setenv("ADZUNA_DAILY_LIMIT", "2")
    monday = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
    quota.consume("adzuna", now=monday)
    quota.consume("adzuna", now=monday + timedelta(minutes=1))
    with pytest.raises(quota.QuotaExceeded, match="daily limit reached"):
        quota.consume("adzuna", now=monday + timedelta(minutes=2))

    monkeypatch.setenv("ADZUNA_DAILY_LIMIT", "50")
    monkeypatch.setenv("ADZUNA_WEEKLY_LIMIT", "3")
    quota.consume("adzuna", now=monday + timedelta(days=1))
    with pytest.raises(quota.QuotaExceeded, match="weekly limit reached"):
        quota.consume("adzuna", now=monday + timedelta(days=2))

    monkeypatch.setenv("ADZUNA_WEEKLY_LIMIT", "50")
    monkeypatch.setenv("ADZUNA_MONTHLY_LIMIT", "4")
    quota.consume("adzuna", now=monday + timedelta(days=8))  # new week, same month
    with pytest.raises(quota.QuotaExceeded, match="monthly limit reached"):
        quota.consume("adzuna", now=monday + timedelta(days=9))


@pytest.mark.parametrize("raw", ["", "abc", "0", "-5"])
def test_invalid_limit_override_falls_back_to_default(monkeypatch, raw):
    monkeypatch.setenv("JOOBLE_DAILY_LIMIT", raw)
    monkeypatch.setenv("ADZUNA_DAILY_LIMIT", raw)
    assert quota.limit_for("jooble", "day") == 100
    assert quota.limit_for("adzuna", "day") == 200


def test_limits_can_come_from_dotenv(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("JOOBLE_DAILY_LIMIT=7\nADZUNA_MONTHLY_LIMIT=50\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_FILE", env_file)
    assert quota.limit_for("jooble", "day") == 7
    assert quota.limit_for("adzuna", "month") == 50
    assert quota.limit_for("adzuna", "day") == 200


def test_default_limits_stay_within_free_tiers():
    assert quota.DEFAULT_LIMITS["jooble"] == {"day": 100}
    assert quota.DEFAULT_LIMITS["adzuna"] == {"minute": 20, "day": 200, "week": 900, "month": 2400}


def test_corrupt_or_missing_ledger_is_treated_as_empty():
    quota.USAGE_FILE.write_text("{not json", encoding="utf-8")
    assert quota.load_usage() == {}
    assert quota.consume("jooble") == {"day": 1}
    assert json.loads(quota.USAGE_FILE.read_text(encoding="utf-8"))["jooble"]["day"]["count"] == 1


def test_ledger_never_stores_credentials(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "secret-app-id-value")
    monkeypatch.setenv("ADZUNA_APP_KEY", "secret-app-key-value")
    monkeypatch.setenv("JOOBLE_API_KEY", "secret-jooble-key-value")
    quota.consume("adzuna")
    quota.consume("jooble")
    text = quota.USAGE_FILE.read_text(encoding="utf-8")
    assert "secret-" not in text


def test_concurrent_consume_never_exceeds_limit(monkeypatch):
    monkeypatch.setenv("JOOBLE_DAILY_LIMIT", "5")
    successes = []
    lock = threading.Lock()

    def worker():
        try:
            quota.consume("jooble")
            with lock:
                successes.append(1)
        except quota.QuotaExceeded:
            pass

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(successes) == 5
    assert quota.load_usage()["jooble"]["day"]["count"] == 5


def test_unknown_platform_is_a_noop():
    assert quota.consume("unknown-source") == {}
    assert quota.load_usage() == {}
