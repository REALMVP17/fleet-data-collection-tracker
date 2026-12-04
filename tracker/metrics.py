"""Business rules.

Pure functions: pandas DataFrames in, DataFrames (or dicts) out. Nothing here
touches Streamlit or the database, so every rule can be unit tested quickly
and the thresholds live in one place (the ``Rules`` dataclass).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd


@dataclass(frozen=True)
class Rules:
    """Thresholds a supervisor would tune. Change them here, not in the UI code."""

    miss_threshold_pct: float = 90.0         # any metric below this % of target = missed
    max_shift_hours: float = 10.0            # paid hours in one shift before it is flagged
    break_required_after_hours: float = 6.0  # shifts longer than this need a break
    min_break_minutes: int = 30
    overtime_weekly_hours: float = 40.0
    drive_tolerance_hours: float = 0.25      # rounding allowance: drive hrs vs paid hrs
    audit_pass_score: int = 80
    at_risk_streak: int = 2                  # consecutive missed/unreported weeks


DEFAULT_RULES = Rules()

METRICS = {"hours": "Drive hours", "miles": "Miles", "scenarios": "Scenarios"}

STATUS_MET = "Met"
STATUS_MISSED = "Missed"
STATUS_NOT_REPORTED = "Not reported"

ISSUE_MISSING_PUNCH = "Missing clock-out"
ISSUE_LONG_SHIFT = "Long shift"
ISSUE_SHORT_BREAK = "Short or missed break"
ISSUE_DRIVE_GT_PAID = "Drive hrs exceed paid hrs"


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _missing(value) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value)


def week_start_of(day: str | date) -> str:
    """Monday of the week containing ``day`` (ISO string in, ISO string out)."""
    d = date.fromisoformat(day) if isinstance(day, str) else day
    return (d - timedelta(days=d.weekday())).isoformat()


def pct_of_target(actual, target) -> float:
    """Actual as a % of target. NaN when there is nothing to compare."""
    if _missing(actual) or _missing(target) or target <= 0:
        return math.nan
    return round(actual / target * 100, 1)


# --------------------------------------------------------------------------- #
# Weekly targets vs. results
# --------------------------------------------------------------------------- #
def add_attainment(perf: pd.DataFrame, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    """Add % of target per metric, an overall %, a status and which metrics were missed."""
    df = perf.copy()
    for key in METRICS:
        df[f"{key}_pct"] = [
            pct_of_target(a, t) for a, t in zip(df[f"actual_{key}"], df[f"target_{key}"])
        ]
    pct_cols = [f"{k}_pct" for k in METRICS]
    df["overall_pct"] = df[pct_cols].astype(float).mean(axis=1, skipna=True).round(1)

    statuses, missed_lists = [], []
    for _, row in df.iterrows():
        if _missing(row["actual_hours"]):
            statuses.append(STATUS_NOT_REPORTED)
            missed_lists.append("")
            continue
        missed = [
            label for key, label in METRICS.items()
            if not _missing(row[f"{key}_pct"]) and row[f"{key}_pct"] < rules.miss_threshold_pct
        ]
        statuses.append(STATUS_MISSED if missed else STATUS_MET)
        missed_lists.append(", ".join(missed))
    df["status"] = statuses
    df["missed_metrics"] = missed_lists
    return df


def consecutive_miss_streaks(perf_with_status: pd.DataFrame, as_of_week: str) -> pd.DataFrame:
    """For each operator, how many weeks in a row (ending at ``as_of_week``)
    they missed or did not report their targets."""
    cols = ["operator_id", "full_name", "streak"]
    df = perf_with_status[perf_with_status["week_start"] <= as_of_week]
    if df.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for (op_id, name), group in df.sort_values("week_start").groupby(["operator_id", "full_name"]):
        streak = 0
        for status in reversed(group["status"].tolist()):
            if status in (STATUS_MISSED, STATUS_NOT_REPORTED):
                streak += 1
            else:
                break
        rows.append((op_id, name, streak))
    return pd.DataFrame(rows, columns=cols)


# --------------------------------------------------------------------------- #
# Timecards
# --------------------------------------------------------------------------- #
def _minutes(hhmm: str) -> int:
    """'HH:MM' -> minutes after midnight. Raises ValueError on bad input."""
    hours, minutes = (int(part) for part in str(hhmm).strip().split(":"))
    if not (0 <= hours < 24 and 0 <= minutes < 60):
        raise ValueError(f"Not a valid 24h time: {hhmm!r}")
    return hours * 60 + minutes


def shift_hours(clock_in, clock_out, break_minutes) -> tuple[float, float]:
    """Return (span_hours, paid_hours). Handles overnight shifts (22:00 -> 06:30).

    Returns (nan, nan) when the clock-out punch is missing.
    """
    if _missing(clock_in) or _missing(clock_out) or not str(clock_out).strip():
        return math.nan, math.nan
    start, end = _minutes(clock_in), _minutes(clock_out)
    if end <= start:          # clocked out after midnight
        end += 24 * 60
    span = (end - start) / 60
    brk = 0 if _missing(break_minutes) else break_minutes
    paid = max(span - brk / 60, 0.0)
    return round(span, 2), round(paid, 2)


def flag_timecards(timecards: pd.DataFrame, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    """Add span/paid hours and a list of issues to each timecard row."""
    df = timecards.copy()
    spans, paids, issues = [], [], []
    for row in df.itertuples(index=False):
        span, paid = shift_hours(row.clock_in, row.clock_out, row.break_minutes)
        found = []
        if math.isnan(span):
            found.append(ISSUE_MISSING_PUNCH)
        else:
            if paid > rules.max_shift_hours:
                found.append(ISSUE_LONG_SHIFT)
            if span > rules.break_required_after_hours and row.break_minutes < rules.min_break_minutes:
                found.append(ISSUE_SHORT_BREAK)
            if row.drive_hours_logged > paid + rules.drive_tolerance_hours:
                found.append(ISSUE_DRIVE_GT_PAID)
        spans.append(span)
        paids.append(paid)
        issues.append(found)
    df["span_hours"] = spans
    df["paid_hours"] = paids
    df["issues"] = [", ".join(f) for f in issues]
    df["issue_count"] = [len(f) for f in issues]
    df["week_start"] = [week_start_of(d) for d in df["work_date"]]
    return df


def weekly_hours(flagged: pd.DataFrame, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    """Paid hours per operator per week, with an overtime flag."""
    cols = ["operator_id", "full_name", "week_start", "days_worked", "paid_hours",
            "issue_count", "overtime"]
    if flagged.empty:
        return pd.DataFrame(columns=cols)
    out = (
        flagged.groupby(["operator_id", "full_name", "week_start"], as_index=False)
        .agg(days_worked=("work_date", "count"),
             paid_hours=("paid_hours", "sum"),
             issue_count=("issue_count", "sum"))
    )
    out["paid_hours"] = out["paid_hours"].round(2)
    out["overtime"] = out["paid_hours"] > rules.overtime_weekly_hours
    return out[cols]


# --------------------------------------------------------------------------- #
# Audits and coaching
# --------------------------------------------------------------------------- #
def add_audit_result(audits: pd.DataFrame, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    df = audits.copy()
    df["passed"] = df["score"] >= rules.audit_pass_score
    return df


def overdue_followups(coaching: pd.DataFrame, as_of: date) -> pd.DataFrame:
    """Open coaching notes whose follow-up date has passed."""
    if coaching.empty:
        return coaching
    open_notes = coaching[(coaching["status"] == "Open") & coaching["follow_up_date"].notna()]
    return open_notes[open_notes["follow_up_date"] < as_of.isoformat()]


# --------------------------------------------------------------------------- #
# Dashboard roll-ups
# --------------------------------------------------------------------------- #
def team_hours_attainment(week_perf: pd.DataFrame) -> float:
    """Team drive hours as % of team target. Unreported operators count as 0 hours."""
    if week_perf.empty:
        return math.nan
    target = week_perf["target_hours"].sum()
    actual = week_perf["actual_hours"].fillna(0).sum()
    return pct_of_target(actual, target)


def team_kpis(week_perf, prev_week_perf, flagged_tc, audits, coaching, as_of: date,
              rules: Rules = DEFAULT_RULES) -> dict:
    audits = add_audit_result(audits, rules) if not audits.empty else audits
    return {
        "team_attainment": team_hours_attainment(week_perf),
        "prev_team_attainment": team_hours_attainment(prev_week_perf),
        "operators_total": int(week_perf["operator_id"].nunique()) if not week_perf.empty else 0,
        "operators_flagged": int((week_perf["status"] != STATUS_MET).sum()) if not week_perf.empty else 0,
        "timecard_issues": int(flagged_tc["issue_count"].sum()) if not flagged_tc.empty else 0,
        "audits_count": len(audits),
        "avg_audit_score": float(audits["score"].mean()) if not audits.empty else math.nan,
        "audit_pass_rate": float(audits["passed"].mean() * 100) if not audits.empty else math.nan,
        "open_coaching": int((coaching["status"] == "Open").sum()) if not coaching.empty else 0,
        "overdue_coaching": len(overdue_followups(coaching, as_of)),
    }


def build_attention_list(week_perf, streaks, hours, flagged_tc, audits, coaching,
                         as_of: date, rules: Rules = DEFAULT_RULES) -> pd.DataFrame:
    """Turn every flag into one plain-English row: who, why, and what to do next."""
    rows: list[tuple[str, str, str, str]] = []
    streak_by_op = dict(zip(streaks["operator_id"], streaks["streak"])) if not streaks.empty else {}

    for r in week_perf.itertuples(index=False):
        streak = streak_by_op.get(r.operator_id, 0)
        if streak >= rules.at_risk_streak:
            rows.append((r.full_name, "High",
                         f"Missed or unreported targets {streak} weeks in a row",
                         "Schedule a 1:1 coaching session and remove blockers (vehicle, route, schedule)"))
        elif r.status == STATUS_NOT_REPORTED:
            rows.append((r.full_name, "High", "No weekly results reported",
                         "Confirm data upload/sync and get results logged"))
        elif r.status == STATUS_MISSED:
            rows.append((r.full_name, "Medium", f"Missed target: {r.missed_metrics}",
                         "Quick check-in on what got in the way"))

    if not flagged_tc.empty:
        problem = flagged_tc[flagged_tc["issue_count"] > 0]
        for name, group in problem.groupby("full_name"):
            kinds = sorted({i for s in group["issues"] for i in s.split(", ") if i})
            rows.append((name, "Medium", f"{len(group)} timecard(s) flagged: {', '.join(kinds)}",
                         "Correct punches with the operator before payroll cutoff"))

    if not hours.empty:
        for r in hours[hours["overtime"]].itertuples(index=False):
            rows.append((r.full_name, "Medium", f"{r.paid_hours:.1f} paid hours this week (overtime)",
                         "Confirm overtime was approved and rebalance next week's schedule"))

    if not audits.empty:
        failed = audits[audits["score"] < rules.audit_pass_score]
        for r in failed.itertuples(index=False):
            rows.append((r.full_name, "High", f"{r.audit_type} audit scored {r.score}",
                         "Retrain on the finding and schedule a follow-up audit"))

    for r in overdue_followups(coaching, as_of).itertuples(index=False):
        rows.append((r.full_name, "Medium", f"Coaching follow-up overdue (due {r.follow_up_date})",
                     "Hold the follow-up, then close or extend the note"))

    out = pd.DataFrame(rows, columns=["Operator", "Priority", "Reason", "Suggested action"])
    out["_order"] = out["Priority"].map({"High": 0, "Medium": 1})
    return out.sort_values(["_order", "Operator"]).drop(columns="_order").reset_index(drop=True)
