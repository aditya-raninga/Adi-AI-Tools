"""Reads keys from a local .env file only.

Keys are deliberately NOT taken from the wider shell environment, so a key set
for some other project on this computer is never picked up by accident.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterable


def ensure_private_dir(path: Path) -> Path:
    """Create a directory readable only by the current user (including if it already exists)."""
    import os

    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def write_private_bytes(path: Path, data: bytes) -> None:
    """Atomically write local business data with owner-only permissions."""
    import os
    import secrets

    path = Path(path)
    ensure_private_dir(path.parent)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def load_env(folders: Iterable[Path]) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for folder in folders:
        path = Path(folder) / ".env"
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip().removeprefix("export ").strip()
            value = value.strip().strip('"').strip("'")
            if key and value and key not in values:
                values[key] = value
    return values


def save_secrets(path: Path, values: Dict[str, str]) -> None:
    """Adds or replaces KEY=value lines in the .env file, keeping every other line, readable only by this user (600).
    An empty value removes that key. Values are never logged or returned to the browser."""
    import os
    import re

    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    names = set(values)
    kept = [ln for ln in lines if not any(re.match(rf"\s*(export\s+)?{re.escape(k)}\s*=", ln) for k in names)]
    for key, value in values.items():
        value = (value or "").replace("\n", "").replace("\r", "").strip()
        if value:
            kept.append(f"{key}={value}")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(kept) + ("\n" if kept else ""))
    os.chmod(path, 0o600)


def save_private(path: Path, text: str) -> None:
    """Writes a sign-in token so only your user account can read it (file mode 600), also when the file already existed."""
    import os

    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o600)
