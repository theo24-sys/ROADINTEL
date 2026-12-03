"""Deterministic hashing helpers for captured source-response bundles."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable


RESPONSE_BUNDLE_HASH_ALGORITHM = (
    "sha256 of canonical JSON descriptors (ordered filename, byte size, file sha256)"
)


def response_bundle_descriptors(
    artifacts: Iterable[tuple[str, bytes]],
) -> list[dict[str, Any]]:
    return [
        {
            "filename": filename,
            "size_bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
        }
        for filename, body in artifacts
    ]


def response_bundle_sha256(artifacts: Iterable[tuple[str, bytes]]) -> str:
    descriptors = response_bundle_descriptors(artifacts)
    canonical_json = json.dumps(
        descriptors,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical_json).hexdigest()
