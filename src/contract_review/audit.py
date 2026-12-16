"""Append-only, hash-chained audit log. Each entry carries the hash of the one before it,
so editing or deleting a past entry breaks every hash after it.

Stored: hashes of the contract and prompts, playbook version, models, decisions, token usage.
Not stored: contract text, client names, the redaction map.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _last_hash(path: Path) -> str:
    if not path.exists():
        return GENESIS
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return json.loads(lines[-1])["hash"] if lines else GENESIS


def append(path: Path, event: dict) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **event, "prev_hash": _last_hash(path)}
    entry["hash"] = _digest(entry)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def verify(path: Path) -> tuple[bool, str]:
    prev = GENESIS
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        entry = json.loads(line)
        claimed = entry.pop("hash")
        if entry["prev_hash"] != prev:
            return False, f"entry {n}: chain broken (prev_hash does not match entry {n - 1})"
        if _digest(entry) != claimed:
            return False, f"entry {n}: contents changed after writing"
        prev = claimed
    return True, "chain intact"
