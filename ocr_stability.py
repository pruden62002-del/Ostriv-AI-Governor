"""Track repeated OCR text across recent scans without asserting meaning."""
from collections import deque
from datetime import datetime
import re


class OCRStabilityTracker:
    """In-memory scan-window tracker for recurring OCR strings.

    Stability means repeated recognition of the same normalized text, not that
    the text is correct, current, or correctly assigned to a game field.
    """

    def __init__(self, window_size=5, stable_min_scans=3):
        self.window_size = max(2, int(window_size))
        self.stable_min_scans = max(2, min(int(stable_min_scans), self.window_size))
        self._scans = deque(maxlen=self.window_size)

    @staticmethod
    def normalize(value):
        value = re.sub(r"\s+", " ", str(value or "").strip().lower())
        return value.strip(" .,:;|")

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
        self._scans.append(current)

        counts = {}
        best_scores = {}
        for scan in self._scans:
            for label, values in scan.items():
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
