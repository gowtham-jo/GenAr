"""
analysis.py — Deterministic analysis registry.

Every function here computes an exact number or aggregate from the
normalized case/reaction tables using plain pandas. NONE of these call an
LLM. This is deliberate: per the challenge brief, counting/aggregating is
something Python already does exactly — the model's job is choosing which
of these results matter and writing prose around them, not doing the math.

Design for reuse (this is what lets Version 1 add PSUR/PBRER/etc. as
config, not new code): analyses are registered under a short name via the
@analysis decorator. A report-type config (see config/report_types/*.yaml)
declares, per section, which analysis names it needs. The evidence
assembler (evidence.py) looks names up in this registry — it never knows
or cares which report type is asking. Adding a new report type that reuses
"case_volume" or "top_reactions" costs zero new analysis code.

Each function takes (cases_df, reactions_df) and returns a JSON-serializable
dict. That return shape is exactly what gets serialized into the LLM's
evidence packet, and exactly what a reviewer can independently re-derive
and check against.
"""

from __future__ import annotations

import pandas as pd

_REGISTRY = {}


def analysis(name: str):
    def wrap(fn):
        _REGISTRY[name] = fn
        return fn
    return wrap


def get_registry():
    return dict(_REGISTRY)


def run_analysis(name: str, cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    if name not in _REGISTRY:
        raise KeyError(
            f"Unknown analysis '{name}'. Available: {sorted(_REGISTRY.keys())}"
        )
    return _REGISTRY[name](cases, reactions)


# ---------------------------------------------------------------------------
# Case volume / seriousness
# ---------------------------------------------------------------------------

@analysis("case_volume")
def case_volume(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    total = len(cases)
    serious = int(cases["is_serious"].sum())
    non_serious = total - serious
    return {
        "total_cases": total,
        "serious_cases": serious,
        "serious_cases_pct": round(100 * serious / total, 1) if total else 0.0,
        "non_serious_cases": non_serious,
        "non_serious_cases_pct": round(100 * non_serious / total, 1) if total else 0.0,
    }


@analysis("seriousness_criteria_breakdown")
def seriousness_criteria_breakdown(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    """Seriousness sub-criteria are independent yes/no flags (not mutually
    exclusive) per the starter guide — reported as separate counts, not
    summed to total serious cases."""
    criteria = {
        "death": "seriousnessdeath_bool",
        "life_threatening": "seriousnesslifethreatening_bool",
        "hospitalization": "seriousnesshospitalization_bool",
        "disabling": "seriousnessdisabling_bool",
        "congenital_anomaly": "seriousnesscongenitalanomali_bool",
        "other_medically_important": "seriousnessother_bool",
    }
    return {k: int(cases[col].sum()) for k, col in criteria.items()}


@analysis("alert_summary")
def alert_summary(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    """15-day Alert cases: fulfillexpeditecriteria == yes, per starter guide §5."""
    alerts = cases[cases["is_alert"]]
    fatal = int(alerts["seriousnessdeath_bool"].sum())
    non_fatal = len(alerts) - fatal
    return {
        "total_alert_cases": len(alerts),
        "alert_fatal": fatal,
        "alert_non_fatal": non_fatal,
        "alert_pct_of_all_cases": round(100 * len(alerts) / len(cases), 1) if len(cases) else 0.0,
    }


# ---------------------------------------------------------------------------
# Demographics
# ---------------------------------------------------------------------------

@analysis("demographics_age")
def demographics_age(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    counts = cases["age_bucket"].value_counts().to_dict()
    return {"age_group_counts": {k: int(v) for k, v in counts.items()}}


@analysis("demographics_sex")
def demographics_sex(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    counts = cases["sex_norm"].value_counts().to_dict()
    return {"sex_counts": {k: int(v) for k, v in counts.items()}}


@analysis("demographics_country")
def demographics_country(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    counts = cases["country_norm"].value_counts().to_dict()
    top = dict(sorted(counts.items(), key=lambda kv: -kv[1])[:15])
    return {"country_counts_top15": {k: int(v) for k, v in top.items()}, "n_countries": len(counts)}


# ---------------------------------------------------------------------------
# Reactions
# ---------------------------------------------------------------------------

@analysis("top_reactions")
def top_reactions(cases: pd.DataFrame, reactions: pd.DataFrame, n: int = 15) -> dict:
    counts = reactions["reaction"].value_counts().head(n)
    return {"top_reactions": [{"reaction": k, "count": int(v)} for k, v in counts.items()]}


@analysis("top_serious_reactions")
def top_serious_reactions(cases: pd.DataFrame, reactions: pd.DataFrame, n: int = 15) -> dict:
    serious_rx = reactions[reactions["is_serious_case"]]
    counts = serious_rx["reaction"].value_counts().head(n)
    return {"top_serious_reactions": [{"reaction": k, "count": int(v)} for k, v in counts.items()]}


@analysis("reactions_by_age")
def reactions_by_age(cases: pd.DataFrame, reactions: pd.DataFrame, top_n_reactions: int = 5) -> dict:
    top = reactions["reaction"].value_counts().head(top_n_reactions).index.tolist()
    sub = reactions[reactions["reaction"].isin(top)]
    table = (
        sub.groupby(["reaction", "age_bucket"]).size().unstack(fill_value=0).to_dict(orient="index")
    )
    return {"reactions_by_age_group": {k: {kk: int(vv) for kk, vv in v.items()} for k, v in table.items()}}


@analysis("reactions_by_sex")
def reactions_by_sex(cases: pd.DataFrame, reactions: pd.DataFrame, top_n_reactions: int = 5) -> dict:
    top = reactions["reaction"].value_counts().head(top_n_reactions).index.tolist()
    sub = reactions[reactions["reaction"].isin(top)]
    table = sub.groupby(["reaction", "sex_norm"]).size().unstack(fill_value=0).to_dict(orient="index")
    return {"reactions_by_sex": {k: {kk: int(vv) for kk, vv in v.items()} for k, v in table.items()}}


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------

@analysis("outcomes")
def outcomes(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    counts = reactions["outcome"].value_counts().to_dict()
    return {"outcome_counts_reaction_level": {k: int(v) for k, v in counts.items()}}


# ---------------------------------------------------------------------------
# Trends over time
# ---------------------------------------------------------------------------

@analysis("monthly_case_trend")
def monthly_case_trend(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    df = cases.dropna(subset=["receivedate_dt"]).copy()
    df["month"] = df["receivedate_dt"].dt.strftime("%Y-%m")
    counts = df.groupby("month").size().sort_index().to_dict()
    return {"monthly_case_counts": {k: int(v) for k, v in counts.items()}}


@analysis("monthly_reaction_trend")
def monthly_reaction_trend(cases: pd.DataFrame, reactions: pd.DataFrame, top_n_reactions: int = 5) -> dict:
    top = reactions["reaction"].value_counts().head(top_n_reactions).index.tolist()
    df = reactions[reactions["reaction"].isin(top)].dropna(subset=["receivedate_dt"]).copy()
    df["month"] = df["receivedate_dt"].dt.strftime("%Y-%m")
    table = df.groupby(["reaction", "month"]).size().unstack(fill_value=0)
    table = table.reindex(sorted(table.columns), axis=1)
    return {
        "monthly_reaction_counts": {
            k: {kk: int(vv) for kk, vv in v.items()} for k, v in table.to_dict(orient="index").items()
        }
    }


# ---------------------------------------------------------------------------
# Reporting period (header info — near-trivial, but still Python not LLM)
# ---------------------------------------------------------------------------

@analysis("reporting_period")
def reporting_period(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    dates = cases["receivedate_dt"].dropna()
    return {
        "period_start": dates.min().strftime("%Y-%m-%d") if len(dates) else None,
        "period_end": dates.max().strftime("%Y-%m-%d") if len(dates) else None,
    }


# ---------------------------------------------------------------------------
# Case listing (for the index/listing section — rendered as a table, not
# summarized by the LLM at all)
# ---------------------------------------------------------------------------

@analysis("case_listing")
def case_listing(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    cols = ["safetyreportid", "is_serious", "age_bucket", "sex_norm", "country_norm"]
    listing = cases[cols].copy()
    listing["receivedate"] = cases["receivedate_dt"].dt.strftime("%Y-%m-%d")
    # attach a semicolon-joined reaction summary per case for the listing table
    rx_by_case = reactions.groupby("safetyreportid")["reaction"].apply(lambda s: "; ".join(s)).to_dict()
    listing["reactions"] = listing["safetyreportid"].map(rx_by_case).fillna("")
    return {"case_listing": listing.to_dict(orient="records")}


# ---------------------------------------------------------------------------
# History of actions — no data supplied for this exercise (per starter
# guide §7). Deterministically returns the documented empty state; the
# system must NOT invent actions.
# ---------------------------------------------------------------------------

@analysis("history_of_actions")
def history_of_actions(cases: pd.DataFrame, reactions: pd.DataFrame) -> dict:
    return {"actions": [], "actions_data_supplied": False}
