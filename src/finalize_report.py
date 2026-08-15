"""
finalize_report.py — Turns a run's review packets into the final
report-content JSON consumed by the DOCX generator.

The only human-control rule enforced here: a section's approved text is
`edited_text` if the reviewer provided one, else `draft_text`, and ONLY if
status == "approved". Anything "flagged" or "pending" becomes a visible
placeholder in the output ("[Section not yet approved for release]")
rather than being silently dropped or silently included — a reviewer or a
downstream QA step should never have to guess whether a section was
actually signed off.
"""

from __future__ import annotations

import argparse
import glob
import json
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACEHOLDER = "[Section not yet approved for release — see review packet for status/comment.]"


def finalize(run_id: str) -> dict:
    review_dir = os.path.join(REPO_ROOT, "output", "review", run_id)
    manifest_path = os.path.join(review_dir, "_run_manifest.json")
    with open(manifest_path) as f:
        manifest = json.load(f)

    sections_out = []
    unapproved = []

    for entry in manifest["sections"]:
        sid = entry["section_id"]
        with open(os.path.join(review_dir, f"{sid}.json")) as f:
            packet = json.load(f)

        approved = packet["status"] == "approved"
        if not approved:
            unapproved.append(sid)

        text = None
        table = None
        if packet["generation_mode"] in ("llm", "template"):
            text = (packet.get("edited_text") or packet.get("draft_text")) if approved else PLACEHOLDER
        elif packet["generation_mode"] == "table":
            # draft_table is the raw evidence dict, e.g. {"case_listing": {"case_listing": [...]}}
            # (keyed by analysis name). Flatten to the single list the DOCX renderer expects.
            if approved:
                raw = packet.get("draft_table") or {}
                table = {"case_listing": next(iter(raw.values()), {}).get("case_listing", [])}
            else:
                table = None

        sections_out.append(
            {
                "section_id": sid,
                "title": packet["title"],
                "generation_mode": packet["generation_mode"],
                "status": packet["status"],
                "text": text,
                "table": table,
            }
        )

    result = {
        "run_id": run_id,
        "report_type": manifest["report_type"],
        "generated_at": manifest["generated_at"],
        "sections": sections_out,
        "unapproved_sections": unapproved,
        "fully_approved": len(unapproved) == 0,
    }

    out_path = os.path.join(REPO_ROOT, "output", f"report_content_{run_id}.json")
    with open(out_path, "w") as f:
        json.dump(result, f, indent=2, default=str)

    print(f"Wrote {out_path}")
    if unapproved:
        print(f"WARNING: {len(unapproved)} section(s) not approved and will show as placeholders: {unapproved}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    finalize(args.run_id)
