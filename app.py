import sys
import os
import json
import time
import threading
import zipfile
from datetime import datetime
from pathlib import Path

import mss
import numpy as np
from PIL import Image, ImageQt
from rapidocr import RapidOCR
from ocr_stability import OCRStabilityTracker
from ocr_geometry import normalized_box_center, prepare_ocr_image
from decision_engine import build_town_review, format_town_review
from town_state import update_town_state, format_town_state
from construction_queue import format_construction_queue, update_construction_queue
from pynput import keyboard
from pynput.mouse import Controller as MouseController
from cursor_calibration import format_cursor_calibration, load_cursor_calibration, save_cursor_calibration
from tooltip_observations import extract_near_cursor, append_tooltip_observation, format_tooltip_observation
from knowledge_matcher import load_knowledge_base, match_observed_tokens, format_knowledge_matches, append_knowledge_match_audit
from PySide6.QtCore import Qt, QThread, Signal, QObject
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QTextEdit, QVBoxLayout, QWidget, QFileDialog, QMessageBox, QLineEdit
)

APP_DIR = Path(__file__).resolve().parent
# Keep user data outside the install folder so app updates do not erase it.
LOCAL_DATA_ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
APP_DATA_DIR = LOCAL_DATA_ROOT / "OstrivAIGovernor"
SCREENSHOT_DIR = APP_DATA_DIR / "screenshots"
OBSERVATION_LOG = APP_DATA_DIR / "observations.jsonl"
LEARNING_ANSWERS_FILE = APP_DATA_DIR / "learning_answers.jsonl"
EVENT_HISTORY_FILE = APP_DATA_DIR / "event_history.json"
LEARNING_QUEUE_FILE = APP_DATA_DIR / "learning_queue.json"
TOWN_STATE_FILE = APP_DATA_DIR / "town_state.json"
CONSTRUCTION_QUEUE_FILE = APP_DATA_DIR / "construction_queue.json"
CURSOR_CALIBRATION_FILE = APP_DATA_DIR / "cursor_calibration.json"
TOOLTIP_OBSERVATIONS_FILE = APP_DATA_DIR / "tooltip_observations.jsonl"
KNOWLEDGE_MATCH_AUDIT_FILE = APP_DATA_DIR / "knowledge_match_audit.jsonl"
OCR_STABILITY_FILE = APP_DATA_DIR / "ocr_stability_history.json"
KNOWLEDGE_BASE_FILE = Path(getattr(sys, "_MEIPASS", APP_DIR)) / "knowledge_base.json"
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)


def parse_resource_snapshot(resources_text):
    """Convert the readable resource table into structured data.

    Missing OCR cells stay None; an explicitly detected 0 stays integer zero.
    """
    import re

    snapshot = []
    headers = ["Stored", "Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished"]
    for line in resources_text.splitlines():
        if ":" not in line or line.startswith(("RESOURCE TABLE:", "COLUMNS:", "DETECTED COLUMN CENTERS:")):
            continue
        name, cells_text = line.split(":", 1)
        if "=" not in cells_text:
            continue
        cells = {}
        for cell in cells_text.split(";"):
            if "=" not in cell:
                continue
            column, raw_value = cell.split("=", 1)
            column, raw_value = column.strip(), raw_value.strip()
            if column not in headers:
                continue
            if raw_value in ("—", "-", ""):
                cells[column] = None
            elif raw_value == "∞":
                cells[column] = "infinity"
            elif re.fullmatch(r"\d+", raw_value.replace(",", "")):
                cells[column] = int(raw_value.replace(",", ""))
            else:
                cells[column] = None
        if cells:
            snapshot.append({"resource": name.strip(), "values": cells})
    return snapshot


def analyze_resource_snapshot(snapshot):
    """Produce conservative, evidence-based notes from one observed resource table."""
    if not snapshot:
        return "No resource snapshot available. Open Stats > Resources to analyze stocks."

    spoilage = []
    possible_stockouts = []
    for item in snapshot:
        name = item.get("resource", "Unknown resource")
        values = item.get("values", {})
        stored = values.get("Stored")
        spent = values.get("Spent")
        perished = values.get("Perished")

        if isinstance(perished, int) and perished > 0:
            spoilage.append(f"{name}: {perished:,} perished")
        if stored == 0 and isinstance(spent, int) and spent > 0:
            possible_stockouts.append(f"{name}: 0 stored; {spent:,} spent")

    lines = [f"RESOURCE REVIEW: {len(snapshot)} resources read"]
    if spoilage:
        lines.append(f"SPOILAGE RECORDED ({len(spoilage)}):")
        lines.extend(f"• {entry}" for entry in spoilage[:10])
    else:
        lines.append("No recorded spoilage found in the visible rows.")

    if possible_stockouts:
        lines.append(f"POSSIBLE STOCKOUTS ({len(possible_stockouts)}):")
        lines.extend(f"• {entry}" for entry in possible_stockouts[:10])
    else:
        lines.append("No visible resource has both zero stored and recorded spending.")

    lines.append("These are screening signals, not automatic build/trade decisions. Missing cells remain unknown; stock thresholds and production trends need more observations.")
    return "\n".join(lines)


RESOURCE_TREND_FILE = APP_DATA_DIR / "resource_trends.json"

DIAGNOSTIC_FILES = (
    "town_state.json", "resource_trends.json", "event_history.json",
    "construction_queue.json", "cursor_calibration.json",
    "learning_queue.json", "learning_answers.jsonl", "observations.jsonl",
    "tooltip_observations.jsonl", "knowledge_match_audit.jsonl",
    "ocr_stability_history.json",
)


def create_diagnostic_bundle(source_dir, destination):
    """Export selected text/JSON diagnostics; never include screenshots or executables."""
    source_dir = Path(source_dir)
    destination = Path(destination)
    included = []
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename in DIAGNOSTIC_FILES:
            candidate = source_dir / filename
            if candidate.is_file():
                archive.write(candidate, arcname=f"diagnostics/{filename}")
                included.append(filename)
        manifest = {
            "app": "Ostriv AI Governor",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "included_files": included,
            "excluded": ["screenshots", "game saves", "executables", "configuration secrets"],
            "privacy_note": "OCR logs and town snapshots may contain in-game text and settlement information. Review before sharing.",
        }
        archive.writestr("diagnostics/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return included



def analyze_resource_trends(snapshot, hud_text=""):
    """Compare stocks and cumulative counters with the previous saved observation.

    Counter differences are reported as changes between scans, never as rates.
    Negative cumulative-counter deltas are treated as a possible save/reset
    rather than negative production or consumption.
    """
    if not snapshot:
        return "RESOURCE TRENDS: waiting for a readable resource table."

    # A partial OCR pass must never replace a good baseline. The parser adds a
    # key for every recognized column heading, even when an individual cell is
    # unreadable (None); fewer than six columns means the table itself was not
    # reliably recognized in this scan.
    expected_columns = {"Stored", "Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished"}
    incomplete_rows = [
        item.get("resource", "Unknown") for item in snapshot
        if len(set((item.get("values") or {}).keys()) & expected_columns) < 6
    ]
    if incomplete_rows:
        names = ", ".join(str(name) for name in incomplete_rows[:5])
        return ("RESOURCE TRENDS: incomplete OCR snapshot; previous baseline preserved. "
                f"At least six of eight columns are required per row. Affected rows: {names}")

    try:
        game_date = hud_text.split("IN-GAME DATE:", 1)[1].split("POPULATION:", 1)[0].strip() if "IN-GAME DATE:" in hud_text else ""
        columns = ("Stored", "Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished")
        current = {
            item.get("resource", "Unknown"): {
                column: item.get("values", {}).get(column) for column in columns
            }
            for item in snapshot
        }

        previous = {}
        previous_date = ""
        if RESOURCE_TREND_FILE.exists():
            with RESOURCE_TREND_FILE.open("r", encoding="utf-8") as source:
                saved = json.load(source)
            previous = saved.get("resources", {})
            previous_date = saved.get("game_date", "")

        import re
        def date_key(value):
            match = re.search(r"([A-Za-z]+)\s+(\d{4})", value)
            if not match:
                return None
            months = {name.lower(): index for index, name in enumerate(
                ("January", "February", "March", "April", "May", "June",
                 "July", "August", "September", "October", "November", "December"), 1)}
            month = months.get(match.group(1).lower())
            return (int(match.group(2)), month) if month else None

        old_key, new_key = date_key(previous_date), date_key(game_date)
        if old_key and new_key and new_key < old_key:
            previous = {}

        # A shorter list can mean the player changed resource category or OCR
        # only captured the visible portion of a scrolled table. Do not let a
        # strict subset erase the last complete baseline.
        if previous:
            previous_names = set(previous)
            current_names = set(current)
            if current_names and current_names < previous_names:
                missing = sorted(previous_names - current_names)
                return (
                    "RESOURCE TRENDS: partial resource list detected; previous "
                    "baseline preserved. The current scan contains "
                    f"{len(current_names)} of {len(previous_names)} previously "
                    f"observed resources. Missing examples: {', '.join(missing[:6])}. "
                    "Show the full Resources list for a complete comparison."
                )

        if not previous:
            RESOURCE_TREND_FILE.parent.mkdir(parents=True, exist_ok=True)
            with RESOURCE_TREND_FILE.open("w", encoding="utf-8") as target:
                json.dump({"game_date": game_date, "resources": current}, target, ensure_ascii=False, indent=2)
            return ("RESOURCE TRENDS: baseline saved. Keep the Resources table open; "
                    "the Governor needs another observation to calculate changes.")

        increases, decreases, counter_changes, spoilage, counter_resets = [], [], [], [], []
        counter_columns = ("Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished")
        for name, values in current.items():
            old = previous.get(name, {})
            now_stock, old_stock = values.get("Stored"), old.get("Stored")
            if isinstance(now_stock, int) and isinstance(old_stock, int):
                delta = now_stock - old_stock
                if delta > 0:
                    increases.append(f"{name}: +{delta:,} stored")
                elif delta < 0:
                    decreases.append(f"{name}: {delta:,} stored")

            for column in counter_columns:
                now_value, old_value = values.get(column), old.get(column)
                if isinstance(now_value, int) and isinstance(old_value, int):
                    delta = now_value - old_value
                    if delta > 0:
                        counter_changes.append(f"{name} {column.lower()}: +{delta:,}")
                        if column == "Perished":
                            spoilage.append(f"{name}: +{delta:,} perished")
                    elif delta < 0:
                        counter_resets.append(f"{name} {column.lower()}: {old_value:,} -> {now_value:,} (possible reset or OCR mismatch)")

        if current != previous or game_date != previous_date:
            with RESOURCE_TREND_FILE.open("w", encoding="utf-8") as target:
                json.dump({"game_date": game_date, "resources": current}, target, ensure_ascii=False, indent=2)

        lines = ["RESOURCE TRENDS: comparison with previous saved observation"]
        lines.append("STOCK INCREASES: " + ("; ".join(increases[:8]) if increases else "none detected"))
        lines.append("STOCK DECREASES: " + ("; ".join(decreases[:8]) if decreases else "none detected"))
        lines.append("COUNTER INCREASES: " + ("; ".join(counter_changes[:12]) if counter_changes else "none detected"))
        lines.append("NEW RECORDED SPOILAGE: " + ("; ".join(spoilage[:8]) if spoilage else "none detected"))
        lines.append("COUNTER DECREASES / POSSIBLE RESETS: " + ("; ".join(counter_resets[:8]) if counter_resets else "none detected"))
        lines.append("These are counter changes between observations, not per-minute rates. Aggregate rows and individual goods are separate; do not add them together.")
        return "\n".join(lines)
    except Exception as exc:
        return f"RESOURCE TRENDS: unable to compare observations ({exc})"

def recognize_game_events(result):
    """Extract conservative event signals from visible OCR text."""
    import re
    if result is None or not result.txts:
        return []
    events, seen = [], set()
    patterns = [
        ("URGENT", "ILLNESS", r"\bhas (?:the )?(?:flu|plague|cholera|typhus|smallpox)\b|\b(?:is ill|is sick)\b"),
        ("URGENT", "DEATH", r"\bhas died\b|\bdied\b"),
        ("ATTENTION", "STORAGE FULL", r"\bstorage is full\b"),
        ("ATTENTION", "FUEL SHORTAGE", r"\b(?:family|household) is out of fuel\b|\bout of fuel\b"),
        ("ATTENTION", "FOOD VARIETY", r"\b(?:not\s+)?enough food variety\b"),
        ("ATTENTION", "WORKER SHORTAGE", r"\b(?:not enough workers|no workers available|lack of workers)\b"),
        ("ATTENTION", "DELIVERY CART SHORTAGE", r"\bno usable carts for delivery\b"),
        ("INFO", "MESSENGER ARRIVAL", r"\bMessenger from .+? is visiting now\b"),
        ("ATTENTION", "ACCESS / LOGISTICS", r"\b(?:cannot reach|can't reach|no access to)\b"),
        ("INFO", "CONSTRUCTION", r"\b(?:construction completed|building completed|finished construction|has been built)\b"),
        ("INFO", "AUTOSAVE", r"\bautosave(?:\.save)?:?\s*saved\b"),
        ("ATTENTION", "PRODUCTION WARNING", r"\b(?:production stopped|production halted|out of raw materials)\b"),
    ]
    for raw in result.txts:
        text = str(raw).strip()
        if not text:
            continue
        for severity, category, pattern in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                key = (category, text.lower())
                if key not in seen:
                    seen.add(key)
                    event = {"severity": severity, "category": category, "text": text[:180]}
                    if category == "MESSENGER ARRIVAL":
                        match = re.search(r"Messenger from (.+?) is visiting now", text, re.IGNORECASE)
                        event["settlement"] = match.group(1).strip() if match else None
                        event["trade_inspection_required"] = True
                    events.append(event)
                break
    return events


def build_decision_brief(events, resource_snapshot, resource_trends):
    """Rank observed issues for a future decision engine; never issue game actions."""
    urgent = [e for e in events if e["severity"] == "URGENT"]
    attention = [e for e in events if e["severity"] == "ATTENTION"]
    lines = ["GOVERNOR PRIORITY REVIEW — recommendations only; no game controls active"]
    lines.append("URGENT: " + (" | ".join(f'{e["category"]}: {e["text"]}' for e in urgent[:4]) if urgent else "none detected"))
    lines.append("NEEDS ATTENTION: " + (" | ".join(f'{e["category"]}: {e["text"]}' for e in attention[:6]) if attention else "none detected"))
    if any(e["category"] == "ILLNESS" for e in events):
        lines.append("Investigate affected household/workplace and available labor.")
    if any(e["category"] == "STORAGE FULL" for e in events):
        lines.append("Identify the affected building and its stored goods before expanding capacity.")
    if any(e["category"] == "FUEL SHORTAGE" for e in events):
        lines.append("Investigate the affected household's fuel supply and access to available fuel.")
    if any(e["category"] == "FOOD VARIETY" for e in events):
        lines.append("Investigate the population food mix, distribution, and household access to different food types.")
    if any(e["category"] == "WORKER SHORTAGE" for e in events):
        lines.append("Check staffing, illness, workplace access, and labor allocation.")
    if any(e["category"] == "DELIVERY CART SHORTAGE" for e in events):
        lines.append("Investigate usable cart availability, cart assignment, and delivery capacity before retrying the delivery.")
    if any(e["category"] == "MESSENGER ARRIVAL" for e in events):
        settlements = sorted({e.get("settlement") for e in events if e.get("settlement")})
        lines.append("A visiting messenger was detected. Inspect the trade screen and review offers/demands; no trade action has been taken.")
        if settlements:
            lines.append("Messenger settlement: " + ", ".join(settlements))
    lines.append("This is a prioritized observation summary, not an instruction to change the town.")
    structured_review = build_town_review(events, resource_snapshot)
    lines.extend(["", format_town_review(structured_review)])
    return "\n".join(lines)


def update_event_history(events):
    """Persist recognized event signals across scans and app restarts."""
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        if EVENT_HISTORY_FILE.exists():
            with EVENT_HISTORY_FILE.open("r", encoding="utf-8") as source:
                history = json.load(source)
        else:
            history = []
        by_key = {
            (item.get("category"), " ".join(item.get("text", "").lower().split())): item
            for item in history
        }
        for event in events:
            category = event.get("category", "UNKNOWN")
            text_value = event.get("text", "")
            key = (category, " ".join(text_value.lower().split()))
            saved = by_key.get(key)
            if saved is None:
                saved = {
                    "category": category, "severity": event.get("severity", "INFO"),
                    "text": text_value[:180], "first_seen": now,
                    "last_seen": now, "scans_seen": 1,
                }
                if event.get("settlement"):
                    saved["settlement"] = event["settlement"]
                history.append(saved)
                by_key[key] = saved
            else:
                saved["last_seen"] = now
                saved["scans_seen"] = int(saved.get("scans_seen", 0)) + 1
                saved["severity"] = event.get("severity", saved.get("severity", "INFO"))
        history = history[-200:]
        with EVENT_HISTORY_FILE.open("w", encoding="utf-8") as target:
            json.dump(history, target, ensure_ascii=False, indent=2)
        return history
    except Exception as exc:
        raise OSError(f"Could not update event history: {exc}") from exc


def format_event_history(history):
    if not history:
        return "EVENT HISTORY: no recognized events have been saved yet."
    recent = sorted(history, key=lambda item: item.get("last_seen", ""), reverse=True)[:15]
    lines = [f"EVENT HISTORY: {len(history)} unique event signals saved (showing {len(recent)} most recent)"]
    for item in recent:
        lines.append(
            f'[{item.get("severity", "INFO")}] {item.get("category", "UNKNOWN")}: '
            f'{item.get("text", "")} | last seen {item.get("last_seen", "unknown")} '
            f'| seen in {item.get("scans_seen", 1)} scans'
        )
    lines.append("Historical signals may be resolved; check the live event panel before acting.")
    return "\n".join(lines)


def load_shared_knowledge_base():
    """Load the shipped, versioned knowledge bundle without inventing facts."""
    empty = {
        "schema_version": 1, "game": "Ostriv",
        "knowledge_status": "development_seed", "concepts": [],
        "ui_elements": [], "mechanics": [], "unresolved_questions": [],
    }
    try:
        if not KNOWLEDGE_BASE_FILE.exists():
            return empty
        with KNOWLEDGE_BASE_FILE.open("r", encoding="utf-8") as source:
            data = json.load(source)
        if data.get("game") != "Ostriv" or not isinstance(data.get("schema_version"), int):
            raise ValueError("Unexpected knowledge-base format")
        for key in ("concepts", "ui_elements", "mechanics", "unresolved_questions"):
            if not isinstance(data.get(key, []), list):
                raise ValueError(f"Knowledge-base section {key} must be a list")
        return data
    except Exception as exc:
        raise ValueError(f"Could not load shared Ostriv knowledge base: {exc}") from exc


def format_knowledge_summary(knowledge):
    counts = {
        key: len(knowledge.get(key, []))
        for key in ("concepts", "ui_elements", "mechanics")
    }
    verified = sum(counts.values())
    lines = [
        f'SHARED OSTRIV KNOWLEDGE — schema v{knowledge.get("schema_version", 1)}',
        f'Verified entries: {verified}',
        f'Concepts: {counts["concepts"]} | UI elements: {counts["ui_elements"]} | Mechanics: {counts["mechanics"]}',
        f'Unresolved questions: {len(knowledge.get("unresolved_questions", []))}',
        "Only verified entries belong in this shared bundle. Local OCR candidates are not automatically promoted.",
    ]
    if verified == 0:
        lines.append("Development seed is loaded; verified game knowledge will be added as it is confirmed.")
    return "\n".join(lines)


def update_learning_queue(result):
    """Collect repeated, high-confidence OCR text for later human verification.

    This deliberately does not assign meaning to unfamiliar text. Candidates
    remain unverified until a developer confirms what the UI element means.
    """
    if result is None or not result.txts:
        return []
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    queue = []
    try:
        if LEARNING_QUEUE_FILE.exists():
            with LEARNING_QUEUE_FILE.open("r", encoding="utf-8") as source:
                queue = json.load(source)
        by_text = {" ".join(item.get("text", "").lower().split()): item for item in queue}
        for index, raw in enumerate(result.txts):
            text_value = " ".join(str(raw).strip().split())
            if len(text_value) < 3 or len(text_value) > 80:
                continue
            if not any(character.isalpha() for character in text_value):
                continue
            score = float(result.scores[index]) if getattr(result, "scores", None) is not None and index < len(result.scores) else 0.0
            if score < 0.75:
                continue
            x = y = None
            if getattr(result, "boxes", None) is not None and index < len(result.boxes):
                box = result.boxes[index]
                x, y = normalized_box_center(box)
            key = " ".join(text_value.lower().split())
            item = by_text.get(key)
            if item is None:
                item = {
                    "text": text_value[:80], "status": "unverified",
                    "first_seen": now, "last_seen": now, "scans_seen": 1,
                    "confidence": round(score, 3), "x": x, "y": y,
                }
                queue.append(item)
                by_text[key] = item
            else:
                item["last_seen"] = now
                item["scans_seen"] = int(item.get("scans_seen", 0)) + 1
                item["confidence"] = max(float(item.get("confidence", 0)), round(score, 3))
                item["x"], item["y"] = x, y
        queue = sorted(queue, key=lambda item: (item.get("scans_seen", 0), item.get("last_seen", "")), reverse=True)[:250]
        with LEARNING_QUEUE_FILE.open("w", encoding="utf-8") as target:
            json.dump(queue, target, ensure_ascii=False, indent=2)
        return queue
    except Exception as exc:
        raise OSError(f"Could not update learning review queue: {exc}") from exc


def format_learning_queue(queue):
    """Show recurring candidates while filtering common HUD/menu noise."""
    ignored = {"alpha 5", "town hall", "resources", "population", "treasury", "stats", "statistics", "settings"}
    pending = []
    for item in queue:
        if item.get("status") != "unverified":
            continue
        value = " ".join(str(item.get("text", "")).lower().split())
        if value in ignored or value.startswith("patch ") or value.startswith("ver."):
            continue
        if int(item.get("scans_seen", 0)) < 2:
            continue
        pending.append(item)
    pending.sort(key=lambda item: (item.get("scans_seen", 0), item.get("confidence", 0)), reverse=True)
    if not pending:
        return "LEARNING REVIEW: no recurring, potentially useful candidates yet."
    lines = [f"LEARNING REVIEW: {len(pending)} recurring candidates (showing 20)"]
    for item in pending[:20]:
        lines.append(f'{item.get("text", "")} | seen {item.get("scans_seen", 1)} scans | confidence {float(item.get("confidence", 0)):.0%}')
    lines.append("Candidates are not understood game concepts. Confirm meaning before adding shared knowledge.")
    return "\n".join(lines)


def save_learning_answer(question, answer):
    """Save a player's explanation locally as an unverified learning note."""
    question = " ".join(str(question).split())
    answer = " ".join(str(answer).split())
    if not question or not answer:
        raise ValueError("Enter both a question/context and an answer.")
    record = {"timestamp": datetime.now().astimezone().isoformat(timespec="seconds"), "question": question[:1000], "answer": answer[:4000], "status": "player_note_unverified"}
    LEARNING_ANSWERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LEARNING_ANSWERS_FILE.open("a", encoding="utf-8") as target:
        target.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record

def save_observation_record(hud_text, trade_text, recognized_text, resource_snapshot=None, events=None):
    """Append one compact, timestamped observation for future trend analysis."""
    record = {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "hud": hud_text,
        "trade": trade_text,
        "recognized_text": recognized_text,
        "resource_snapshot": resource_snapshot or [],
        "events": events or [],
    }
    try:
        if OBSERVATION_LOG.exists() and OBSERVATION_LOG.stat().st_size > 10 * 1024 * 1024:
            backup = OBSERVATION_LOG.with_suffix(".jsonl.1")
            if backup.exists():
                backup.unlink()
            OBSERVATION_LOG.replace(backup)
        with OBSERVATION_LOG.open("a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        raise OSError(f"Could not save observation history: {exc}") from exc

PREVIEW_FPS = 15
PREVIEW_MAX_SIZE = (960, 540)
OCR_INTERVAL_SECONDS = 3.0
OCR_MAX_SIZE = (1600, 900)


class HotkeyBridge(QObject):
    freeze_requested = Signal()
    calibration_requested = Signal()
    tooltip_scan_requested = Signal()


class CaptureWorker(QThread):
    """Captures the primary monitor at the preview target rate."""
    frame_ready = Signal(object, object)
    capture_error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._paused = False
        self._pause_lock = threading.Lock()

    def set_paused(self, paused):
        with self._pause_lock:
            self._paused = paused

    def is_paused(self):
        with self._pause_lock:
            return self._paused

    def run(self):
        interval = 1.0 / PREVIEW_FPS
        try:
            with mss.mss() as sct:
                monitor = sct.monitors[1]
                while not self.isInterruptionRequested():
                    started = time.perf_counter()
                    if not self.is_paused():
                        shot = sct.grab(monitor)
                        full_frame = Image.frombytes("RGB", shot.size, shot.rgb)
                        preview_frame = full_frame.copy()
                        preview_frame.thumbnail(PREVIEW_MAX_SIZE, Image.Resampling.BILINEAR)
                        preview_qimage = ImageQt.ImageQt(preview_frame).copy()
                        self.frame_ready.emit(full_frame, preview_qimage)

                    remaining = interval - (time.perf_counter() - started)
                    if remaining > 0:
                        self.msleep(max(1, int(remaining * 1000)))
        except Exception as exc:
            self.capture_error.emit(str(exc))


class OCRWorker(QThread):
    """Runs local OCR periodically, separately from screen capture and the GUI."""
    text_ready = Signal(str)
    state_ready = Signal(str)
    trade_ready = Signal(str)
    status_ready = Signal(str)
    error_ready = Signal(str)
    resources_ready = Signal(str)
    resource_insights_ready = Signal(str)
    events_ready = Signal(str)
    decision_brief_ready = Signal(str)
    event_history_ready = Signal(str)
    learning_queue_ready = Signal(str)
    town_state_ready = Signal(str)
    tooltip_observation_ready = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = None
        self._frame_lock = threading.Lock()
        self._analyze_now = threading.Event()
        self._manual_tooltip_scan = threading.Event()
        self.stability_tracker = OCRStabilityTracker(
            window_size=5, stable_min_scans=3, history_path=OCR_STABILITY_FILE
        )

    def set_frame(self, frame):
        with self._frame_lock:
            self._frame = frame

    def request_analysis(self):
        self._analyze_now.set()

    def request_tooltip_scan(self):
        self._manual_tooltip_scan.set()
        self._analyze_now.set()

    @staticmethod
    def extract_ostriv_hud(result, image_size=None):
        """Read the four known top-HUD fields using their observed screen positions."""
        import re

        month_names = {
            "january", "february", "march", "april", "may", "june",
            "july", "august", "september", "october", "november", "december"
        }
        candidates = []
        if result is not None and result.txts and result.boxes is not None:
            for index, value in enumerate(result.txts):
                if index >= len(result.boxes):
                    continue
                box = result.boxes[index]
                x, y = normalized_box_center(box, image_size)
                score = float(result.scores[index]) if result.scores and index < len(result.scores) else 0.0
                if score >= 0.35 and value:
                    candidates.append((str(value).strip(), x, y, score))

        def nearest(target_x, target_y, predicate, max_distance=95):
            matches = []
            for value, x, y, score in candidates:
                if not predicate(value):
                    continue
                dx, dy = abs(x - target_x), abs(y - target_y)
                if dx <= max_distance and dy <= 45:
                    matches.append((dx + 2 * dy, -score, value))
            return min(matches)[2] if matches else "—"

        month = nearest(778, 7, lambda value: value.lower().strip(".,:;") in month_names)
        year = nearest(779, 24, lambda value: bool(re.fullmatch(r"17\d{2}|18\d{2}|19\d{2}", value.replace(",", "").strip())))
        population = nearest(865, 16, lambda value: bool(re.fullmatch(r"\d{1,5}", value.replace(",", "").strip())))
        money = nearest(936, 16, lambda value: bool(re.fullmatch(r"\d[\d,]*\.\d{1,2}|\d[\d,]*", value.strip())))
        return f"IN-GAME DATE: {month} {year}     POPULATION: {population}     TREASURY: {money}"

    @staticmethod
    def extract_ostriv_trade(result, image_size=None):
        """Parse the known 1920x1080 trade-panel layout from OCR text and positions."""
        import re

        items = []
        if result is not None and result.txts and result.boxes is not None:
            for index, value in enumerate(result.txts):
                if index >= len(result.boxes) or not value:
                    continue
                box = result.boxes[index]
                x, y = normalized_box_center(box, image_size)
                score = float(result.scores[index]) if result.scores and index < len(result.scores) else 0.0
                if score >= 0.50:
                    items.append((str(value).strip(), x, y, score))

        texts = [value.lower() for value, _, _, _ in items]
        trade_type = next((value.title() for value, _, _, _ in items
                           if value.lower() in ("import", "export")), None)
        if not trade_type or not any("offers" in value for value in texts) or not any("demands" in value for value in texts):
            return "TRADE SCREEN: not detected"

        def nearest(tx, ty, predicate, max_dx=150, max_dy=55):
            found = []
            for value, x, y, score in items:
                if predicate(value):
                    dx, dy = abs(x - tx), abs(y - ty)
                    if dx <= max_dx and dy <= max_dy:
                        found.append((dx + 2 * dy, -score, value))
            return min(found)[2] if found else "—"

        partner = nearest(1244, 141, lambda v: v.lower() in {
            "merefa", "balakliya", "lymanivka", "barvinkove", "derkachi"
        }, 180, 45)
        distance = nearest(1244, 159, lambda v: "distance:" in v.lower(), 180, 30)
        visiting = nearest(1251, 421, lambda v: "visiting for" in v.lower(), 220, 35)
        spent = nearest(1188, 224, lambda v: bool(re.search(r"\d[\d,]*\.\d+\s+of\s+\d", v, re.I)), 170, 35)
        selected = nearest(1282, 212, lambda v: bool(re.fullmatch(r"[A-Za-z][A-Za-z ]+", v)), 120, 35)
        quantity = nearest(1290, 224, lambda v: bool(re.fullmatch(r"[\d,]+\s+of\s+[\d,]+", v)), 170, 35)

        offers, demands = [], []
        for value, x, y, score in items:
            if not (470 <= y <= 730):
                continue
            match = re.fullmatch(r"(.+?)\s*\(([\d,]+)\)", value)
            if not match:
                continue
            entry = f"{match.group(1).strip()} ({match.group(2)})"
            if x < 1210:
                offers.append((y, entry))
            elif x > 1210:
                demands.append((y, entry))

        lines = [f"TRADE SCREEN: {trade_type}", f"PARTNER: {partner}",
                 f"TRAVEL: {distance}", f"VISIT: {visiting}",
                 f"SPENDING: {spent}", f"SELECTED GOOD: {selected} — {quantity}",
                 "OFFERS: " + (", ".join(entry for _, entry in sorted(offers)) or "—"),
                 "DEMANDS: " + (", ".join(entry for _, entry in sorted(demands)) or "—")]
        return "\n".join(lines)

    @staticmethod
    def extract_ostriv_resources(result, image_size=None):
        """Recognize the Stats > Resources table while excluding the graph to its right."""
        import re

        if result is None or not result.txts or result.boxes is None:
            return "RESOURCE TABLE: not detected"

        words = []
        for index, value in enumerate(result.txts):
            if index >= len(result.boxes) or not value:
                continue
            box = result.boxes[index]
            x, y = normalized_box_center(box, image_size)
            score = float(result.scores[index]) if result.scores and index < len(result.scores) else 0.0
            if score >= 0.35:
                words.append((str(value).strip(), x, y, score))

        headers = ["Stored", "Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished"]
        # First locate the table's header row. OCR may also see the word
        # "Spent" in the graph legend; choosing the highest-confidence match
        # globally can incorrectly select that distant graph label.
        header_candidates = {}
        for header in headers:
            matches = [(x, y, score) for value, x, y, score in words
                       if value.lower().strip(" :") == header.lower()]
            if matches:
                header_candidates[header] = matches

        if len(header_candidates) < 6:
            return "RESOURCE TABLE: not detected"

        candidate_ys = [item[1] for matches in header_candidates.values() for item in matches]
        y_centers = sorted(candidate_ys)
        best_y = None
        best_count = -1
        for candidate_y in y_centers:
            count = sum(
                1 for matches in header_candidates.values()
                if any(abs(y - candidate_y) <= 12 for x, y, score in matches)
            )
            if count > best_count:
                best_count = count
                best_y = candidate_y

        header_hits = {}
        for header, matches in header_candidates.items():
            near = [item for item in matches if abs(item[1] - best_y) <= 12]
            if near:
                header_hits[header] = min(near, key=lambda item: (abs(item[1] - best_y), -item[2]))

        if len(header_hits) < 6:
            return "RESOURCE TABLE: not detected"

        header_y = sorted(item[1] for item in header_hits.values())[len(header_hits) // 2]
        # Use the actual detected center of each named header. Midpoint boundaries
        # can shift a value into its neighbor when one header is missed or duplicated.
        columns = {name: item[0] for name, item in header_hits.items()}
        first_column_x = min(columns.values())
        last_column_x = max(columns.values())
        column_centers = sorted((x, name) for name, x in columns.items())

        row_names = []
        for value, x, y, score in words:
            if first_column_x - 180 <= x < first_column_x - 35 and y > header_y + 5:
                if re.search(r"[A-Za-z]", value):
                    cleaned = re.sub(r"[^A-Za-z0-9()' -]", "", value).strip()
                    if cleaned and len(cleaned) <= 32:
                        row_names.append((y, cleaned))

        grouped_names = []
        for y, name in sorted(row_names):
            if grouped_names and abs(y - grouped_names[-1][0]) <= 10:
                if len(name) > len(grouped_names[-1][1]):
                    grouped_names[-1] = (y, name)
            else:
                grouped_names.append((y, name))

        if not grouped_names:
            return "RESOURCE TABLE: headings detected; no resource rows read"

        values_by_row = {i: {} for i in range(len(grouped_names))}
        for value, x, y, score in words:
            compact_value = value.replace(" ", "").replace(",", "")
            # Ostriv uses an infinity symbol for resources without a storage cap.
            if not re.fullmatch(r"(?:\d+|∞)", compact_value):
                continue
            # The graph and its year labels sit to the right of this table.
            if x < first_column_x - 35 or x > last_column_x + 35:
                continue

            nearest_row = min(range(len(grouped_names)), key=lambda i: abs(grouped_names[i][0] - y))
            row_y, _ = grouped_names[nearest_row]
            # OCR boxes for row labels and values can have slightly different
            # vertical centers; allow more tolerance while assigning to the nearest row.
            if abs(row_y - y) > 18:
                continue

            # Assign each number to the closest detected column heading.
            column_x, column_name = min(column_centers, key=lambda item: abs(item[0] - x))
            if abs(column_x - x) > 42:
                continue
            values_by_row[nearest_row][column_name] = compact_value

        lines = [
            "RESOURCE TABLE: detected",
            "COLUMNS: " + " | ".join(headers),
            "DETECTED COLUMN CENTERS: " + " | ".join(
                f"{name} x={columns[name]}" for name in headers if name in columns
            ),
        ]
        for index, (y, name) in enumerate(grouped_names[:30]):
            row = values_by_row[index]
            cells = [f"{column}={row.get(column, '—')}" for column in headers]
            lines.append(f"{name}: " + "; ".join(cells))
        return "\n".join(lines)

    def run(self):
        try:
            self.status_ready.emit("Loading offline text recognition…")
            engine = RapidOCR()
            self.status_ready.emit("Offline text recognition ready")
        except Exception as exc:
            self.error_ready.emit(
                "OCR could not start. The app will keep capturing normally. "
                f"Details: {exc}"
            )
            return

        while not self.isInterruptionRequested():
            self._analyze_now.wait(OCR_INTERVAL_SECONDS)
            self._analyze_now.clear()
            manual_tooltip_scan = self._manual_tooltip_scan.is_set()
            self._manual_tooltip_scan.clear()
            if self.isInterruptionRequested():
                break

            with self._frame_lock:
                frame = self._frame

            if frame is None:
                continue

            try:
                image = prepare_ocr_image(frame.copy(), OCR_MAX_SIZE)
                analysis_size = image.size
                result = engine(np.asarray(image))
                stability_report = self.stability_tracker.observe(
                    getattr(result, "txts", None) or [],
                    getattr(result, "scores", None),
                )
                if manual_tooltip_scan:
                    try:
                        calibration = load_cursor_calibration(CURSOR_CALIBRATION_FILE)
                        if calibration:
                            nearby = extract_near_cursor(result, calibration, frame.size, image.size)
                            record = append_tooltip_observation(TOOLTIP_OBSERVATIONS_FILE, calibration, nearby)
                            display = format_tooltip_observation(record)
                            try:
                                knowledge = load_knowledge_base(KNOWLEDGE_BASE_FILE)
                                candidates = match_observed_tokens(nearby, knowledge)
                                audited = append_knowledge_match_audit(KNOWLEDGE_MATCH_AUDIT_FILE, candidates)
                                if audited:
                                    display += f"\nAUDIT: saved {audited} unverified candidate match(es) locally."
                                display += "\n\n" + format_knowledge_matches(candidates)
                            except (OSError, ValueError, json.JSONDecodeError) as knowledge_error:
                                display += f"\nKNOWLEDGE REFERENCES: unavailable ({knowledge_error})"
                            self.tooltip_observation_ready.emit(display)
                        else:
                            self.tooltip_observation_ready.emit("TOOLTIP AREA: no calibration saved. Hover over a target and press F9 first.")
                    except (OSError, ValueError) as exc:
                        self.error_ready.emit(f"Tooltip-area observation could not be saved: {exc}")
                hud_text = self.extract_ostriv_hud(result, analysis_size)
                trade_text = self.extract_ostriv_trade(result, analysis_size)
                resources_text = self.extract_ostriv_resources(result, analysis_size)
                self.state_ready.emit(hud_text)
                self.trade_ready.emit(trade_text)
                self.resources_ready.emit(resources_text)
                parsed_snapshot = parse_resource_snapshot(resources_text)
                resource_insights = analyze_resource_snapshot(parsed_snapshot)
                resource_trends = analyze_resource_trends(parsed_snapshot, hud_text)
                events = recognize_game_events(result)
                try:
                    town_state = update_town_state(
                        TOWN_STATE_FILE, hud_text, trade_text, parsed_snapshot, events
                    )
                    self.town_state_ready.emit(format_town_state(town_state))
                except OSError as exc:
                    self.error_ready.emit(f"Town state could not be saved: {exc}")
                try:
                    self.learning_queue_ready.emit(format_learning_queue(update_learning_queue(result)))
                except OSError as exc:
                    self.error_ready.emit(str(exc))
                event_lines = ["GAME EVENTS: " + (str(len(events)) + " detected" if events else "no known event phrases detected")]
                event_lines.extend(f'[{item["severity"]}] {item["category"]}: {item["text"]}' for item in events[:12])
                self.events_ready.emit("\n".join(event_lines))
                try:
                    self.event_history_ready.emit(format_event_history(update_event_history(events)))
                except OSError as exc:
                    self.error_ready.emit(str(exc))
                self.resource_insights_ready.emit(resource_insights + "\n\n" + resource_trends)
                self.decision_brief_ready.emit(build_decision_brief(events, parsed_snapshot, resource_trends))
                lines = []
                if result is not None and result.txts:
                    for index, (value, score) in enumerate(zip(result.txts, result.scores)):
                        if not value or float(score) < 0.35:
                            continue
                        if result.boxes is not None and len(result.boxes) > index:
                            box = result.boxes[index]
                            center_x = int(sum(float(point[0]) for point in box) / 4)
                            center_y = int(sum(float(point[1]) for point in box) / 4)
                            location = f"x={center_x}, y={center_y}"
                        else:
                            location = "position unknown"
                        lines.append(f"{value}   [{float(score):.0%}, {location}]")

                try:
                    resource_snapshot = parse_resource_snapshot(resources_text)
                    save_observation_record(hud_text, trade_text + "\n" + resources_text, lines[:100], resource_snapshot, events)
                except OSError as exc:
                    self.error_ready.emit(str(exc))

                if lines:
                    header = (
                        f"Last scan: {time.strftime('%H:%M:%S')} — "
                        f"{len(lines)} text items detected\n"
                        "Coordinates refer to the resized analysis image. "
                        "Text is raw OCR, not yet interpreted as game data.\n"
                        + stability_report + "\n\n"
                    )
                    self.text_ready.emit(header + "\n".join(lines[:100]))
                else:
                    self.text_ready.emit(
                        f"Last scan: {time.strftime('%H:%M:%S')} — "
                        "No readable text detected in this frame."
                    )
                self.status_ready.emit("Offline OCR running")
            except Exception as exc:
                self.error_ready.emit(f"OCR scan failed: {exc}")


class GovernorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Ostriv AI Governor — Visual Recognition Prototype")
        self.resize(1150, 900)
        self.latest_frame = None
        self.latest_preview = None

        self.bridge = HotkeyBridge()
        self.bridge.freeze_requested.connect(self.freeze_frame)
        self.bridge.calibration_requested.connect(self.calibrate_cursor_position)
        self.bridge.tooltip_scan_requested.connect(self.scan_tooltip_now)

        self.preview = QLabel("Waiting for screen capture…")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(640, 360)
        self.preview.setStyleSheet("background:#20242a;color:#eee;border:1px solid #555")

        self.status = QLabel("OBSERVATION ONLY — no game controls are active")
        self.status.setStyleSheet("font-weight:bold;color:#b36b00")
        self.ocr_status = QLabel("Starting offline text recognition…")
        self.game_state = QLabel("IN-GAME DATE: —     POPULATION: —     TREASURY: —")
        self.game_state.setStyleSheet("font-weight:bold;padding:6px;background:#20242a;color:#ffffff")
        self.trade_state = QLabel("TRADE SCREEN: not detected")
        self.trade_state.setWordWrap(True)
        self.trade_state.setStyleSheet("padding:6px;background:#20242a;color:#ffffff")
        self.resources_state = QTextEdit()
        self.resources_state.setReadOnly(True)
        self.resources_state.setMaximumHeight(150)
        self.resources_state.setPlaceholderText("Recognized resource table data will appear here…")

        self.resource_insights = QTextEdit()
        self.resource_insights.setReadOnly(True)
        self.resource_insights.setMaximumHeight(170)
        self.resource_insights.setPlaceholderText("Evidence-based resource warnings will appear here…")

        self.events_state = QTextEdit()
        self.events_state.setReadOnly(True)
        self.events_state.setMaximumHeight(120)
        self.events_state.setPlaceholderText("Recognized game notifications and event signals will appear here…")

        self.knowledge_state = QTextEdit()
        self.knowledge_state.setReadOnly(True)
        self.knowledge_state.setMaximumHeight(110)
        try:
            self.knowledge_state.setPlainText(format_knowledge_summary(load_shared_knowledge_base()))
        except ValueError as exc:
            self.knowledge_state.setPlainText(str(exc))

        self.town_state = QTextEdit()
        self.town_state.setReadOnly(True)
        self.town_state.setMaximumHeight(180)
        self.town_state.setPlaceholderText("Persistent town snapshot will appear after the first scan…")

        self.construction_queue = QTextEdit()
        self.construction_queue.setReadOnly(True)
        self.construction_queue.setMaximumHeight(150)
        self.tooltip_observation = QTextEdit()
        self.tooltip_observation.setReadOnly(True)
        self.tooltip_observation.setMaximumHeight(150)
        self.tooltip_observation.setPlainText('TOOLTIP AREA: no manual scan recorded.')
        self.cursor_calibration_status = QLabel("Tooltip calibration: not set — hover over a tooltip target and press F9")
        self.cursor_calibration_status.setWordWrap(True)
        try:
            self.cursor_calibration_status.setText(format_cursor_calibration(load_cursor_calibration(CURSOR_CALIBRATION_FILE)))
        except (OSError, ValueError):
            self.cursor_calibration_status.setText("Tooltip calibration: unavailable")
        try:
            queue_state = update_construction_queue(CONSTRUCTION_QUEUE_FILE, rows=None)
            self.construction_queue.setPlainText(format_construction_queue(queue_state))
        except (OSError, ValueError) as exc:
            self.construction_queue.setPlainText(f"CONSTRUCTION QUEUE: unable to load saved view ({exc})")

        self.learning_queue = QTextEdit()
        self.learning_queue.setReadOnly(True)
        self.learning_queue.setMaximumHeight(190)
        self.learning_queue.setPlaceholderText("Repeated, unverified screen text will appear here…")
        self.learning_question = QLineEdit()
        self.learning_question.setPlaceholderText("Question or screen context")
        self.learning_answer = QTextEdit()
        self.learning_answer.setPlaceholderText("Your explanation — saved locally as unverified")
        self.learning_answer.setMaximumHeight(80)
        self.save_learning_answer_button = QPushButton("Save learning answer")
        self.save_learning_answer_button.clicked.connect(self.save_learning_note)

        self.event_history = QTextEdit()
        self.event_history.setReadOnly(True)
        self.event_history.setMaximumHeight(170)
        self.event_history.setPlaceholderText("Persistent event history will appear here…")

        self.decision_brief = QTextEdit()
        self.decision_brief.setReadOnly(True)
        self.decision_brief.setMaximumHeight(130)
        self.decision_brief.setPlaceholderText("Prioritized town observations will appear here…")

        self.ocr_results = QTextEdit()
        self.ocr_results.setReadOnly(True)
        self.ocr_results.setPlaceholderText("Recognized screen text will appear here…")
        self.ocr_results.setMinimumHeight(150)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(100)

        self.pause_button = QPushButton("Pause observation")
        self.pause_button.clicked.connect(self.toggle_observation)
        self.freeze_button = QPushButton("Freeze latest frame (F8)")
        self.freeze_button.clicked.connect(self.freeze_frame)
        self.analyze_button = QPushButton("Analyze current frame now")
        self.analyze_button.clicked.connect(self.analyze_now)
        self.save_button = QPushButton("Save full-resolution screenshot…")
        self.save_button.clicked.connect(self.save_frame)
        self.export_button = QPushButton("Export diagnostics…")
        self.tooltip_scan_button = QPushButton("Scan tooltip now (F10)")
        self.tooltip_scan_button.clicked.connect(self.scan_tooltip_now)
        self.export_button.clicked.connect(self.export_diagnostics)

        buttons = QHBoxLayout()
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.freeze_button)
        buttons.addWidget(self.analyze_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.export_button)
        buttons.addWidget(self.tooltip_scan_button)

        layout = QVBoxLayout()
        layout.addWidget(self.status)
        layout.addWidget(self.preview, 1)
        layout.addLayout(buttons)
        layout.addWidget(QLabel("Offline screen text recognition"))
        layout.addWidget(self.ocr_status)
        layout.addWidget(QLabel("Recognized Ostriv game state"))
        layout.addWidget(self.game_state)
        layout.addWidget(QLabel("Persistent town snapshot"))
        layout.addWidget(self.town_state)
        layout.addWidget(QLabel("Construction queue — calibrated observation only"))
        layout.addWidget(self.construction_queue)
        layout.addWidget(QLabel("Tooltip cursor calibration (F9 — records position only)"))
        layout.addWidget(self.cursor_calibration_status)
        layout.addWidget(QLabel('Manual tooltip-area OCR (unverified)'))
        layout.addWidget(self.tooltip_observation)
        layout.addWidget(QLabel("Recognized Ostriv trade information"))
        layout.addWidget(self.trade_state)
        layout.addWidget(QLabel("Recognized Ostriv resource table"))
        layout.addWidget(self.resources_state)
        layout.addWidget(QLabel("Resource insights (screening only)"))
        layout.addWidget(self.resource_insights)
        layout.addWidget(QLabel("Recognized game events"))
        layout.addWidget(self.events_state)
        layout.addWidget(QLabel("Shared Ostriv knowledge (shipped with the app)"))
        layout.addWidget(self.knowledge_state)
        layout.addWidget(QLabel("Learning review queue (unverified OCR candidates)"))
        layout.addWidget(self.learning_queue)
        layout.addWidget(QLabel("Learning notebook — player explanations (local, unverified)"))
        layout.addWidget(self.learning_question)
        layout.addWidget(self.learning_answer)
        layout.addWidget(self.save_learning_answer_button)
        layout.addWidget(QLabel("Persistent event history (saved locally)"))
        layout.addWidget(self.event_history)
        layout.addWidget(QLabel("Governor priority review (recommendations only)"))
        layout.addWidget(self.decision_brief)
        layout.addWidget(self.ocr_results)
        layout.addWidget(QLabel("Activity log"))
        layout.addWidget(self.log)
        root = QWidget()
        root.setLayout(layout)
        self.setCentralWidget(root)

        self.capture_worker = CaptureWorker(self)
        self.capture_worker.frame_ready.connect(self.on_frame_ready)
        self.capture_worker.capture_error.connect(self.on_capture_error)
        self.capture_worker.start()

        self.ocr_worker = OCRWorker(self)
        self.ocr_worker.text_ready.connect(self.ocr_results.setPlainText)
        self.ocr_worker.state_ready.connect(self.game_state.setText)
        self.ocr_worker.trade_ready.connect(self.trade_state.setText)
        self.ocr_worker.resources_ready.connect(self.resources_state.setPlainText)
        self.ocr_worker.resource_insights_ready.connect(self.resource_insights.setPlainText)
        self.ocr_worker.events_ready.connect(self.events_state.setPlainText)
        self.ocr_worker.decision_brief_ready.connect(self.decision_brief.setPlainText)
        self.ocr_worker.event_history_ready.connect(self.event_history.setPlainText)
        self.ocr_worker.learning_queue_ready.connect(self.learning_queue.setPlainText)
        self.ocr_worker.town_state_ready.connect(self.town_state.setPlainText)
        self.ocr_worker.tooltip_observation_ready.connect(self.tooltip_observation.setPlainText)
        self.ocr_worker.status_ready.connect(self.ocr_status.setText)
        self.ocr_worker.error_ready.connect(self.on_ocr_error)
        self.ocr_worker.start()

        self.listener = keyboard.Listener(on_press=self.on_key_press)
        self.listener.daemon = True
        self.listener.start()

        self.write_log(
            f"Started. Preview target: {PREVIEW_FPS} FPS; preview max size: "
            f"{PREVIEW_MAX_SIZE[0]}×{PREVIEW_MAX_SIZE[1]}."
        )
        self.write_log(
            "Offline OCR scans a frame every 3 seconds. It reports raw text and "
            "confidence; top-HUD date, population, and treasury are now parsed from observed positions."
        )
        self.write_log("Observation only: no game controls are active.")
        self.write_log(f"Persistent data folder: {APP_DATA_DIR}")
        self.write_log("Timestamped OCR observations are being saved locally for future trend analysis.")
        self.write_log(f"Recognized event history is saved locally at {EVENT_HISTORY_FILE}.")
        self.write_log(f"Unverified learning candidates are saved locally at {LEARNING_QUEUE_FILE}.")

    def save_learning_note(self):
        try:
            save_learning_answer(self.learning_question.text(), self.learning_answer.toPlainText())
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Learning note not saved", str(exc))
            return
        self.learning_answer.clear()
        self.write_log("Saved local unverified learning note.")
        QMessageBox.information(self, "Saved", "Your explanation was saved locally for later review. It has not been added to shared knowledge.")

    def write_log(self, message):
        self.log.append(f"{time.strftime('%H:%M:%S')}  {message}")

    def on_frame_ready(self, full_frame, preview_qimage):
        self.latest_frame = full_frame
        self.latest_preview = preview_qimage
        self.ocr_worker.set_frame(full_frame)
        self.refresh_preview()

    def on_capture_error(self, message):
        self.write_log(f"Capture error: {message}")
        self.status.setText("CAPTURE ERROR — see activity log")

    def on_ocr_error(self, message):
        self.ocr_status.setText("OCR unavailable — screen capture is still active")
        self.write_log(message)

    def refresh_preview(self):
        if self.latest_preview is None:
            return
        pixmap = QPixmap.fromImage(self.latest_preview)
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation
        ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_preview()

    def on_key_press(self, key):
        try:
            if key == keyboard.Key.f8:
                self.bridge.freeze_requested.emit()
            elif key == keyboard.Key.f9:
                self.bridge.calibration_requested.emit()
            elif key == keyboard.Key.f10:
                self.bridge.tooltip_scan_requested.emit()
        except Exception:
            pass

    def scan_tooltip_now(self):
        if self.latest_frame is None:
            self.write_log("Tooltip scan unavailable: no screen frame has been captured.")
            return
        self.ocr_worker.set_frame(self.latest_frame)
        self.ocr_worker.request_tooltip_scan()
        self.ocr_status.setText("Manual tooltip-area OCR requested — calibrated region only")
        self.write_log("Manual OCR scan requested. Keep the pointer over the tooltip; no cursor movement or click was performed.")

    def calibrate_cursor_position(self):
        try:
            x, y = MouseController().position
            saved = save_cursor_calibration(CURSOR_CALIBRATION_FILE, x, y)
            self.cursor_calibration_status.setText(format_cursor_calibration(saved))
            self.write_log(f"Saved tooltip cursor calibration at screen position ({x}, {y}). Cursor was not moved.")
        except (OSError, ValueError, RuntimeError) as exc:
            self.write_log(f"Could not save cursor calibration: {exc}")
            self.cursor_calibration_status.setText(f"Tooltip calibration failed: {exc}")

    def freeze_frame(self):
        self.capture_worker.set_paused(True)
        self.pause_button.setText("Resume observation")
        self.status.setText("OBSERVATION PAUSED — last full-resolution frame retained")
        self.write_log("Observation paused. Press Resume observation to continue.")

    def analyze_now(self):
        if self.latest_frame is None:
            self.write_log("Cannot analyze yet: no screen frame has been captured.")
            return
        self.ocr_worker.set_frame(self.latest_frame)
        self.ocr_worker.request_analysis()
        self.ocr_status.setText("Analyzing current frame…")

    def toggle_observation(self):
        paused = self.capture_worker.is_paused()
        self.capture_worker.set_paused(not paused)
        if paused:
            self.pause_button.setText("Pause observation")
            self.status.setText("OBSERVATION ONLY — no game controls are active")
            self.write_log("Observation resumed.")
        else:
            self.pause_button.setText("Resume observation")
            self.status.setText("OBSERVATION PAUSED — last full-resolution frame retained")
            self.write_log("Observation paused.")

    def save_frame(self):
        if self.latest_frame is None:
            QMessageBox.information(self, "No frame", "No screenshot has been captured yet.")
            return
        suggested = str(SCREENSHOT_DIR / f"ostriv_{time.strftime('%Y%m%d_%H%M%S')}.png")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save full-resolution screenshot", suggested, "PNG image (*.png)"
        )
        if path:
            self.latest_frame.save(path)
            self.write_log(f"Saved full-resolution screenshot: {path}")

    def export_diagnostics(self):
        suggested = str(Path.home() / f"OstrivAIGovernor-diagnostics-{time.strftime('%Y%m%d_%H%M%S')}.zip")
        path, _ = QFileDialog.getSaveFileName(
            self, "Export diagnostic bundle", suggested, "ZIP archive (*.zip)"
        )
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            included = create_diagnostic_bundle(APP_DATA_DIR, path)
            QMessageBox.information(
                self, "Diagnostics exported",
                f"Created diagnostic bundle with {len(included)} data files.\n\n"
                "It excludes screenshots and game saves. OCR logs and town snapshots "
                "may contain in-game settlement information; review the ZIP before sharing."
            )
            self.write_log(f"Exported diagnostic bundle: {path}")
        except (OSError, zipfile.BadZipFile) as exc:
            QMessageBox.warning(self, "Export failed", f"Could not create diagnostic bundle: {exc}")

    def closeEvent(self, event):
        try:
            self.capture_worker.requestInterruption()
            self.capture_worker.wait(3000)
        except Exception:
            pass
        try:
            self.ocr_worker.requestInterruption()
            self.ocr_worker.request_analysis()
            self.ocr_worker.wait(5000)
        except Exception:
            pass
        try:
            self.listener.stop()
        except Exception:
            pass
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = GovernorWindow()
    window.show()
    sys.exit(app.exec())
