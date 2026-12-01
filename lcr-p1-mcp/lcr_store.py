"""Disk persistence for the LCR-P1 measurement history.

A light cache: at most `max` measurements are kept, as a single JSON file with a
versioned envelope. The file mirrors the in-RAM deque so the history survives a
restart of the MCP server (e.g. closing and reopening Kiro). Only correctly detected
components are stored: `Unknown/No Component` (bad contacts) and progress screens are
not. No SVG is stored (the card is re-rendered on demand). At load, the server re-applies
its current rules to older records (drops unstorable ones, recomputes derived blocks).

File shape:
    { "version": 1, "max": 200, "next_id": 20, "measurements": [ <record>, ... ] }

`next_id` (optional, absent in older files) keeps ids unique across a restart even
after the newest records were deleted or the history was cleared.

Each <record> is exactly what the server builds (id, timestamp, type, pins, error,
fields, display, optional interpretation and plausibility) plus the user-declared `part_number` and
`note` (null until set). Records are oldest-first.
"""
import json
import os
import tempfile

SCHEMA_VERSION = 1


def load(path, max_items):
    """Return (measurements, next_id). Missing/unreadable file -> ([], 1).

    measurements is a list of record dicts, oldest-first, capped to the last max_items.
    next_id is one past the highest id seen, or the stored `next_id` if higher, so ids
    stay unique across a restart.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError, OSError):
        return [], 1
    records = data.get("measurements") if isinstance(data, dict) else None
    if not isinstance(records, list):
        return [], 1
    # keep only well-formed records with an int id
    records = [r for r in records if isinstance(r, dict) and isinstance(r.get("id"), int)]
    records = records[-max_items:]
    next_id = (max((r["id"] for r in records), default=0)) + 1
    stored = data.get("next_id")
    if isinstance(stored, int) and stored > next_id:
        next_id = stored
    return records, next_id


def save(path, measurements, max_items, next_id=None):
    """Atomically write the last max_items measurements to path (versioned envelope)."""
    payload = {
        "version": SCHEMA_VERSION,
        "max": max_items,
    }
    if next_id is not None:
        payload["next_id"] = next_id
    payload["measurements"] = list(measurements)[-max_items:]
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    # Write to a temp file in the same dir, then replace, so a crash never truncates the file.
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".lcr_history_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
