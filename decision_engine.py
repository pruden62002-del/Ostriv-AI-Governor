"""Conservative, offline town-review logic for Ostriv AI Governor.

This module only ranks observations already extracted by OCR. It does not
infer hidden game state, calculate rates from cumulative counters, or issue
mouse/keyboard commands.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List


PRIORITY = {"URGENT": 0, "ATTENTION": 1, "INFO": 2}


def _add(items: List[Dict[str, Any]], priority: str, title: str,
         evidence: str, next_check: str, confidence: str = "medium") -> None:
    items.append({
        "priority": priority,
        "title": title,
        "evidence": evidence,
        "next_check": next_check,
        "confidence": confidence,
        "mode": "inspect_only",
    })


def build_town_review(events: Iterable[Dict[str, Any]],
                      resource_snapshot: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Build a deterministic, explainable review from current-scan evidence.

    A missing value is unknown, not zero. Resource rows are assessed
    independently; this function never sums category totals and components.
    """
    findings: List[Dict[str, Any]] = []
    event_list = list(events or [])
    resources = list(resource_snapshot or [])

    for event in event_list:
        category = str(event.get("category", "UNKNOWN")).upper()
        severity = str(event.get("severity", "INFO")).upper()
        evidence = str(event.get("text", category))[:180]
        if category in {"ILLNESS", "DEATH"}:
            _add(findings, "URGENT", category, evidence,
                 "Inspect the affected person/household and current town notifications.",
                 "high" if severity == "URGENT" else "medium")
        elif category == "STORAGE FULL":
            _add(findings, "ATTENTION", "Storage capacity warning", evidence,
                 "Identify the affected building and stored goods before changing capacity.")
        elif category == "FOOD VARIETY":
            _add(findings, "ATTENTION", "Food variety warning", evidence,
                 "Inspect household access and the available mix of food types.")
        elif category == "WORKER SHORTAGE":
            _add(findings, "ATTENTION", "Labor shortage warning", evidence,
                 "Check staffing, illness, workplace access, and labor allocation.")
        elif category == "DELIVERY CART SHORTAGE":
            _add(findings, "ATTENTION", "Delivery capacity warning", evidence,
                 "Inspect usable carts and assignments before retrying deliveries.")
        elif category == "ACCESS / LOGISTICS":
            _add(findings, "ATTENTION", "Access or logistics warning", evidence,
                 "Inspect the affected route, entrance, and supplying building.")
        elif category == "PRODUCTION WARNING":
            _add(findings, "ATTENTION", "Production interruption", evidence,
                 "Inspect the building's staffing and required input materials.")
        elif category == "MESSENGER ARRIVAL":
            settlement = event.get("settlement")
            detail = f"Messenger from {settlement}" if settlement else evidence
            _add(findings, "INFO", "Trade review available", detail,
                 "Open the trade screen and review offers and demands; no trade is placed.")
    
    for row in resources:
        name = str(row.get("resource", "Unknown resource"))
        values = row.get("values") or {}
        stored = values.get("Stored")
        spent = values.get("Spent")
        perished = values.get("Perished")

        # Only explicit zero is actionable evidence; None remains unknown.
        if stored == 0 and isinstance(spent, int) and spent > 0:
            _add(findings, "ATTENTION", f"Possible stockout: {name}",
                 f"Stored is explicitly 0; Spent counter is {spent:,}.",
                 "Inspect the supplying building and current availability. A cumulative counter is not a consumption rate.")
        if isinstance(perished, int) and perished > 0:
            _add(findings, "ATTENTION", f"Recorded spoilage: {name}",
                 f"Perished counter is {perished:,}.",
                 "Inspect storage conditions and the resource's handling. The counter is cumulative, not a rate.")

    findings.sort(key=lambda item: (PRIORITY.get(item["priority"], 9), item["title"]))
    return {
        "status": "review_only",
        "finding_count": len(findings),
        "findings": findings,
        "safety_note": (
            "Recommendations are inspection prompts based only on visible current-scan evidence. "
            "No game controls are active. Unknown OCR values remain unknown; do not combine "
            "category totals with their component rows."
        ),
    }


def format_town_review(review: Dict[str, Any]) -> str:
    """Render the structured review as readable dashboard text."""
    lines = ["OFFLINE TOWN REVIEW — evidence-ranked; inspection only"]
    findings = review.get("findings", [])
    if not findings:
        lines.append("No actionable signals found in the current readable observations.")
    else:
        for item in findings[:12]:
            lines.append(
                f'[{item["priority"]}] {item["title"]} '
                f'(confidence: {item["confidence"]})'
            )
            lines.append(f'  Evidence: {item["evidence"]}')
            lines.append(f'  Next check: {item["next_check"]}')
    lines.append(review.get("safety_note", "No game controls are active."))
    return "\n".join(lines)
