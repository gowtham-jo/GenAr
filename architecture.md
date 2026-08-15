# Architecture

```mermaid
flowchart TD
    A["Raw ICSR data\n(CSV/XLSX)"] --> B["data_layer.py\nload + validate + normalize"]
    B --> C1["cases_df\n1 row per case,\nlatest report version"]
    B --> C2["reactions_df\n1 row per case+reaction\n(exploded)"]
    B --> V["ValidationReport\n(data quality notes,\nshown to reviewer)"]

    C1 --> D["analysis.py\ndeterministic analysis registry\n(pure Python/pandas, no LLM)"]
    C2 --> D

    CFG["config/report_types/*.yaml\nsections declare which\nanalyses they need"] --> E["evidence.py\nassemble SCOPED evidence packet\n(only what this section asked for)"]
    D --> E

    E -->|generation_mode: llm| F1["prompts/*.txt\nsystem prompt + section prompt\nfilled with evidence JSON"]
    F1 --> G["llm_client.py\nClaude API call"]
    G --> H["draft_text"]

    E -->|generation_mode: template| H2["deterministic text fill\n(no LLM — fixed statements,\nheader data)"]
    E -->|generation_mode: table| H3["structured table data\n(no LLM — rendered as-is)"]

    H --> I["review packet JSON\nstatus: pending"]
    H2 --> I
    H3 --> I

    I --> J{"Human review\nreview_cli.py"}
    J -->|approve / edit| K["status: approved"]
    J -->|flag| L["status: flagged"]

    K --> M["finalize_report.py\nassemble approved content only"]
    L -.shows as visible placeholder,\nnever silently dropped.-> M

    M --> N["generate_docx.js\ndocx-js renderer"]
    N --> O["report_output.docx"]

    D -.source-hashed for.-> P["version1/provenance.py\nwhich data/code/prompt/model\nproduced this run"]
    I -.numeric + language checks.-> Q["version1/evaluation.py\nautomated grounding check\n(pre-filter before human review)"]

    style G fill:#fde5d0,stroke:#c96a2e
    style H2 fill:#e0e8f5,stroke:#4a6ea8
    style H3 fill:#e0e8f5,stroke:#4a6ea8
    style D fill:#e0e8f5,stroke:#4a6ea8
    style J fill:#fff2b8,stroke:#c9a227
```

**Orange = the only LLM call in the system.** Everything else (blue) is
deterministic Python or a direct data-to-table render. One report of ~8
sections makes at most 5 LLM calls total — one per `generation_mode: llm`
section — never one call per number, never a call to "double check" a
prior call's output.

## Why this shape

- **`data_layer.py` is a hard gate, not a formality.** `validate()` runs
  before anything else and the pipeline refuses to proceed if required
  columns are missing. Everything else (missing ages, mismatched
  reaction/outcome list lengths) is surfaced as a note but non-blocking —
  a prototype shouldn't crash on messy real-world data, but it also
  shouldn't silently paper over it.

- **The analysis registry (`analysis.py`) doesn't know what report type is
  asking.** A function like `top_reactions` just takes the two normalized
  dataframes and returns a dict. This is what let a second report type
  (`config/report_types/psur_lite.yaml`) get added with zero new analysis
  code — see Version 1.

- **`evidence.py` is the context-minimization boundary.** A section's
  `requires` list in the YAML config is the *only* thing that determines
  what JSON that section's LLM call sees. The model never sees the raw
  dataframe, the full analysis registry, or any other section's evidence.

- **The review packet (JSON per section) is the single source of truth
  from generation through to the final document.** It carries the exact
  prompt sent, the draft text, the evidence it must trace to, and a
  status field. `finalize_report.py` reads *only* that status field — it
  has no other way to decide what's "final."

- **DOCX rendering is a pure function of `report_content_{run_id}.json`.**
  `generate_docx.js` never touches the dataframes, the analysis registry,
  or the LLM. If you wanted an HTML or PDF renderer instead, it would
  consume the exact same JSON.
