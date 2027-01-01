from jobfit import config


def test_parse_env_file_reads_simple_quotes_comments_exports_and_ignores_junk(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "\n".join(
            [
                "# comment",
                "",
                "ADZUNA_APP_ID=abc123",
                "export ADZUNA_APP_KEY='key with spaces'",
                'JOOBLE_API_KEY="quoted-key"',
                "INLINE=value # trailing comment",
                "EMPTY=",
                "MALFORMED_LINE",
                "NOT A KEY=v",
                "1BAD=value",
            ]
        ),
        encoding="utf-8",
    )
    values = config.parse_env_file(env)
    assert values == {
        "ADZUNA_APP_ID": "abc123",
        "ADZUNA_APP_KEY": "key with spaces",
        "JOOBLE_API_KEY": "quoted-key",
        "INLINE": "value",
    }


def test_parse_env_file_missing_file_returns_empty(tmp_path):
    assert config.parse_env_file(tmp_path / "missing.env") == {}


def test_load_env_prefers_real_environment_over_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ADZUNA_APP_ID=from-file\nJOOBLE_API_KEY=file-key\n", encoding="utf-8")
    values = config.load_env({"ADZUNA_APP_ID": "from-env", "ADZUNA_APP_KEY": ""}, env)
    assert values["ADZUNA_APP_ID"] == "from-env"
    assert values["ADZUNA_APP_KEY"] == ""
    assert values["JOOBLE_API_KEY"] == "file-key"


def test_credentials_configured_requires_every_variable(tmp_path):
    env_file = tmp_path / "empty.env"
    assert config.credentials_configured("adzuna", {}, env_file) is False
    assert config.credentials_for("adzuna", {"ADZUNA_APP_ID": "id"}, env_file) == ("id", "")
    assert config.credentials_configured("adzuna", {"ADZUNA_APP_ID": "id", "ADZUNA_APP_KEY": "key"}, env_file) is True
    assert config.credentials_configured("jooble", {"JOOBLE_API_KEY": "k"}, env_file) is True
    assert config.credentials_configured("unknown", {}, env_file) is False
    assert config.credentials_for("unknown", {}, env_file) == ()


def test_redact_secrets_removes_configured_and_extra_values(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "app-id-secret")
    monkeypatch.setenv("ADZUNA_APP_KEY", "app-key-secret")
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-secret")
    text = (
        "GET https://api.adzuna.com?app_id=app-id-secret&app_key=app-key-secret "
        "POST /api/jooble-secret?again=app-key-secret&extra=extra-secret"
    )
    redacted = config.redact_secrets(text, extra=("extra-secret",))
    for secret in ("app-id-secret", "app-key-secret", "jooble-secret", "extra-secret"):
        assert secret not in redacted
    assert redacted.count("[redacted]") == 5
    assert config.redact_secrets("") == ""
    assert config.redact_secrets(None) == ""  # type: ignore[arg-type]


def test_env_file_is_read_when_present(monkeypatch, tmp_path):
    fake_env = tmp_path / ".env"
    fake_env.write_text("JOOBLE_API_KEY=file-key\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_FILE", fake_env)
    assert config.credentials_for("jooble") == ("file-key",)
    assert config.credentials_configured("adzuna") is False
