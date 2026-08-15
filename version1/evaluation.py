"""
version1/evaluation.py — Automated checks on generated section text,
beyond a human eyeballing it.

Two checks, deliberately simple and explainable rather than another LLM
call grading the first LLM call (which just moves the trust problem):

1. NUMERIC GROUNDING CHECK
   Extracts every number the generated text states, and checks it appears
   somewhere in that section's evidence JSON (as a raw value, a rounded
   percentage, or a comma-formatted count e.g. "1,024" for 1024). Any
   number in the text that can't be matched to the evidence is flagged as
   a possible hallucination for human review — not auto-rejected, because
   things like "2-3 paragraphs" or a MedDRA term that happens to contain a
   digit are false positives this simple approach can't fully rule out.

2. FORBIDDEN-CONCLUSION-LANGUAGE CHECK
   Scans for phrases that assert a safety conclusion the data alone can't
   establish ("no safety concerns", "causal relationship confirmed",
   "confirmed signal", etc.) per the challenge's central rule. A hit here
   is treated as a stronger signal than a numeric mismatch, since this is
   exactly the failure mode the exercise explicitly says can't ship.

This does NOT replace human review — it's a first-pass filter that makes
the human reviewer's job "check the 2 sections evaluation flagged" instead
of "reread all 6 sections closely every time." At scale (thousands of
generated reports), this is the difference between spot-checking and
exhaustive-but-infeasible manual review of every sentence.
"""

from __future__ import annotations

import glob
import json
import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# \d+ (not \d{1,3}) so plain 4+ digit numbers like "1024" match even
# without comma grouping — the earlier \d{1,3} version silently failed to
# match any ungrouped number over 3 digits, which would have made the
# grounding check blind to exactly the numbers that matter most (total
# case counts). Caught by testing against a synthetic hallucination before
# trusting this check on real output.
NUMBER_RE = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?%?\b")

FORBIDDEN_PATTERNS = [
    r"no safety concerns? (were|was) identified",
    r"no safety (issues|signals?) (were|was|identified)",
    r"causal relationship (is |was )?(confirmed|established|demonstrated)",
    r"confirmed (safety )?signal",
    r"proven to (cause|be caused by)",
    r"definitively (linked|caused|associated)",
    r"safe (and effective|for use)",
]


def _flatten_numbers(obj) -> set[str]:
    """Recursively pulls every number out of an evidence dict, plus
    plausible textual renderings of it (comma-grouped, rounded), so the
    grounding check isn't defeated by "1024" vs "1,024" formatting."""
    out = set()

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, (int, float)):
            if isinstance(o, float) and o.is_integer():
                o = int(o)
            out.add(str(o))
            if isinstance(o, int) and o >= 1000:
                out.add(f"{o:,}")
            if isinstance(o, float):
                out.add(f"{o:.1f}")
                out.add(f"{o:.1f}%")
        elif isinstance(o, str):
            # dates like 2025-01 or 2024-12-27 shouldn't be treated as
            # "numbers to ground" in the same sense — skip pure date strings
            pass

    walk(obj)
    return out


def check_numeric_grounding(text: str, evidence: dict) -> dict:
    if not text:
        return {"numbers_found_in_text": [], "ungrounded_numbers": []}
    grounded_numbers = _flatten_numbers(evidence)
    text_numbers = NUMBER_RE.findall(text)
    ungrounded = sorted(set(n for n in text_numbers if n.rstrip("%") not in grounded_numbers and n not in grounded_numbers))
    return {"numbers_found_in_text": sorted(set(text_numbers)), "ungrounded_numbers": ungrounded}


def check_forbidden_language(text: str) -> list[str]:
    if not text:
        return []
    hits = []
    lowered = text.lower()
    for pattern in FORBIDDEN_PATTERNS:
        if re.search(pattern, lowered):
            hits.append(pattern)
    return hits


def evaluate_section_packet(packet: dict) -> dict:
    text = packet.get("edited_text") or packet.get("draft_text")
    if packet.get("generation_mode") != "llm" or not text:
        return {"section_id": packet["section_id"], "skipped": True, "reason": "not an LLM-generated text section"}

    grounding = check_numeric_grounding(text, packet.get("evidence", {}))
    forbidden = check_forbidden_language(text)

    return {
        "section_id": packet["section_id"],
        "skipped": False,
        "n_numbers_in_text": len(grounding["numbers_found_in_text"]),
        "n_ungrounded_numbers": len(grounding["ungrounded_numbers"]),
        "ungrounded_numbers": grounding["ungrounded_numbers"],
        "forbidden_language_hits": forbidden,
        "needs_human_attention": bool(grounding["ungrounded_numbers"]) or bool(forbidden),
    }


def evaluate_run(run_id: str) -> dict:
    review_dir = os.path.join(REPO_ROOT, "output", "review", run_id)
    results = []
    for path in sorted(glob.glob(os.path.join(review_dir, "*.json"))):
        if os.path.basename(path).startswith("_"):
            continue
        with open(path) as f:
            packet = json.load(f)
        results.append(evaluate_section_packet(packet))

    flagged = [r for r in results if not r.get("skipped") and r["needs_human_attention"]]
    summary = {
        "run_id": run_id,
        "n_sections_evaluated": len([r for r in results if not r.get("skipped")]),
        "n_sections_needing_attention": len(flagged),
        "sections_needing_attention": [r["section_id"] for r in flagged],
        "results": results,
    }
    out_path = os.path.join(review_dir, "_evaluation_report.json")
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=2)
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    summary = evaluate_run(args.run_id)
    print(json.dumps(summary, indent=2))
