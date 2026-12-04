"""Manager dashboard: the one screen a supervisor opens first each week."""

from __future__ import annotations

import math
from datetime import date

import pandas as pd
import streamlit as st

from tracker import db, metrics
from views.common import fmt_pct, pct_column, show_flash, sim_banner, week_picker


def render(conn) -> None:
    st.title("Manager dashboard")
    sim_banner()
    show_flash()

    weeks = db.list_weeks(conn)
    if not weeks:
        st.warning("No weekly targets yet. Add some on the Targets & results page.")
        return
    week = week_picker(weeks, key="dash_week")
    week_end = db.week_end(week)
    today = date.today()

    # ---- Load and calculate ------------------------------------------------
    perf_all = metrics.add_attainment(db.weekly_performance(conn))
    week_perf = perf_all[perf_all["week_start"] == week]
    idx = weeks.index(week)
    prev_week = weeks[idx + 1] if idx + 1 < len(weeks) else None
    prev_perf = perf_all[perf_all["week_start"] == prev_week] if prev_week else perf_all.iloc[0:0]

    timecards = metrics.flag_timecards(db.list_timecards(conn, start=week, end=week_end))
    hours = metrics.weekly_hours(timecards)
    audits = metrics.add_audit_result(db.list_audits(conn, start=week, end=week_end))
    coaching = db.list_coaching_notes(conn)
    streaks = metrics.consecutive_miss_streaks(perf_all, week)
    kpi = metrics.team_kpis(week_perf, prev_perf, timecards, audits, coaching, today)

    # ---- KPI tiles ---------------------------------------------------------
    delta = None
    if not math.isnan(kpi["team_attainment"]) and not math.isnan(kpi["prev_team_attainment"]):
        delta = f"{kpi['team_attainment'] - kpi['prev_team_attainment']:+.1f} pts vs prior week"

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Team drive-hour attainment", fmt_pct(kpi["team_attainment"]), delta, border=True,
              help="Team actual drive hours ÷ team target hours. Unreported weeks count as 0.")
    c2.metric("Operators off target", f"{kpi['operators_flagged']} of {kpi['operators_total']}",
              border=True, help="Missed at least one metric by more than 10%, or did not report.")
    c3.metric("Timecard issues", kpi["timecard_issues"], border=True,
              help="Missing punches, long shifts, short breaks, drive hours above paid hours.")
    avg = "n/a" if math.isnan(kpi["avg_audit_score"]) else f"{kpi['avg_audit_score']:.0f}"
    c4.metric("Avg audit score", avg, border=True,
              help=f"{kpi['audits_count']} audits this week; pass rate {fmt_pct(kpi['audit_pass_rate'])}.")
    c5.metric("Open coaching items", kpi["open_coaching"], f"{kpi['overdue_coaching']} overdue",
              delta_color="off", border=True, help="As of today, across all weeks.")

    # ---- Needs attention ---------------------------------------------------
    st.subheader("Needs attention")
    attention = metrics.build_attention_list(week_perf, streaks, hours, timecards, audits, coaching, today)
    if attention.empty:
        st.success("Nothing flagged for this week.")
    else:
        st.dataframe(attention, hide_index=True, width="stretch")

    # ---- Team table --------------------------------------------------------
    st.subheader("Operator scorecard")
    tc_issues = (timecards.groupby("operator_id")["issue_count"].sum()
                 if not timecards.empty else pd.Series(dtype=int))
    audit_scores = (audits.groupby("operator_id")["score"].min()
                    if not audits.empty else pd.Series(dtype=float))
    table = week_perf.assign(
        timecard_issues=week_perf["operator_id"].map(tc_issues).fillna(0).astype(int),
        lowest_audit=week_perf["operator_id"].map(audit_scores),
    )[["full_name", "shift", "status", "hours_pct", "miles_pct", "scenarios_pct",
       "upload_success_pct", "timecard_issues", "lowest_audit"]]
    st.dataframe(
        table.sort_values(["status", "hours_pct"], ascending=[False, True]),
        hide_index=True, width="stretch",
        column_config={
            "full_name": "Operator", "shift": "Shift", "status": "Status",
            "hours_pct": pct_column("Drive hrs"), "miles_pct": pct_column("Miles"),
            "scenarios_pct": pct_column("Scenarios"),
            "upload_success_pct": st.column_config.NumberColumn("Upload %", format="%.1f"),
            "timecard_issues": "Timecard issues",
            "lowest_audit": st.column_config.NumberColumn("Lowest audit", format="%d"),
        },
    )

    # ---- Trends ------------------------------------------------------------
    left, right = st.columns(2)
    with left:
        st.subheader("Team drive hours by week")
        trend = (perf_all.groupby("week_start")
                 .agg(Target=("target_hours", "sum"), Actual=("actual_hours", "sum")))
        trend.index = pd.to_datetime(trend.index)
        st.line_chart(trend, y_label="Hours")
    with right:
        st.subheader("Overall attainment this week")
        bars = week_perf.set_index("full_name")["overall_pct"].fillna(0).sort_values()
        st.bar_chart(bars, horizontal=True)
