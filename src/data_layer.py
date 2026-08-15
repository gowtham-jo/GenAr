"""
data_layer.py — Load, validate, and normalize raw ICSR safety data.

This is pure deterministic code. No LLM involvement anywhere in this file.

Key design decisions (documented here because they're not obvious from the
raw data and materially affect every downstream count):

1. CASE-LEVEL DEDUP: `safetyreportid` is not unique — 41 report IDs appear
   2-3 times with different `safetyreportversion` values. Inspection shows
   these are case *amendments* (follow-up/updated reports for the same
   ICSR), not distinct reactions rows. We take the row with the MAX
   safetyreportversion per safetyreportid as the authoritative case record.
   This is a judgment call the starter guide leaves open ("some cases have
   >1 reaction row" undersold the actual mechanism) — flagged in the README.

2. REACTION-LEVEL EXPLOSION: `patient_reaction_reactionmeddrapt` and
   `patient_reaction_reactionoutcome` are comma-joined, positionally-aligned
   lists within a single cell (e.g. "Chest pain,Anxiety" /
   "ongoing,recovering"). We split both on comma and zip them to get one
   row per (case, reaction) for reaction-level analyses. If the two lists
   have mismatched lengths for a given row, we flag it in the validation
   report rather than silently dropping or misaligning data.

3. AGE BUCKETING: `patient_patientagegroup` is populated for only ~3% of
   rows. Age-group breakdowns are derived by bucketing the numeric
   `patient_patientonsetage` field ourselves (only where unit == 'year';
   non-year units and missing values are reported as a separate
   "age unknown/not applicable" bucket rather than silently excluded).
"""

from __future__ import annotations

import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from datetime import datetime


REQUIRED_COLUMNS = [
    "safetyreportid",
    "safetyreportversion",
    "receivedate",
    "serious",
    "seriousnessdeath",
    "seriousnesslifethreatening",
    "seriousnesshospitalization",
    "seriousnessdisabling",
    "seriousnesscongenitalanomali",
    "seriousnessother",
    "fulfillexpeditecriteria",
    "occurcountry",
    "patient_patientonsetage",
    "patient_patientonsetageunit",
    "patient_patientsex",
    "patient_reaction_reactionmeddrapt",
    "patient_reaction_reactionoutcome",
]

AGE_BUCKETS = [
    (0, 1, "Neonate/Infant (<1y)"),
    (1, 18, "Pediatric (1-17y)"),
    (18, 45, "Adult (18-44y)"),
    (45, 65, "Middle-aged (45-64y)"),
    (65, 85, "Elderly (65-84y)"),
    (85, 200, "Very Elderly (85y+)"),
]


@dataclass
class ValidationReport:
    """Deterministic, structured record of data-quality issues found on load.
    This becomes part of the evidence packet / audit trail, and is shown to
    the human reviewer — it is NOT sent to the LLM as free text."""

    n_raw_rows: int = 0
    n_unique_case_ids: int = 0
    n_versioned_cases: int = 0  # cases with >1 safetyreportversion row
    n_case_version_rows_dropped: int = 0
    missing_required_columns: list = field(default_factory=list)
    rows_missing_reaction_data: int = 0
    reaction_outcome_length_mismatches: int = 0
    rows_missing_age: int = 0
    rows_missing_sex: int = 0
    rows_missing_country: int = 0
    date_min: str = ""
    date_max: str = ""
    notes: list = field(default_factory=list)

    def to_dict(self):
        return self.__dict__

    def is_clean_enough(self) -> bool:
        """Gate used by the pipeline: refuses to proceed to analysis if
        required columns are missing outright. Everything else is a
        surfaced-but-non-blocking data quality note."""
        return len(self.missing_required_columns) == 0


def _parse_ymd(x) -> datetime | None:
    try:
        return datetime.strptime(str(int(x)), "%Y%m%d")
    except (ValueError, TypeError):
        return None


def load_raw(path: str) -> pd.DataFrame:
    if path.endswith(".xlsx") or path.endswith(".xls"):
        df = pd.read_excel(path)
    else:
        df = pd.read_csv(path)
    return df


def validate(df: pd.DataFrame) -> ValidationReport:
    vr = ValidationReport()
    vr.n_raw_rows = len(df)
    vr.missing_required_columns = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if vr.missing_required_columns:
        vr.notes.append(
            f"BLOCKING: required columns missing: {vr.missing_required_columns}"
        )
        return vr  # can't safely inspect further

    vr.n_unique_case_ids = df["safetyreportid"].nunique()
    version_counts = df.groupby("safetyreportid")["safetyreportversion"].nunique()
    vr.n_versioned_cases = int((version_counts > 1).sum())

    vr.rows_missing_reaction_data = int(
        df["patient_reaction_reactionmeddrapt"].isna().sum()
    )

    mismatches = 0
    for _, row in df.iterrows():
        rx = row.get("patient_reaction_reactionmeddrapt")
        out = row.get("patient_reaction_reactionoutcome")
        if pd.isna(rx) or pd.isna(out):
            continue
        if len(str(rx).split(",")) != len(str(out).split(",")):
            mismatches += 1
    vr.reaction_outcome_length_mismatches = mismatches

    vr.rows_missing_age = int(df["patient_patientonsetage"].isna().sum())
    vr.rows_missing_sex = int(df["patient_patientsex"].isna().sum())
    vr.rows_missing_country = int(df["occurcountry"].isna().sum())

    dates = df["receivedate"].apply(_parse_ymd).dropna()
    if len(dates):
        vr.date_min = dates.min().strftime("%Y-%m-%d")
        vr.date_max = dates.max().strftime("%Y-%m-%d")

    vr.notes.append(
        f"{vr.n_raw_rows} raw rows -> {vr.n_unique_case_ids} unique case IDs "
        f"({vr.n_versioned_cases} cases have multiple report versions; "
        f"latest version kept as authoritative per case)."
    )
    if vr.reaction_outcome_length_mismatches:
        vr.notes.append(
            f"{vr.reaction_outcome_length_mismatches} rows have mismatched "
            f"reaction/outcome list lengths — reaction-level rows for these "
            f"cases fall back to 'outcome unknown' rather than misaligning data."
        )
    return vr


def build_case_level(df: pd.DataFrame) -> pd.DataFrame:
    """One row per safetyreportid, keeping the latest safetyreportversion.
    This is the table used for all case-level counts (total cases, serious
    vs non-serious, demographics, dates)."""
    df = df.copy()
    df["_version_sort"] = pd.to_numeric(df["safetyreportversion"], errors="coerce").fillna(0)
    df = df.sort_values(["safetyreportid", "_version_sort"])
    cases = df.groupby("safetyreportid", as_index=False).tail(1).drop(columns=["_version_sort"])
    cases = cases.reset_index(drop=True)

    cases["receivedate_dt"] = cases["receivedate"].apply(_parse_ymd)

    def bucket_age(row):
        age = row.get("patient_patientonsetage")
        unit = str(row.get("patient_patientonsetageunit", "")).lower()
        if pd.isna(age) or unit != "year":
            return "Unknown/Not Applicable"
        age = float(age)
        for lo, hi, label in AGE_BUCKETS:
            if lo <= age < hi:
                return label
        return "Unknown/Not Applicable"

    cases["age_bucket"] = cases.apply(bucket_age, axis=1)

    cases["is_serious"] = cases["serious"].astype(str).str.lower().eq("serious")
    cases["is_alert"] = cases["fulfillexpeditecriteria"].astype(str).str.lower().eq("yes")

    for flag_col in [
        "seriousnessdeath",
        "seriousnesslifethreatening",
        "seriousnesshospitalization",
        "seriousnessdisabling",
        "seriousnesscongenitalanomali",
        "seriousnessother",
    ]:
        cases[flag_col + "_bool"] = cases[flag_col].astype(str).str.lower().eq("yes")

    cases["sex_norm"] = cases["patient_patientsex"].fillna("unknown").astype(str).str.lower()
    cases["country_norm"] = cases["occurcountry"].fillna("unknown").astype(str).str.lower()

    return cases


def build_reaction_level(cases: pd.DataFrame) -> pd.DataFrame:
    """Explodes the comma-joined reaction/outcome lists into one row per
    (case, reaction). Built FROM the already-deduped case-level table, so
    each case contributes reactions exactly once regardless of how many
    raw report-version rows it had."""
    records = []
    for _, row in cases.iterrows():
        rx_raw = row.get("patient_reaction_reactionmeddrapt")
        out_raw = row.get("patient_reaction_reactionoutcome")
        if pd.isna(rx_raw):
            continue
        reactions = [r.strip() for r in str(rx_raw).split(",")]
        outcomes = [o.strip() for o in str(out_raw).split(",")] if pd.notna(out_raw) else []
        if len(outcomes) != len(reactions):
            outcomes = ["unknown"] * len(reactions)
        for rx, out in zip(reactions, outcomes):
            records.append(
                {
                    "safetyreportid": row["safetyreportid"],
                    "reaction": rx,
                    "outcome": out,
                    "is_serious_case": row["is_serious"],
                    "age_bucket": row["age_bucket"],
                    "sex_norm": row["sex_norm"],
                    "country_norm": row["country_norm"],
                    "receivedate_dt": row["receivedate_dt"],
                }
            )
    return pd.DataFrame.from_records(records)


def load_and_normalize(path: str):
    """Single entry point used by the pipeline. Returns
    (cases_df, reactions_df, validation_report)."""
    raw = load_raw(path)
    vr = validate(raw)
    if not vr.is_clean_enough():
        return None, None, vr
    cases = build_case_level(raw)
    reactions = build_reaction_level(cases)
    return cases, reactions, vr
