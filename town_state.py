"""Persistent, evidence-aware town snapshot for Ostriv AI Governor.

This module stores observations; it does not infer unobserved game mechanics or
issue game actions. Unknown values remain unknown and each section has its own
last-observed timestamp.
"""
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path


def _number(value):
    value = str(value or "").strip().replace(",", "")
    if value in ("", "—", "-"):
        return None
    try:
        return int(value) if re.fullmatch(r"\d+", value) else float(value)
    except ValueError:
        return None


def parse_hud_fields(hud_text):
    text = str(hud_text or "")
    date_match = re.search(r"IN-GAME DATE:\s*([A-Za-z]+)\s+(\d{4})", text, re.I)
    population_match = re.search(r"POPULATION:\s*([\d,]+)", text, re.I)
    treasury_match = re.search(r"TREASURY:\s*([\d,]+(?:\.\d+)?)", text, re.I)
    return {
        "game_date": f"{date_match.group(1).title()} {date_match.group(2)}" if date_match else None,
        "population": _number(population_match.group(1)) if population_match else None,
        "treasury": _number(treasury_match.group(1)) if treasury_match else None,
    }


def _atomic_json_write(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(payload, target, ensure_ascii=False, indent=2)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def update_town_state(path, hud_text="", trade_text="", resource_snapshot=None,
                      events=None, observed_at=None):
    """Merge one scan into the last known town state without erasing unknowns."""
    path = Path(path)
    now = observed_at or datetime.now().astimezone().isoformat(timespec="seconds")
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                state = {}
        except (OSError, ValueError):
            state = {}
    else:
        state = {}

    state.setdefault("schema_version", 1)
    state.setdefault("game", "Ostriv")
    state.setdefault("fields", {})
    fields = state["fields"]
    state.setdefault("changes", [])
    hud = parse_hud_fields(hud_text)
    for key, value in hud.items():
        if value is None:
            continue
        previous = fields.get(key, {}).get("value")
        if previous is not None and previous != value:
            change = {
                "field": key, "from": previous, "to": value,
                "observed_at": now,
                "game_date": hud.get("game_date") or fields.get("game_date", {}).get("value"),
            }
            if isinstance(previous, (int, float)) and isinstance(value, (int, float)):
                change["delta"] = value - previous
            state["changes"].append(change)
        fields[key] = {"value": value, "observed_at": now, "source": "top_hud_ocr"}
    state["changes"] = state["changes"][-100:]

    if trade_text and "not detected" not in trade_text.lower():
        state["trade"] = {"summary": str(trade_text)[:2000], "observed_at": now}
    elif "trade" not in state:
        state["trade"] = {"summary": "Not observed", "observed_at": None}

    resources = resource_snapshot or []
    expected = {"Stored", "Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished"}
    valid_rows = [
        item for item in resources
        if len(set((item.get("values") or {}).keys()) & expected) >= 6
    ]
    if valid_rows:
        state["resources"] = {
            "items": valid_rows,
            "resource_count": len(valid_rows),
            "observed_at": now,
            "source": "resources_panel_ocr",
        }
    elif "resources" not in state:
        state["resources"] = {"items": [], "resource_count": 0, "observed_at": None,
                              "source": "not_yet_observed"}

    if events is not None:
        state["events"] = {
            "items": [
                {"category": item.get("category", "UNKNOWN"),
                 "severity": item.get("severity", "INFO"),
                 "text": str(item.get("text", ""))[:180]}
                for item in events[:30]
            ],
            "observed_at": now,
        }
    else:
        state.setdefault("events", {"items": [], "observed_at": None})

    state["last_scan_at"] = now
    _atomic_json_write(path, state)
    return state


def format_town_state(state):
    fields = state.get("fields", {})
    def show(name):
        item = fields.get(name)
        return str(item.get("value")) if item and item.get("value") is not None else "Unknown"
    resources = state.get("resources", {})
    events = state.get("events", {})
    trade = state.get("trade", {})
    changes = state.get("changes", [])
    lines = [
        "PERSISTENT TOWN STATE — observed data only",
        f"Game date: {show('game_date')}",
        f"Population: {show('population')}",
        f"Treasury: {show('treasury')}",
        f"Resource rows: {resources.get('resource_count', 0)} "
        f"(last observed: {resources.get('observed_at') or 'never'})",
        f"Trade: {trade.get('summary', 'Not observed')}",
        f"Current detected events: {len(events.get('items', []))} "
        f"(last observed: {events.get('observed_at') or 'never'})",
        f"Last scan: {state.get('last_scan_at') or 'never'}",
        "Missing fields are unknown, not zero. This snapshot does not control the game.",
    ]
    if changes:
        lines.append("RECENT HUD CHANGES:")
        for item in changes[-5:]:
            delta = item.get("delta")
            if isinstance(delta, (int, float)):
                delta_text = f" ({delta:+,})" if isinstance(delta, int) else f" ({delta:+,.2f})"
            else:
                delta_text = ""
            lines.append(f"- {item.get('field')}: {item.get('from')} -> {item.get('to')}{delta_text}")
    else:
        lines.append("Recent HUD changes: waiting for a second distinct observation.")
    lines.append("Missing fields are unknown, not zero. Changes are scan-to-scan observations, not rates. This snapshot does not control the game.")
    return "\n".join(lines)
