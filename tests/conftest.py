import pytest

from jobfit import config, quota


@pytest.fixture(autouse=True)
def _isolate_optional_api_keys(monkeypatch, tmp_path):
    """Keep tests hermetic: no real .env keys, no keys exported in the shell."""
    for name in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "JOOBLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for names in quota.LIMIT_ENV_VARS.values():
        for name in names.values():
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "jobfit-test-missing.env")
    monkeypatch.setattr(quota, "USAGE_FILE", tmp_path / "jobfit-test-usage.json")
