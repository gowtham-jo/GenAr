# Version 1

Implemented, not just designed. The pieces live in three places by
design — a new report type belongs in `config/`+`prompts/` alongside the
existing ones (that's the whole point: it's not special), while the
cross-cutting tooling (provenance, evaluation) lives here.

- **New report type** (generalization proof): `config/report_types/psur_lite.yaml`,
  `prompts/psur_lite/*.txt` — reuses `src/analysis.py`'s registry unchanged.
- **Versioning / provenance**: `provenance.py` (this directory)
- **Evaluation harness**: `evaluation.py` (this directory)

Full write-up, what's implemented vs. not, and how to run each piece: see
the "Version 1" section of the top-level `README.md`.
