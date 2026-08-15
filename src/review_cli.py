"""
review_cli.py — The human-control gate.

Deliberately simple, per the challenge's "a simple approve/flag mechanism
is enough" guidance: walks every section packet in a run's review
directory, shows the reviewer the draft text (or table) next to the exact
evidence it must trace to, and asks for a decision:

  [a] approve as-is
  [e] edit the text, then approve the edited version
  [f] flag (kept out of the final report, with a required comment)
  [s] skip for now (leaves status as "pending")

finalize_report.py refuses to include any section that is not
"approved" — flagged/pending sections show up as an explicit gap in the
final document rather than silently vanishing.
"""

from __future__ import annotations

import argparse
import glob
import json
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_packet(path):
    with open(path) as f:
        return json.load(f)


def _save_packet(path, packet):
    with open(path, "w") as f:
        json.dump(packet, f, indent=2, default=str)


def review_run(run_id: str, only_pending: bool = True):
    review_dir = os.path.join(REPO_ROOT, "output", "review", run_id)
    section_files = sorted(
        p for p in glob.glob(os.path.join(review_dir, "*.json"))
        if not os.path.basename(p).startswith("_")
    )

    for path in section_files:
        packet = _load_packet(path)
        if only_pending and packet["status"] != "pending":
            continue

        print("\n" + "=" * 70)
        print(f"SECTION: {packet['title']}  (id={packet['section_id']}, mode={packet['generation_mode']})")
        print("=" * 70)
        print("\n--- Evidence (ground truth this text must trace to) ---")
        print(json.dumps(packet["evidence"], indent=2, default=str)[:2000])
        if packet.get("draft_text"):
            print("\n--- Draft text ---")
            print(packet["draft_text"])
        if packet.get("draft_table"):
            print(f"\n--- Draft table: {len(packet['draft_table'].get('case_listing', []))} rows ---")

        choice = input("\n[a]pprove / [e]dit / [f]lag / [s]kip > ").strip().lower()

        if choice == "a":
            packet["status"] = "approved"
        elif choice == "e":
            print("Enter replacement text, end with a blank line:")
            lines = []
            while True:
                line = input()
                if line == "":
                    break
                lines.append(line)
            packet["edited_text"] = "\n".join(lines)
            packet["status"] = "approved"
            packet["reviewer_comment"] = "Reviewer-edited before approval."
        elif choice == "f":
            comment = input("Reason for flagging: ").strip()
            packet["status"] = "flagged"
            packet["reviewer_comment"] = comment
        else:
            print("Skipped, left pending.")
            continue

        _save_packet(path, packet)
        print(f"-> saved as '{packet['status']}'")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--all", action="store_true", help="review all sections, not just pending ones")
    args = parser.parse_args()
    review_run(args.run_id, only_pending=not args.all)
