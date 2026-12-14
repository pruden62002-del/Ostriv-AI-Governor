"""Conservative matching of observed OCR tokens to documented Ostriv UI references."""
import json
import re
from pathlib import Path


def _norm(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def load_knowledge_base(path):
    path = Path(path)
    with path.open("r", encoding="utf-8") as source:
        data = json.load(source)
    if not isinstance(data, dict) or data.get("game") != "Ostriv":
        raise ValueError("Knowledge file is not a supported Ostriv knowledge base.")
    return data


def match_observed_tokens(tokens, knowledge):
    """Return only direct label/text overlaps; never infer a mechanic from proximity."""
    matches = []
    seen = set()
    sections = (
        ("ui_elements", "element", "meaning"),
        ("concepts", "topic", "statement"),
        ("mechanics", "topic", "statement"),
    )
    for token in tokens or []:
        observed = _norm(token.get("text", ""))
        if len(observed) < 4:
            continue
        for section, label_key, description_key in sections:
            for entry in knowledge.get(section, []):
                label = _norm(entry.get(label_key, ""))
                if not label:
                    continue
                # Exact normalized label match, or complete label phrase inside OCR text.
                if observed != label and not (len(label) >= 6 and f" {label} " in f" {observed} "):
                    continue
                key = (section, entry.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                matches.append({
                    "knowledge_id": entry.get("id"),
                    "section": section,
                    "matched_label": entry.get(label_key),
                    "description": entry.get(description_key),
                    "source_title": entry.get("source_title"),
                    "source_url": entry.get("source_url"),
                    "version_scope": entry.get("version_scope"),
                    "evidence_type": entry.get("evidence_type"),
                    "confidence": entry.get("confidence"),
                    "observed_text": token.get("text"),
                    "match_type": "direct_label_overlap_candidate",
                })
    return matches


def format_knowledge_matches(matches):
    if not matches:
        return "KNOWLEDGE REFERENCES: no direct label matches. No mechanic inferred."
    lines = ["POSSIBLE KNOWLEDGE REFERENCES — verify against the visible game element."]
    for item in matches[:12]:
        lines.append(f"- {item['matched_label']}: {item.get('description') or 'No description available.'}")
        lines.append(f"  Evidence: {item.get('evidence_type', 'unknown')} / {item.get('confidence', 'unknown')} confidence")
        lines.append(f"  Version: {item.get('version_scope', 'unspecified')}")
        if item.get("source_title"):
            lines.append(f"  Source: {item['source_title']} {item.get('source_url') or ''}".rstrip())
    return "\n".join(lines)
