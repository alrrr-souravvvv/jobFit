"""Local configuration and optional API credentials.

Keyed sources (Adzuna India, Jooble India) read their keys from environment
variables, falling back to a gitignored ``.env`` file in the project root.
Values are never logged, rendered, or stored in the snapshot. Error messages
pass through :func:`redact_secrets` so a key cannot leak through a URL echoed
by an HTTP library.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, Mapping, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

ADZUNA_APP_ID_ENV = "ADZUNA_APP_ID"
ADZUNA_APP_KEY_ENV = "ADZUNA_APP_KEY"
JOOBLE_API_KEY_ENV = "JOOBLE_API_KEY"

# Platform name (SourceSpec.platform) -> required environment variable names.
CREDENTIAL_ENV_VARS: Dict[str, Tuple[str, ...]] = {
    "adzuna": (ADZUNA_APP_ID_ENV, ADZUNA_APP_KEY_ENV),
    "jooble": (JOOBLE_API_KEY_ENV,),
}


def parse_env_file(path: Optional[Path] = None) -> Dict[str, str]:
    """Parse ``KEY=VALUE`` lines from a .env file. A missing file returns ``{}``."""
    target = Path(path) if path is not None else ENV_FILE
    try:
        text = target.read_text(encoding="utf-8")
    except OSError:
        return {}
    values: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1].strip()
        else:
            # Drop an unquoted trailing comment (" # ...").
            comment = value.find(" #")
            if comment >= 0:
                value = value[:comment].rstrip()
        if value:
            values[key] = value
    return values


def load_env(
    environ: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> Dict[str, str]:
    """Return environment values with .env entries as fallback.

    Real environment variables win over the file, so a key exported in the
    shell overrides the local .env file. The file is read on every call so
    editing it takes effect on the next refresh without a restart.
    """
    base: Dict[str, str] = dict(os.environ if environ is None else environ)
    for key, value in parse_env_file(env_file).items():
        if not (base.get(key) or "").strip():
            base[key] = value
    return base


def credentials_for(
    platform: str,
    environ: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> Tuple[str, ...]:
    """Return the credential values required by ``platform`` (empty strings when missing)."""
    names = CREDENTIAL_ENV_VARS.get(platform, ())
    if not names:
        return ()
    values = load_env(environ, env_file)
    return tuple((values.get(name) or "").strip() for name in names)


def credentials_configured(
    platform: str,
    environ: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> bool:
    """True when every environment variable required by ``platform`` has a value."""
    values = credentials_for(platform, environ, env_file)
    return bool(values) and all(values)


def secret_values(
    environ: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> Tuple[str, ...]:
    """Every configured credential value, for redaction. Never display these."""
    values = load_env(environ, env_file)
    secrets = []
    for names in CREDENTIAL_ENV_VARS.values():
        for name in names:
            value = (values.get(name) or "").strip()
            if value:
                secrets.append(value)
    return tuple(secrets)


def redact_secrets(text: str, extra: Sequence[str] = ()) -> str:
    """Replace any configured (or explicitly supplied) credential value in ``text``."""
    if not text:
        return ""
    result = str(text)
    candidates = [value for value in list(secret_values()) + list(extra) if value]
    for value in sorted(set(candidates), key=len, reverse=True):
        result = result.replace(value, "[redacted]")
    return result
