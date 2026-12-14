"""Local OCR output-quality telemetry; confidence is not semantic correctness."""
import json
from datetime import datetime
from pathlib import Path


def build_quality_record(result, hud_text, resources_text, observed_at=None):
    scores = []
    if result is not None and getattr(result, "scores", None) is not None:
        for value in result.scores:
            try:
                score = float(value)
            except (TypeError, ValueError):
                continue
            if 0.0 <= score <= 1.0:
                scores.append(score)
    scores.sort()
    count = len(getattr(result, "txts", None) or []) if result is not None else 0
    average = sum(scores) / len(scores) if scores else None
    if scores:
        middle = len(scores) // 2
        median = scores[middle] if len(scores) % 2 else (scores[middle - 1] + scores[middle]) / 2
    else:
        median = None
    hud = str(hud_text or "")
    resources = str(resources_text or "")
    hud_readable = any(
        marker in hud and hud.split(marker, 1)[1].splitlines()[0].strip() not in ("", "—", "-")
        for marker in ("IN-GAME DATE:", "POPULATION:", "TREASURY:")
    )
    return {
        "observed_at": observed_at or datetime.now().astimezone().isoformat(timespec="seconds"),
        "recognized_items": count,
        "scored_items": len(scores),
        "average_confidence": round(average, 4) if average is not None else None,
        "median_confidence": round(median, 4) if median is not None else None,
        "low_confidence_items": sum(score < 0.6 for score in scores),
        "hud_readable": bool(hud_readable),
        "resources_readable": "RESOURCE TABLE: detected" in resources,
    }


def append_quality_record(path, record, limit=100):
    path = Path(path)
    try:
        history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        if not isinstance(history, list):
            history = []
    except (OSError, ValueError):
        history = []
    history.append(dict(record))
    history = history[-max(1, int(limit)):]
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return history


def format_quality_history(history):
    if not history:
        return "OCR QUALITY: waiting for first scan."
    latest = history[-1]
    average = latest.get("average_confidence")
    median = latest.get("median_confidence")
    avg_text = f"{average:.0%}" if isinstance(average, (int, float)) else "n/a"
    median_text = f"{median:.0%}" if isinstance(median, (int, float)) else "n/a"
    recent = history[-100:]
    hud_scans = sum(bool(item.get("hud_readable")) for item in recent)
    resource_scans = sum(bool(item.get("resources_readable")) for item in recent)
    confidence_values = [
        float(item["average_confidence"])
        for item in recent
        if isinstance(item.get("average_confidence"), (int, float))
    ]
    window_confidence = (
        f"{sum(confidence_values) / len(confidence_values):.0%}"
        if confidence_values else "n/a"
    )
    lines = [
        f"OCR QUALITY — {len(history)} scans retained; latest {latest.get('observed_at', 'unknown')}",
        f"Recognized text: {latest.get('recognized_items', 0)} | scored: {latest.get('scored_items', 0)} | low confidence (<60%): {latest.get('low_confidence_items', 0)}",
        f"Latest confidence: average {avg_text} | median {median_text}",
        f"Last {len(recent)} scans: HUD readable {hud_scans}/{len(recent)} | resource table readable {resource_scans}/{len(recent)}",
        f"Mean per-scan OCR confidence across available scans: {window_confidence}",
        f"Latest parsers: HUD {'readable' if latest.get('hud_readable') else 'not readable'} | resources {'readable' if latest.get('resources_readable') else 'not readable'}",
        "OCR confidence measures text recognition only; it is not proof that recognized values or field assignments are correct.",
    ]
    return "\n".join(lines)
