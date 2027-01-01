"""Load and save the cached job snapshot."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Optional, Union

from .models import Snapshot

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT_PATH = PROJECT_ROOT / "data" / "jobs_snapshot.json"

PathLike = Union[str, Path]


def resolve_snapshot_path(path: Optional[PathLike] = None) -> Path:
    """Resolve the snapshot location (explicit argument > env var > default)."""
    if path is not None:
        return Path(path).expanduser()
    env_path = os.environ.get("JOBFIT_SNAPSHOT_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_SNAPSHOT_PATH


def load_snapshot(path: Optional[PathLike] = None) -> Snapshot:
    """Load the cached snapshot; return an empty Snapshot if missing or corrupt."""
    target = resolve_snapshot_path(path)
    try:
        with target.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return Snapshot(fetched_at="", jobs=[], sources={})
    if not isinstance(data, dict):
        return Snapshot(fetched_at="", jobs=[], sources={})
    try:
        return Snapshot.from_dict(data)
    except (TypeError, ValueError, KeyError):
        return Snapshot(fetched_at="", jobs=[], sources={})


def save_snapshot(snapshot: Snapshot, path: Optional[PathLike] = None) -> Path:
    """Atomically write the snapshot as compact UTF-8 JSON."""
    target = resolve_snapshot_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot.to_dict(), ensure_ascii=False, separators=(",", ":"))
    fd, temp_name = tempfile.mkstemp(
        prefix=".jobfit-snapshot-",
        suffix=".tmp",
        dir=str(target.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            try:
                os.unlink(temp_name)
            except OSError:
                pass
    return target
