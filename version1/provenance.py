"""
version1/provenance.py — Versioning & provenance tracking.

Answers "which dataset, which analysis code, which prompt text, which
model produced this specific report?" for any given run_id. This matters
because in a real system, prompts get tuned, analysis functions get
fixed, and the underlying data export changes month to month — without
this, a reviewer questioning report #47 has no way to know what actually
generated it.

Approach: hash the things that matter (raw data file, each analysis
function's source, each prompt template file, model name) and record them
alongside the run manifest. Two runs with identical hashes across the
board are provably reproducible-equivalent; a diff immediately shows what
changed between two report versions.

This is intentionally lightweight (file hashes + a JSON record) rather
than a full experiment-tracking system — proportionate to what a
prototype needs, not a rebuild of MLflow.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from src.analysis import get_registry  # noqa: E402


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def build_provenance_record(run_id: str, data_path: str, report_type: str, model: str | None) -> dict:
    registry = get_registry()
    analysis_hashes = {
        name: _sha256_text(inspect.getsource(fn)) for name, fn in registry.items()
    }

    config_path = os.path.join(REPO_ROOT, "config", "report_types", f"{report_type}.yaml")
    prompt_hashes = {}
    prompts_dir = os.path.join(REPO_ROOT, "prompts")
    for root, _, files in os.walk(prompts_dir):
        for fname in files:
            if fname.endswith(".txt"):
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, REPO_ROOT)
                prompt_hashes[rel] = _sha256_file(full)

    record = {
        "run_id": run_id,
        "report_type": report_type,
        "model": model,
        "data_file": os.path.basename(data_path),
        "data_file_hash": _sha256_file(data_path) if os.path.exists(data_path) else None,
        "report_config_hash": _sha256_file(config_path) if os.path.exists(config_path) else None,
        "analysis_function_hashes": analysis_hashes,
        "prompt_file_hashes": prompt_hashes,
    }
    return record


def save_provenance(run_id: str, data_path: str, report_type: str, model: str | None = None):
    record = build_provenance_record(run_id, data_path, report_type, model)
    out_dir = os.path.join(REPO_ROOT, "output", "review", run_id)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "_provenance.json")
    with open(out_path, "w") as f:
        json.dump(record, f, indent=2)
    return out_path


def diff_provenance(run_id_a: str, run_id_b: str) -> dict:
    """Returns which components changed between two runs — the core
    'why does report B look different from report A' answer."""
    def _load(run_id):
        path = os.path.join(REPO_ROOT, "output", "review", run_id, "_provenance.json")
        with open(path) as f:
            return json.load(f)

    a, b = _load(run_id_a), _load(run_id_b)
    diff = {}
    for key in ("model", "data_file_hash", "report_config_hash"):
        if a.get(key) != b.get(key):
            diff[key] = {"a": a.get(key), "b": b.get(key)}

    changed_analyses = [
        name for name in set(a["analysis_function_hashes"]) | set(b["analysis_function_hashes"])
        if a["analysis_function_hashes"].get(name) != b["analysis_function_hashes"].get(name)
    ]
    if changed_analyses:
        diff["changed_analysis_functions"] = changed_analyses

    changed_prompts = [
        name for name in set(a["prompt_file_hashes"]) | set(b["prompt_file_hashes"])
        if a["prompt_file_hashes"].get(name) != b["prompt_file_hashes"].get(name)
    ]
    if changed_prompts:
        diff["changed_prompt_files"] = changed_prompts

    return diff


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_save = sub.add_parser("save")
    p_save.add_argument("--run-id", required=True)
    p_save.add_argument("--data", required=True)
    p_save.add_argument("--report-type", default="pader")
    p_save.add_argument("--model", default=None)

    p_diff = sub.add_parser("diff")
    p_diff.add_argument("--run-a", required=True)
    p_diff.add_argument("--run-b", required=True)

    args = parser.parse_args()
    if args.cmd == "save":
        path = save_provenance(args.run_id, args.data, args.report_type, args.model)
        print(f"Wrote {path}")
    elif args.cmd == "diff":
        print(json.dumps(diff_provenance(args.run_a, args.run_b), indent=2))
