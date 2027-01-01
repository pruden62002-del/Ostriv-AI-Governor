"""Run a repeatable, offline OCR benchmark against labeled Ostriv screenshots."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List


SUPPORTED_FIELDS = {"game_date", "population", "treasury"}
OCR_MAX_SIZE = (1600, 900)


def _normalized(value: Any) -> str:
    if isinstance(value, float) and math.isfinite(value):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    if isinstance(value, (int,)) and not isinstance(value, bool):
        return str(value)
    text = re.sub(r"\s+", " ", str(value or "")).strip().casefold()
    return text


def compare_fields(expected: Dict[str, Any], actual: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Compare known labels with parsed values; missing readings never count as matches."""
    comparisons = {}
    for field, expected_value in expected.items():
        actual_value = actual.get(field)
        comparisons[field] = {
            "expected": expected_value,
            "actual": actual_value,
            "match": actual_value is not None and _normalized(expected_value) == _normalized(actual_value),
        }
    return comparisons


def summarize_cases(cases: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    cases = list(cases)
    fields = [field for case in cases for field in case.get("fields", {}).values()]
    matched = sum(bool(field.get("match")) for field in fields)
    return {
        "case_count": len(cases),
        "field_count": len(fields),
        "matched_fields": matched,
        "accuracy": matched / len(fields) if fields else None,
    }


def load_manifest(path: Path) -> List[Dict[str, Any]]:
    """Load and validate the screenshot manifest, keeping image paths inside its folder."""
    manifest_path = Path(path).resolve()
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Benchmark manifest must be an object with schema_version 1.")
    raw_cases = payload.get("cases")
    if not isinstance(raw_cases, list):
        raise ValueError("Benchmark manifest 'cases' must be a list.")

    cases = []
    seen_ids = set()
    for index, item in enumerate(raw_cases):
        if not isinstance(item, dict):
            raise ValueError(f"Case {index + 1} must be an object.")
        case_id = str(item.get("id", "")).strip()
        if not case_id or case_id in seen_ids:
            raise ValueError(f"Case {index + 1} needs a unique, non-empty id.")
        seen_ids.add(case_id)
        image_name = item.get("image")
        if not isinstance(image_name, str) or not image_name.strip():
            raise ValueError(f"Case {case_id}: image must be a relative file name.")
        image_path = (manifest_path.parent / image_name).resolve()
        if not image_path.is_relative_to(manifest_path.parent):
            raise ValueError(f"Case {case_id}: image path must stay inside the manifest folder.")
        if not image_path.is_file():
            raise ValueError(f"Case {case_id}: screenshot not found: {image_path.name}")
        expected = item.get("expected")
        if not isinstance(expected, dict) or not expected:
            raise ValueError(f"Case {case_id}: expected must contain labeled fields.")
        unknown_fields = set(expected) - SUPPORTED_FIELDS
        if unknown_fields:
            raise ValueError(f"Case {case_id}: unsupported fields: {', '.join(sorted(unknown_fields))}")
        cases.append({"id": case_id, "image_path": image_path, "expected": expected})
    return cases


def run_benchmark(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Recognize the HUD on each screenshot and compare it with its human labels."""
    import numpy as np
    from PIL import Image
    from rapidocr import RapidOCR

    from app import OCRWorker
    from town_state import parse_hud_fields

    engine = RapidOCR()
    results = []
    for case in cases:
        with Image.open(case["image_path"]) as source:
            image = source.convert("RGB")
            image.thumbnail(OCR_MAX_SIZE, Image.Resampling.LANCZOS)
            ocr_result = engine(np.asarray(image))
        parsed = parse_hud_fields(OCRWorker.extract_ostriv_hud(ocr_result))
        results.append({
            "id": case["id"],
            "fields": compare_fields(case["expected"], parsed),
        })
    return results


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "manifest", type=Path,
        help="JSON manifest beside its labeled screenshots (see manifest.example.json).",
    )
    args = parser.parse_args(argv)
    try:
        cases = load_manifest(args.manifest)
        if not cases:
            print("Benchmark not run: the manifest has no labeled screenshot cases.")
            return 2
        results = run_benchmark(cases)
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"Benchmark could not run: {exc}", file=sys.stderr)
        return 2

    for case in results:
        print(f"[{case['id']}]")
        for field, result in case["fields"].items():
            status = "OK" if result["match"] else "MISS"
            print(f"  {status:4} {field}: expected={result['expected']!r}, actual={result['actual']!r}")
    summary = summarize_cases(results)
    accuracy = "n/a" if summary["accuracy"] is None else f"{summary['accuracy']:.1%}"
    print(f"\nHUD field accuracy: {summary['matched_fields']}/{summary['field_count']} ({accuracy}) across {summary['case_count']} screenshot(s)")
    return 0 if summary["accuracy"] == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())


