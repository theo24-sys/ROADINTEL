"""Shared local-source provenance helpers."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_acquisition_time(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(
            "acquisition timestamp must be a valid ISO-8601 datetime"
        ) from error
    if parsed.tzinfo is None:
        raise ValueError("acquisition timestamp must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()
