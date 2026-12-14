"""Track repeated OCR text across recent scans without asserting meaning."""
from collections import deque
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re


class OCRStabilityTracker:
    """Track recurring OCR strings and optionally retain a short local history.

    Stability means repeated recognition of the same normalized text, not that
    the text is correct, current, or correctly assigned to a game field.
    """

    def __init__(self, window_size=5, stable_min_scans=3, history_path=None,
                 max_history_age_minutes=15):
        self.window_size = max(2, int(window_size))
        self.stable_min_scans = max(2, min(int(stable_min_scans), self.window_size))
        self.history_path = Path(history_path) if history_path else None
        self.max_history_age = timedelta(minutes=max(1, int(max_history_age_minutes)))
        self._scans = deque(maxlen=self.window_size)
        if self.history_path:
            self._load_history()

    @staticmethod
    def normalize(value):
        value = re.sub(r"\\s+", " ", str(value or "").strip().lower())
        return value.strip(" .,:;|")

    def _load_history(self):
        """Restore only well-formed scans recent enough to remain meaningful."""
        try:
            with self.history_path.open("r", encoding="utf-8") as source:
                saved = json.load(source)
            now = datetime.now(timezone.utc)
            for item in saved.get("scans", [])[-self.window_size:]:
                stamp = datetime.fromisoformat(item["observed_at"])
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                age = now - stamp.astimezone(timezone.utc)
                if age < timedelta(seconds=0) or age > self.max_history_age:
                    continue
                scan = {}
                for label, values in item.get("texts", {}).items():
                    normalized = self.normalize(label)
                    if not normalized:
                        continue
                    clean = []
                    for value in values if isinstance(values, list) else []:
                        try:
                            score = float(value) if value is not None else None
                        except (TypeError, ValueError):
                            score = None
                        clean.append(score if score is not None and 0 <= score <= 1 else None)
                    scan[normalized] = clean
                self._scans.append({"observed_at": stamp.isoformat(), "texts": scan})
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            # A damaged or older history file must never prevent screen capture.
            self._scans.clear()

    def _save_history(self):
        if not self.history_path:
            return
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": 1, "scans": list(self._scans)}
        temporary = self.history_path.with_suffix(self.history_path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8") as target:
            json.dump(payload, target, ensure_ascii=False, indent=2)
        os.replace(temporary, self.history_path)

    def observe(self, texts, scores=None):
        scores = list(scores or [])
        current = {}
        for index, raw in enumerate(texts or []):
            label = self.normalize(raw)
            if not label:
                continue
            try:
                score = float(scores[index]) if index < len(scores) else None
            except (TypeError, ValueError):
                score = None
            if score is not None and not 0.0 <= score <= 1.0:
                score = None
            current.setdefault(label, []).append(score)
        self._scans.append({
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "texts": current,
        })
        self._save_history()

        counts = {}
        best_scores = {}
        for scan_record in self._scans:
            for label, values in scan_record["texts"].items():
                counts[label] = counts.get(label, 0) + 1
                valid = [value for value in values if value is not None]
                if valid:
                    best_scores.setdefault(label, []).extend(valid)

        stable = sorted(
            (label for label, count in counts.items()
             if count >= self.stable_min_scans and label in current)
        )
        new = sorted(label for label in current if counts.get(label, 0) == 1)
        lines = [
            f"OCR RECURRENCE — current scan compared with last {len(self._scans)} scans",
            f"Repeated in at least {self.stable_min_scans} scans: {len(stable)} | first-seen this window: {len(new)}",
        ]
        for label in stable[:8]:
            values = best_scores.get(label, [])
            average = sum(values) / len(values) if values else None
            confidence = f" | mean OCR confidence {average:.0%}" if average is not None else ""
            lines.append(f"REPEATED ({counts[label]}/{len(self._scans)}): {label[:90]}{confidence}")
        for label in new[:5]:
            lines.append(f"NEW THIS WINDOW: {label[:90]}")
        if not stable and not new:
            lines.append("No recurring or new readable labels in this scan.")
        lines.append(
            "Recurrence is a visual-text consistency signal only; it does not verify OCR correctness or game meaning."
        )
        return "\n".join(lines)
