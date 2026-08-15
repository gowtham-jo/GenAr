"""
pipeline.py — Orchestrates: data -> validate -> analyze -> evidence ->
generate (LLM/template/table) -> write review packets.

Nothing in this file is "final." Its output is a set of per-section review
packets under output/review/ — each one pending human approval. A separate
step (finalize_report.py) turns approved packets into the DOCX. This is
the human-control gate: no generated sentence reaches the final document
without a packet that says {"status": "approved"}.
"""

from __future__ import annotations

import json
import os
import yaml
from datetime import datetime, timezone

from .data_layer import load_and_normalize
from .analysis import run_analysis
from .evidence import assemble_evidence, render_prompt
from .llm_client import ClaudeSectionWriter, LLMUnavailableError

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_text(rel_path: str) -> str:
    with open(os.path.join(REPO_ROOT, rel_path), encoding="utf-8") as f:
        return f.read()


def _render_template_section(evidence: dict) -> str:
    """generation_mode: 'template' sections — plain deterministic text
    filling, used where an LLM call would add risk (fixed statements,
    header data) rather than value."""
    if "history_of_actions" in evidence:
        supplied = evidence["history_of_actions"]["actions_data_supplied"]
        if not supplied:
            return (
                "No history-of-actions data (e.g. labeling changes, safety-related "
                "studies, regulatory communications) was supplied for this exercise. "
                "Per the reporting requirements, this section explicitly states that "
                "no such information was provided, rather than inferring or omitting it."
            )
    if "reporting_period" in evidence:
        rp = evidence["reporting_period"]
        cv = evidence.get("case_volume", {})
        return (
            f"Product: Bisoprolol\n"
            f"Report Type: PADER (simplified, per this exercise)\n"
            f"Reporting Period: {rp.get('period_start')} to {rp.get('period_end')}\n"
            f"Total cases in period: {cv.get('total_cases', 'N/A')}"
        )
    return "[No template renderer defined for this evidence shape.]"


def _render_table_section(evidence: dict) -> dict:
    """generation_mode: 'table' sections — return structured data as-is
    for the DOCX writer to render as a table. No prose synthesis at all."""
    return evidence


def load_report_config(report_type: str) -> dict:
    path = os.path.join(REPO_ROOT, "config", "report_types", f"{report_type}.yaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_pipeline(data_path: str, report_type: str = "pader", run_id: str | None = None,
                  use_llm: bool = True) -> dict:
    """Runs the full pipeline and writes review packets. Returns a summary
    dict (also written to output/review/{run_id}/_run_manifest.json) that
    Version 1's versioning/provenance layer builds on."""
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    review_dir = os.path.join(REPO_ROOT, "output", "review", run_id)
    os.makedirs(review_dir, exist_ok=True)

    cases, reactions, validation_report = load_and_normalize(data_path)
    if not validation_report.is_clean_enough():
        raise RuntimeError(f"Data validation failed: {validation_report.to_dict()}")

    with open(os.path.join(review_dir, "_validation_report.json"), "w") as f:
        json.dump(validation_report.to_dict(), f, indent=2)

    config = load_report_config(report_type)
    system_prompt = _read_text("prompts/system_prompt.txt")
    writer = ClaudeSectionWriter() if use_llm else None

    reporting_period_evidence = run_analysis("reporting_period", cases, reactions)

    section_manifest = []
    for section in config["sections"]:
        sid = section["id"]
        evidence = assemble_evidence(section, cases, reactions)
        mode = section["generation_mode"]

        packet = {
            "run_id": run_id,
            "report_type": report_type,
            "section_id": sid,
            "title": section["title"],
            "generation_mode": mode,
            "requires": section.get("requires", []),
            "evidence": evidence,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": writer.model if (mode == "llm" and writer) else None,
            "status": "pending",  # pending | approved | flagged
            "reviewer_comment": "",
            "edited_text": None,
        }

        if mode == "llm":
            template = _read_text(section["prompt_file"])
            user_prompt = render_prompt(template, evidence, reporting_period_evidence)
            packet["prompt_sent"] = {"system": system_prompt, "user": user_prompt}
            if use_llm:
                try:
                    draft = writer.generate_section(system_prompt, user_prompt)
                except LLMUnavailableError as e:
                    draft = f"[LLM GENERATION SKIPPED: {e}]"
                    packet["status"] = "flagged"
                    packet["reviewer_comment"] = "Auto-flagged: LLM call failed, see draft_text."
            else:
                draft = "[LLM generation skipped: use_llm=False]"
            packet["draft_text"] = draft

        elif mode == "template":
            packet["draft_text"] = _render_template_section(evidence)
            packet["status"] = "approved"  # deterministic text, no LLM claim to check
            packet["reviewer_comment"] = "Auto-approved: deterministic template output, no LLM involved."

        elif mode == "table":
            packet["draft_table"] = _render_table_section(evidence)
            packet["draft_text"] = None
            packet["status"] = "approved"
            packet["reviewer_comment"] = "Auto-approved: rendered directly from data as a table, no LLM involved."

        with open(os.path.join(review_dir, f"{sid}.json"), "w") as f:
            json.dump(packet, f, indent=2, default=str)

        section_manifest.append({"section_id": sid, "generation_mode": mode, "status": packet["status"]})

    manifest = {
        "run_id": run_id,
        "report_type": report_type,
        "data_path": data_path,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sections": section_manifest,
        "review_dir": review_dir,
    }
    with open(os.path.join(review_dir, "_run_manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    return manifest


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--report-type", default="pader")
    parser.add_argument("--no-llm", action="store_true")
    args = parser.parse_args()

    result = run_pipeline(args.data, args.report_type, use_llm=not args.no_llm)
    print(json.dumps(result, indent=2))
