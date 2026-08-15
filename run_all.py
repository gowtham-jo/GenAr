"""
run_all.py — The one-command path from raw data to a DOCX report.

    python3 run_all.py --data data/Bisoprolol_icsr_sample_1068rows.xlsx

Runs the pipeline (data -> analysis -> evidence -> LLM/template/table
generation -> review packets), then IMMEDIATELY STOPS and prints the
review command — it deliberately does not auto-finalize, because the
whole point of the human-control gate is that a person looks at the
draft sections before a DOCX gets produced. Re-run with --skip-review
only for smoke-testing the pipeline mechanics (auto-approves everything,
clearly not for a real submission).

    python3 review_and_finalize.py --run-id <run_id>

does the review -> finalize -> docx steps after a human has used
review_cli.py (or hand-edited the JSON packets) to approve sections.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from src.pipeline import run_pipeline
from src.finalize_report import finalize

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))


def render_docx(run_id: str, out_name: str | None = None) -> str:
    content_path = os.path.join(REPO_ROOT, "output", f"report_content_{run_id}.json")
    out_name = out_name or f"report_output_{run_id}.docx"
    out_path = os.path.join(REPO_ROOT, "output", out_name)
    subprocess.run(
        ["node", os.path.join(REPO_ROOT, "src", "generate_docx.js"), content_path, out_path],
        check=True,
    )
    return out_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--report-type", default="pader")
    parser.add_argument("--no-llm", action="store_true", help="skip Claude calls (draft text left as placeholders)")
    parser.add_argument(
        "--skip-review",
        action="store_true",
        help="auto-approve every section and go straight to DOCX — for pipeline smoke-testing only, not a real run",
    )
    args = parser.parse_args()

    manifest = run_pipeline(args.data, args.report_type, use_llm=not args.no_llm)
    run_id = manifest["run_id"]
    print(f"\nPipeline complete. run_id = {run_id}")
    print(f"Review packets written to: {manifest['review_dir']}\n")

    if not args.skip_review:
        print("Next step — review and approve/flag each section:")
        print(f"  python3 -m src.review_cli --run-id {run_id}")
        print("\nThen finalize + render the DOCX:")
        print(f"  python3 run_all.py --data {args.data} --skip-review  # NOT recommended for a real report")
        print(f"  (or) python3 -m src.finalize_report --run-id {run_id} && node src/generate_docx.js output/report_content_{run_id}.json output/report_output_{run_id}.docx")
        return

    # --skip-review path: auto-approve everything pending, then finalize + render.
    review_dir = manifest["review_dir"]
    for entry in manifest["sections"]:
        path = os.path.join(review_dir, f"{entry['section_id']}.json")
        with open(path) as f:
            packet = json.load(f)
        if packet["status"] == "pending":
            packet["status"] = "approved"
            packet["reviewer_comment"] = "AUTO-APPROVED via --skip-review (smoke test only)"
            with open(path, "w") as f:
                json.dump(packet, f, indent=2, default=str)

    finalize(run_id)
    out_path = render_docx(run_id)
    print(f"\nDOCX written: {out_path}")


if __name__ == "__main__":
    sys.exit(main())
