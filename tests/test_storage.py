import json

from jobfit.models import Job, Snapshot
from jobfit.storage import (
    DEFAULT_SNAPSHOT_PATH,
    load_snapshot,
    resolve_snapshot_path,
    save_snapshot,
)


def sample_snapshot() -> Snapshot:
    return Snapshot(
        fetched_at="2026-12-30T01:00:00Z",
        jobs=[
            Job(
                id="abc123",
                source="Greenhouse · Groww",
                title="Data Analyst",
                company="Groww",
                location="Bengaluru, India",
                description="SQL and Python — ₹ competitive.",
                url="https://job-boards.greenhouse.io/groww/jobs/1",
                tags=["Data", "Analytics"],
                published_at="2026-12-16",
                remote=False,
                worldwide=False,
                fetched_at="2026-12-30T01:00:00Z",
            ),
            Job(
                id="def456",
                source="Jobicy",
                title="ML Intern",
                company="Acme",
                location="Anywhere",
                description="Machine learning with Python.",
                url="https://jobicy.com/jobs/2",
                tags=["AI & ML"],
                published_at="2026-12-29",
                remote=True,
                worldwide=True,
                fetched_at="2026-12-30T01:00:00Z",
            ),
        ],
        sources={
            "Greenhouse · Groww": {"ok": True, "count": 1, "error": ""},
            "Jobicy": {"ok": True, "count": 1, "error": ""},
        },
    )


def test_snapshot_roundtrip(tmp_path):
    target = tmp_path / "nested" / "jobs_snapshot.json"
    snapshot = sample_snapshot()

    written = save_snapshot(snapshot, target)
    assert written == target
    assert target.exists()
    assert list(target.parent.glob("*.tmp")) == []

    loaded = load_snapshot(target)
    assert loaded == snapshot
    assert loaded.jobs[0].description.endswith("₹ competitive.")
    assert loaded.sources["Jobicy"]["count"] == 1

    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw["fetched_at"] == "2026-12-30T01:00:00Z"
    assert len(raw["jobs"]) == 2
    # Compact JSON: no pretty-print indentation/newlines inside the payload.
    assert "\n" not in target.read_text(encoding="utf-8")


def test_load_missing_returns_empty_snapshot(tmp_path):
    loaded = load_snapshot(tmp_path / "missing.json")
    assert loaded.fetched_at == ""
    assert loaded.jobs == []
    assert loaded.sources == {}


def test_load_corrupt_or_wrong_shape_returns_empty_snapshot(tmp_path):
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    assert load_snapshot(corrupt).jobs == []

    wrong = tmp_path / "wrong.json"
    wrong.write_text("[1, 2, 3]", encoding="utf-8")
    assert load_snapshot(wrong).fetched_at == ""

    bad_jobs = tmp_path / "bad_jobs.json"
    bad_jobs.write_text('{"fetched_at": "x", "jobs": "oops"}', encoding="utf-8")
    loaded = load_snapshot(bad_jobs)
    assert loaded.jobs == []
    assert loaded.fetched_at == "x"


def test_resolve_snapshot_path_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBFIT_SNAPSHOT_PATH", raising=False)
    assert resolve_snapshot_path() == DEFAULT_SNAPSHOT_PATH

    env_path = tmp_path / "env-snapshot.json"
    monkeypatch.setenv("JOBFIT_SNAPSHOT_PATH", str(env_path))
    assert resolve_snapshot_path() == env_path

    explicit = tmp_path / "explicit.json"
    assert resolve_snapshot_path(explicit) == explicit
    assert resolve_snapshot_path(str(explicit)) == explicit


def test_save_and_load_respect_env_path(tmp_path, monkeypatch):
    env_path = tmp_path / "custom" / "snapshot.json"
    monkeypatch.setenv("JOBFIT_SNAPSHOT_PATH", str(env_path))
    snapshot = sample_snapshot()

    save_snapshot(snapshot)
    assert env_path.exists()
    assert load_snapshot() == snapshot


def test_job_dict_roundtrip_preserves_attribution_and_accepts_legacy_dicts():
    job = Job(
        id="attr1",
        source="Adzuna · India",
        title="Data Analyst",
        company="Acme",
        location="Pune, India",
        description="Python and SQL",
        url="https://www.adzuna.in/land/ad/1",
        attribution_label="Adzuna",
        attribution_url="https://www.adzuna.in/",
    )
    restored = Job.from_dict(job.to_dict())
    assert restored.attribution_label == "Adzuna"
    assert restored.attribution_url == "https://www.adzuna.in/"

    legacy = dict(job.to_dict())
    legacy.pop("attribution_label")
    legacy.pop("attribution_url")
    old = Job.from_dict(legacy)
    assert old.attribution_label == ""
    assert old.attribution_url == ""
