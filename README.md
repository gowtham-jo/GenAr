# GenAR AI Engineering Challenge — Bisoprolol PADER Generator

A small system that turns raw ICSR safety data into a structured,
evidence-backed PADER-style report. The design goal throughout: **every
number in the output traces back to a Python function, not to the model's
arithmetic**, and adding a second report type should cost configuration,
not new code — see [Version 1](#version-1) for proof of that second claim.

See `architecture.md` for the full diagram and component rationale.

## How to run it

```bash
pip install -r requirements.txt
npm install                              # installs docx (Node) for report rendering
export ANTHROPIC_API_KEY=sk-ant-...      # required for LLM-generated sections

# 1. Run the pipeline: data -> analysis -> evidence -> generation -> review packets
python3 run_all.py --data data/Bisoprolol_icsr_sample_1068rows.xlsx
# prints a run_id, e.g. 20260815T120238Z

# 2. Human review: approve, edit, or flag each generated section
python3 -m src.review_cli --run-id <run_id>

# 3. Finalize + render the DOCX (only after review)
python3 -m src.finalize_report --run-id <run_id>
node src/generate_docx.js output/report_content_<run_id>.json output/report_output_<run_id>.docx

# Optional: Version 1 checks
python3 -m version1.evaluation --run-id <run_id>      # automated grounding check
python3 -m version1.provenance save --run-id <run_id> --data data/Bisoprolol_icsr_sample_1068rows.xlsx --report-type pader
```

For a quick mechanical smoke test without a live API key or manual review
(auto-approves everything — **not** how a real report should be produced):
```bash
python3 run_all.py --data data/Bisoprolol_icsr_sample_1068rows.xlsx --no-llm --skip-review
```

The dataset itself is not included in this zip per the submission guide —
drop `Bisoprolol_icsr_sample_1068rows.xlsx` (or `.csv`) into `data/` before
running.

## Architecture

See `architecture.md` for the diagram. In short:

```
raw data -> data_layer.py (validate, dedupe, normalize)
         -> analysis.py (deterministic Python analyses, registry-based)
         -> evidence.py (per-section: pull ONLY the analyses that section declared)
         -> [llm | template | table] generation, per section's config
         -> review packet (JSON, status: pending/approved/flagged)
         -> human review (review_cli.py)
         -> finalize_report.py (only "approved" content survives)
         -> generate_docx.js (pure rendering, no logic)
```

Report structure (which sections exist, which analyses each one needs,
whether it's LLM-generated/templated/tabular) lives in
`config/report_types/pader.yaml` — not in code.

## Where AI is used vs. deterministic code, and why

| Task | Deterministic (Python) | LLM (Claude) |
|---|---|---|
| Case dedup, reaction explosion | ✅ `data_layer.py` | |
| Total cases, serious/non-serious counts | ✅ `analysis.py` | |
| Demographics, top reactions, monthly trends | ✅ `analysis.py` | |
| Case listing table | ✅ rendered directly | |
| "No history-of-actions data was supplied" | ✅ fixed template text | |
| Narrative Summary, Reaction Analysis, Trends prose | | ✅ writes prose *from* the numbers above |

The rule I used: **if Python can compute an exact answer, Python computes
it.** The LLM's job is narrower than "analyze the data" — it's synthesizing
already-computed, already-correct numbers into readable prose, choosing
which of several computed facts are worth foregrounding in a given
section, and phrasing things at the right level of certainty (observation
vs. derived pattern vs. — explicitly never — an unsupported conclusion).
Five sections use an LLM call; three don't, because an LLM call there
would only add risk (inventing plausible-sounding history-of-actions text,
say) with no compensating benefit over a direct render.

## Prompts

Full text lives in `prompts/` — nothing here is paraphrased for the README.

**`prompts/system_prompt.txt`** (shared across every LLM call — the rules
that don't change per section: only state numbers present in the evidence
JSON, never convert an observation into a safety conclusion, plain prose
output, neutral tone). This is a system prompt because it's identical
regardless of which section or report type is being generated.

**Per-section prompt** (example: `prompts/pader/narrative_summary.txt`) —
dynamically assembled per call, containing only that section's evidence:

```
Section: Narrative Summary and Analysis

Reporting period: {{REPORTING_PERIOD}}

Approved analysis results:
{{EVIDENCE_JSON}}

Instructions:
Write 2-4 paragraphs giving an overall understanding of the safety
information received during the reporting period, using only the figures
above. Cover, in this order where the data supports it: total case volume
and the serious/non-serious split; the demographic shape of the reporting
population (age, sex, country) at a high level, not an exhaustive list;
which reactions were most frequently reported overall and among serious
cases; and the general outcome pattern. Distinguish clearly between
"X cases reported reaction Y" (observed data) and "reaction Y was the most
frequently reported reaction" (derived analysis, allowed) — do not add a
third layer of interpretation ("this may indicate...") anywhere in this
section.
```

`{{EVIDENCE_JSON}}` is filled by `evidence.py` with exactly the analyses
that section's YAML config declared under `requires` — e.g.
`narrative_summary` gets `case_volume`, `demographics_age/sex/country`,
`top_reactions`, `top_serious_reactions`, `outcomes`, `monthly_case_trend`.
It does **not** get the raw case listing, the full reaction-by-age
breakdown, or any other section's evidence — keeping the context scoped is
what let me keep prompts short and section-specific rather than one giant
prompt with everything in it that the model has to selectively ignore.

Why a system prompt vs. dynamic assembly: anything true regardless of
section (grounding rules, tone, output format) is system; anything that
varies by section (which numbers, what to cover, in what order) is
assembled per call. This split is also what makes adding a new report type
(see Version 1) cheap — the system prompt is reused unchanged; only new
section prompt files and a YAML config are needed.

## Grounding — how a generated sentence is known to trace to data

Three layers, from cheapest to most rigorous:

1. **Structural**: the LLM literally cannot see any number that isn't in
   the evidence JSON it was given — there's no raw CSV access, no other
   tool, no path to a number outside what `evidence.py` assembled. This is
   enforced by what's passed to the API call, not by asking the model
   nicely.
2. **Prompted**: the system prompt explicitly forbids computing/estimating
   new numbers and forbids converting an observation into a conclusion.
3. **Checked**: `version1/evaluation.py` parses every number the generated
   text states and verifies it appears in that section's evidence JSON
   (accounting for comma-formatting and rounding). It also scans for
   forbidden-conclusion phrases ("no safety concerns were identified",
   "causal relationship confirmed", etc.) per the challenge's central
   rule. Anything unmatched is flagged `needs_human_attention` — not
   auto-rejected, since a MedDRA term with a digit in it or a legitimate
   paraphrase can produce a false positive, but it turns "reread every
   sentence of every section" into "check the 1-2 sections evaluation
   flagged."

I deliberately did **not** build a second LLM call that "checks" the
first one — that just relocates the trust problem to a different prompt.
The evaluation check is regex/parsing against ground truth, not another
model's opinion.

## How I'd evaluate this at scale (1,000 reports, not one)

- **Automated grounding pass on every report** (already built —
  `version1/evaluation.py`) run as a required gate before a report can
  reach "approved," not an optional afterthought. At 1,000 reports this
  turns from "run once, eyeball" into a CI-style pass/fail step with a
  dashboard of flag rates over time.
- **Track the flag rate per section type and per prompt version** (the
  provenance hashing in `version1/provenance.py` already ties a run to
  the exact prompt file used). If `trends` sections flag 3x more often
  than `summary_analysis_cases`, that prompt needs work — this is
  something you can only see in aggregate, not from one report.
- **Sample-based human audit, not full re-review**: once the automated
  check's false-positive/negative rate is known from early batches
  (compare its flags against a human's independent read of the same
  reports), a random 5-10% human audit of *un-flagged* reports catches
  what the automated check misses, without re-reading everything.
- **Golden-set regression tests**: a handful of hand-verified
  (evidence JSON -> expected report text properties, not exact text)
  cases that get re-checked whenever a prompt or model changes, so a
  "small" prompt tweak that silently breaks grounding on an edge case
  (all-NULL-phrase cases, a country with 1 case, a month with zero
  reports) gets caught before it ships to 1,000 reports.
- **Cross-report consistency checks**: e.g. the sum of `age_group_counts`
  across a report's own sections should equal `total_cases` — a cheap
  internal-consistency check that doesn't need ground truth at all, just
  arithmetic the report should already satisfy by construction.

## Known limitations

- **No live-generated report is included in this zip.** I did not have
  an Anthropic API key available while building this in the sandboxed
  environment used to develop it. Every piece of the pipeline up to and
  including the Claude API call is built and tested (prompt assembly,
  evidence scoping, response handling); what's missing is one real
  end-to-end run. `report_output_placeholder_run.docx` in `output/` was
  produced with `--no-llm --skip-review` for structural verification only
  — its section text is explicitly labeled as a placeholder, not real
  model output. **Running `run_all.py` with a real `ANTHROPIC_API_KEY`
  produces the actual report.**
- **Case-version dedup is a judgment call.** 41 `safetyreportid`s appear
  with multiple `safetyreportversion` values; I take the latest version as
  authoritative. This matches how ICSR amendments normally work, but the
  starter guide doesn't spell this out explicitly — a different reasonable
  reading (e.g. treating each version as a separate row) would shift case
  counts slightly.
- **The reaction/outcome comma-split assumes no MedDRA term contains a
  literal comma.** True for standard MedDRA PTs, but not something I
  verified exhaustively — `data_layer.py`'s validation report does flag
  rows where the reaction and outcome list lengths don't match, as a
  proxy check.
- **Age bucketing only uses rows where the age unit is `year`.** A small
  number of ages recorded in other units (months, days — not observed in
  this dataset, but the field allows it) fall into "Unknown/Not
  Applicable" rather than being converted, since unit-conversion edge
  cases (e.g. is "18 months" pediatric or adult?) felt like exactly the
  kind of silent judgment call that shouldn't happen without a human
  decision.
- **The numeric-grounding evaluation check has real false-positive/negative
  potential.** It's a first-pass filter, not a certification — see
  "Evaluation" above. A number embedded in an unusual phrase, or a
  legitimate restatement like "roughly a quarter of cases" (correctly
  avoiding a specific number, but also not literally matching one) isn't
  handled specially.
- **No expectedness (labelled/unlabelled) analysis.** No product label was
  supplied, so this is out of scope per the starter guide — explicitly not
  attempted rather than silently omitted.
- **DOCX case listing table caps at 200 rows** for the DOCX render (to
  keep the document a reasonable size); the full listing exists in
  `evidence.py`'s `case_listing` analysis and the review packet JSON, just
  not fully paginated into the DOCX itself.
- **No auth, no persistence beyond the filesystem, single-tenant.**
  Appropriate for a Version 0 prototype per the challenge's scope note;
  would need real infrastructure (a database instead of JSON files, an
  actual review UI instead of a CLI, auth) for production use.

## Models used

Claude (Anthropic API), model configurable via the `CLAUDE_MODEL`
environment variable (`src/llm_client.py`), defaulting to
`claude-sonnet-4-5`.

---

# Version 1

Implemented (not just designed) — three pieces, each demonstrating a
different generalization axis:

## 1. A second report type, as pure configuration

`config/report_types/psur_lite.yaml` + `prompts/psur_lite/*.txt` define a
simplified PSUR-style report. **Zero lines changed in `src/analysis.py`,
`src/pipeline.py`, `src/evidence.py`, or `src/generate_docx.js`** to add
it — confirmed by running:

```bash
python3 -m src.pipeline --data data/Bisoprolol_icsr_sample_1068rows.xlsx --report-type psur_lite --no-llm
```

Its `safety_findings_summary` section reuses the *identical* analysis
functions (`case_volume`, `seriousness_criteria_breakdown`, `top_reactions`,
`top_serious_reactions`, `outcomes`) that PADER's `narrative_summary`
section uses — same registry entries, different section name, different
prompt framing. This is the concrete version of "how much of Version 0
would survive a request to support PSUR/PBRER/DSUR/CSR unmodified": the
entire analysis layer and the entire pipeline/evidence/rendering machinery
survive; only report-specific config and prompt text are new. A real PSUR
would need additional sections this dataset can't support (benefit-risk
evaluation against efficacy data, reference safety information comparison)
— intentionally not faked, rather than padding this out with sections that
would have to invent data.

## 2. Versioning / provenance (`version1/provenance.py`)

Hashes the raw data file, every analysis function's source code, every
prompt file, and records the model name, per run. Answers "what actually
produced report run X" and supports diffing two runs to see exactly what
changed (a prompt edit, a data refresh, a model swap):

```bash
python3 -m version1.provenance save --run-id <id> --data <path> --report-type pader
python3 -m version1.provenance diff --run-a <id1> --run-b <id2>
```

## 3. Evaluation (`version1/evaluation.py`)

Covered above under "Grounding" and "how I'd evaluate at scale" — an
automated numeric-grounding + forbidden-language checker that runs against
every generated section, independent of and prior to human review. Built,
tested against synthetic hallucinated/clean examples, and caught (and let
me fix) a real bug in its own number-matching regex during that testing —
detail worth knowing about a system whose entire premise is "check the
model's output automatically": the checker itself needs the same rigor
applied to it.

## What I'd build next (not yet implemented)

- **Section dependency declarations as an explicit DAG** rather than a
  flat `requires` list — currently sections can't depend on *each other's
  output* (only on raw analyses), which is fine for PADER/PSUR-lite but
  would matter for a report type where one section's conclusion legitimately
  feeds another's framing.
- **Evidence tracing UI** — click a sentence in the rendered report, see
  the exact evidence sub-object it came from. The data already supports
  this (every packet keeps the full evidence JSON next to the generated
  text); it's a rendering/UI problem, not a data problem, and was lower
  priority than getting the evaluation harness actually working correctly.
- **A real review UI** instead of a CLI — `review_cli.py` is intentionally
  minimal per the "a simple approve/flag mechanism is enough" guidance,
  but a browser-based diff view (evidence next to draft text, inline edit)
  would scale much better past a handful of reports.
