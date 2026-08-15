"""
evidence.py — Turns a section's declared `requires` list into a scoped
evidence packet, and fills that packet into the section's prompt template.

This is the piece that keeps context minimal: a section only ever sees the
analysis results it explicitly listed in the report-type config. The LLM
never sees the raw dataframe, the full analysis registry, or any other
section's evidence. If a future section needs a new analysis, it's added
to `requires` in the YAML and to the analysis registry — nothing here
changes.
"""

from __future__ import annotations

import json
import pandas as pd

from .analysis import run_analysis


def assemble_evidence(section_cfg: dict, cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    """Runs every analysis this section declared and merges results into
    one dict. Analysis names are namespaced by their own keys already
    (e.g. 'case_volume' returns {'total_cases': ..., ...}), so we just
    merge them into one flat evidence dict keyed by analysis name."""
    evidence = {}
    for name in section_cfg.get("requires", []):
        evidence[name] = run_analysis(name, cases, reactions)
    return evidence


def render_prompt(prompt_template: str, evidence: dict, reporting_period: dict | None = None) -> str:
    """Fills the {{EVIDENCE_JSON}} and {{REPORTING_PERIOD}} placeholders.
    Deliberately NOT using str.format — the evidence JSON itself contains
    literal { } characters which would collide with format-string syntax."""
    filled = prompt_template.replace(
        "{{EVIDENCE_JSON}}", json.dumps(evidence, indent=2, default=str)
    )
    if "{{REPORTING_PERIOD}}" in filled:
        rp = reporting_period or {}
        rp_str = f"{rp.get('period_start', '?')} to {rp.get('period_end', '?')}"
        filled = filled.replace("{{REPORTING_PERIOD}}", rp_str)
    return filled
