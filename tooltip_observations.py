"""Evidence-preserving storage for user-requested tooltip-area OCR scans."""
import json
from datetime import datetime
from pathlib import Path

def extract_near_cursor(result, calibration, screen_size, analysis_size, radius_x=520, radius_y=340, min_confidence=0.35):
    """Map OCR boxes to screen pixels and retain tokens near the calibrated cursor."""
    if not calibration or not result or not getattr(result, "txts", None) or getattr(result, "boxes", None) is None:
        return []
    screen_w, screen_h = screen_size
    analysis_w, analysis_h = analysis_size
    if not screen_w or not screen_h or not analysis_w or not analysis_h:
        return []
    sx, sy = screen_w / analysis_w, screen_h / analysis_h
    target_x, target_y = calibration.get("screen_x"), calibration.get("screen_y")
    found = []
    for i, value in enumerate(result.txts):
        if i >= len(result.boxes) or not str(value).strip():
            continue
        box = result.boxes[i]
        x = sum(float(point[0]) for point in box) / 4 * sx
        y = sum(float(point[1]) for point in box) / 4 * sy
        score = float(result.scores[i]) if result.scores and i < len(result.scores) else 0.0
        if score < min_confidence or abs(x-target_x) > radius_x or abs(y-target_y) > radius_y:
            continue
        found.append({"text": str(value).strip()[:240], "screen_x": round(x), "screen_y": round(y),
                      "confidence": round(score, 4), "offset_x": round(x-target_x), "offset_y": round(y-target_y)})
    return sorted(found, key=lambda item: (item["screen_y"], item["screen_x"]))

def append_tooltip_observation(path, calibration, tokens, observed_at=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "observed_at": observed_at or datetime.now().astimezone().isoformat(timespec="seconds"),
        "calibration": {"screen_x": calibration.get("screen_x"), "screen_y": calibration.get("screen_y"),
                        "calibrated_at": calibration.get("observed_at")},
        "region": "within 520 screen pixels horizontally and 340 vertically of user-calibrated cursor",
        "tokens": tokens[:100], "classification": "unverified_tooltip_area_ocr",
        "note": "Nearby OCR text only; not proven to be tooltip content or a game mechanic.",
    }
    with path.open("a", encoding="utf-8") as target:
        target.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record

def format_tooltip_observation(record):
    if not record:
        return "TOOLTIP AREA: no manual scan recorded."
    lines = [f"TOOLTIP-AREA SCAN [{record.get('observed_at', 'unknown time')}]",
             "UNVERIFIED nearby OCR — not confirmed tooltip text."]
    tokens = record.get("tokens") or []
    if tokens:
        for item in tokens[:30]:
            confidence = item.get("confidence", 0)
            dx, dy = item.get("offset_x", 0), item.get("offset_y", 0)
            lines.append(f"- {item['text']} [{confidence:.0%}; offset {dx:+d}, {dy:+d}]")
    else:
        lines.append("No readable OCR tokens were found in the calibrated region.")
    return "\n".join(lines)
