"""User-driven cursor calibration for future tooltip observation.

Calibration only records the current pointer location. It never moves or clicks
the mouse and does not trigger a tooltip scan.
"""
import json
from pathlib import Path
from town_state import _atomic_json_write


def save_cursor_calibration(path, x, y, observed_at=None):
    try:
        x, y = int(x), int(y)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Cursor coordinates must be integers.") from exc
    if x < 0 or y < 0:
        raise ValueError("Cursor coordinates must be non-negative screen positions.")
    from datetime import datetime
    payload = {
        "screen_x": x,
        "screen_y": y,
        "observed_at": observed_at or datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "user_pressed_f9_while_hovering",
        "behavior": "position_recorded_only_no_mouse_movement_or_click",
    }
    _atomic_json_write(path, payload)
    return payload


def load_cursor_calibration(path):
    path = Path(path)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Saved cursor calibration is unreadable: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("screen_x"), int) or not isinstance(payload.get("screen_y"), int):
        raise ValueError("Saved cursor calibration has invalid coordinates.")
    return payload


def format_cursor_calibration(payload):
    if not payload:
        return "Tooltip calibration: not set — hover over the tooltip target and press F9."
    return (
        f"Tooltip calibration saved at screen position "
        f"({payload['screen_x']}, {payload['screen_y']}) on {payload.get('observed_at', 'unknown time')}. "
        "Position only; no cursor movement, click, or tooltip scan has occurred."
    )
