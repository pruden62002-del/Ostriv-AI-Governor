"""Run a repeatable, offline OCR benchmark against labeled Ostriv screenshots."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List


HUD_FIELDS = {"game_date", "population", "treasury"}
RESOURCE_COLUMNS = {"Stored", "Produced", "Imported", "Bought", "Spent", "Exported", "Sold", "Perished"}
TRADE_FIELDS = {"type", "partner", "travel", "visit", "spending", "selected_good", "quantity", "offers", "demands"}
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


def flatten_expected(expected: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten optional HUD and resource labels into comparable field names."""
    flattened = {key: value for key, value in expected.items() if key in HUD_FIELDS}
    for resource, columns in (expected.get("resources") or {}).items():
        for column, value in columns.items():
            flattened[f"resource:{resource}.{column}"] = value
    for field, value in (expected.get("trade") or {}).items():
        flattened[f"trade:{field}"] = value
    return flattened


def parse_trade_summary(text: str) -> Dict[str, Any]:
    """Convert the existing readable trade summary to benchmarkable fields."""
    parsed = {}
    for line in str(text or "").splitlines():
        key, separator, value = line.partition(":")
        if not separator:
            continue
        key = key.strip().upper()
        value = value.strip()
        if key == "TRADE SCREEN":
            parsed["type"] = value
        elif key in {"PARTNER", "TRAVEL", "VISIT", "SPENDING", "OFFERS", "DEMANDS"}:
            parsed[key.casefold()] = value
        elif key == "SELECTED GOOD":
            parts = re.split(r"\s+[—–-]\s+", value, maxsplit=1)
            if len(parts) == 2:
                parsed["selected_good"], parsed["quantity"] = parts[0].strip(), parts[1].strip()
    return parsed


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
        unknown_fields = set(expected) - HUD_FIELDS - {"resources", "trade"}
        if unknown_fields:
            raise ValueError(f"Case {case_id}: unsupported fields: {', '.join(sorted(unknown_fields))}")
        resource_labels = expected.get("resources", {})
        if not isinstance(resource_labels, dict):
            raise ValueError(f"Case {case_id}: resources must map row names to labeled columns.")
        for resource, columns in resource_labels.items():
            if not isinstance(resource, str) or not resource.strip() or not isinstance(columns, dict) or not columns:
                raise ValueError(f"Case {case_id}: each resource needs a name and labeled columns.")
            unknown_columns = set(columns) - RESOURCE_COLUMNS
            if unknown_columns:
                raise ValueError(f"Case {case_id}: unsupported resource columns: {', '.join(sorted(unknown_columns))}")
        trade_labels = expected.get("trade", {})
        if not isinstance(trade_labels, dict):
            raise ValueError(f"Case {case_id}: trade must map supported field names to labels.")
        unknown_trade_fields = set(trade_labels) - TRADE_FIELDS
        if unknown_trade_fields:
            raise ValueError(f"Case {case_id}: unsupported trade fields: {', '.join(sorted(unknown_trade_fields))}")
        if not flatten_expected(expected):
            raise ValueError(f"Case {case_id}: expected must contain at least one supported label.")
        cases.append({"id": case_id, "image_path": image_path, "expected": expected})
    return cases


def run_benchmark(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Recognize the HUD on each screenshot and compare it with its human labels."""
    import numpy as np
    from PIL import Image
    from rapidocr import RapidOCR

    from app import OCRWorker, parse_resource_snapshot
    from ocr_geometry import prepare_ocr_image
    from town_state import parse_hud_fields

    engine = RapidOCR()
    results = []
    for case in cases:
        with Image.open(case["image_path"]) as source:
            image = prepare_ocr_image(source.convert("RGB"), OCR_MAX_SIZE)
            analysis_size = image.size
            ocr_result = engine(np.asarray(image))
        parsed = parse_hud_fields(OCRWorker.extract_ostriv_hud(ocr_result, analysis_size))
        resource_text = OCRWorker.extract_ostriv_resources(ocr_result, analysis_size)
        resources = parse_resource_snapshot(resource_text)
        actual = {key: value for key, value in parsed.items() if key in HUD_FIELDS}
        for row in resources:
            for column, value in row.get("values", {}).items():
                actual[f"resource:{row.get('resource')}.{column}"] = value
        for field, value in parse_trade_summary(OCRWorker.extract_ostriv_trade(ocr_result, analysis_size)).items():
            actual[f"trade:{field}"] = value
        results.append({
            "id": case["id"],
            "fields": compare_fields(flatten_expected(case["expected"]), actual),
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
    print(f"\nOCR field accuracy: {summary['matched_fields']}/{summary['field_count']} ({accuracy}) across {summary['case_count']} screenshot(s)")
    return 0 if summary["accuracy"] == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())




