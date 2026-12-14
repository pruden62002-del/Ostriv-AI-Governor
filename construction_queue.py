"""Evidence-aware construction queue snapshot primitives.

No OCR layout assumptions live here. Callers must provide independently
classified rows; unclassified text remains unclassified and empty scans never
mean that the queue is empty.
"""
import json
from pathlib import Path
from town_state import _atomic_json_write, _freshness

VALID_STATES = {"active", "paused", "unclassified"}


def normalize_queue_observation(rows, observed_at, source="manual_or_calibrated_ocr"):
    normalized = []
    for row in rows or []:
        text = str(row.get("text", "")).strip()
        state = str(row.get("state", "unclassified")).lower()
        if not text:
            continue
        if state not in VALID_STATES:
            state = "unclassified"
        confidence = row.get("confidence")
        try:
            confidence = float(confidence) if confidence is not None else None
        except (TypeError, ValueError):
            confidence = None
        if confidence is not None:
            confidence = max(0.0, min(1.0, confidence))
        normalized.append({
            "text": text[:180],
            "state": state,
            "confidence": confidence,
        })
    counts = {key: sum(row["state"] == key for row in normalized) for key in VALID_STATES}
    return {
        "observed_at": observed_at,
        "source": str(source)[:80],
        "rows": normalized[:50],
        "counts": counts,
        "complete": bool(normalized) and all(row["state"] != "unclassified" for row in normalized),
    }


def update_construction_queue(path, rows=None, observed_at=None, source="manual_or_calibrated_ocr"):
    path = Path(path)
    try:
        previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        previous = {}
    if rows is None:
        return previous or {
            "status": "not_observed", "observed_at": None, "rows": [],
            "counts": {"active": 0, "paused": 0, "unclassified": 0},
            "complete": False,
        }
    observation = normalize_queue_observation(rows, observed_at, source)
    # An empty or ambiguous OCR pass cannot erase the last useful queue view.
    if not observation["rows"] or not observation["complete"]:
        if previous:
            previous["last_incomplete_scan_at"] = observed_at
            previous["last_incomplete_scan_rows"] = observation["rows"]
            _atomic_json_write(path, previous)
            return previous
        observation["status"] = "unclassified"
    else:
        observation["status"] = "observed"
    _atomic_json_write(path, observation)
    return observation


def format_construction_queue(state, now=None):
    if not state or state.get("status") == "not_observed":
        return (
            "CONSTRUCTION QUEUE: NOT YET OBSERVED\n"
            "Active and paused project rows are not yet calibrated. No queue state is assumed."
        )
    age = _freshness(state.get("observed_at"), now)
    counts = state.get("counts", {})
    lines = [
        f"CONSTRUCTION QUEUE [{age}] — {state.get('status', 'unknown').upper()}",
        f"Active: {counts.get('active', 0)} | Paused: {counts.get('paused', 0)} | "
        f"Unclassified: {counts.get('unclassified', 0)}",
    ]
    for row in state.get("rows", []):
        confidence = row.get("confidence")
        confidence_text = f", OCR confidence {confidence:.0%}" if confidence is not None else ""
        lines.append(f"- {row.get('state', 'unclassified').upper()}: {row.get('text', '')}{confidence_text}")
    if state.get("last_incomplete_scan_at"):
        lines.append(f"Last incomplete scan: {state['last_incomplete_scan_at']} (previous complete view retained)")
    lines.append(
        "A queue view is complete only when every supplied row is classified. "
        "This model does not infer queue rows from general OCR or resume projects."
    )
    return "\n".join(lines)
