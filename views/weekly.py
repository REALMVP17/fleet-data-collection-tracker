"""Weekly targets and results: set targets before the week, log results after it."""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from tracker import db, metrics
from views.common import (flash, monday_of, operator_picker, pct_column, show_flash,
                          sim_banner, week_label, week_picker)


def render(conn) -> None:
    st.title("Targets & results")
    sim_banner()
    show_flash()

    ops = db.list_operators(conn)
    if db.list_operators(conn).empty:
        st.info("No operators yet. Use About & data → Reset to load simulated data.")
        return
    weeks = db.list_weeks(conn)
    review, targets, results = st.tabs(["Review a week", "Set targets", "Log results"])

    # ---- Review ------------------------------------------------------------
    with review:
        if not weeks:
            st.info("No targets yet. Use the Set targets tab.")
        else:
            week = week_picker(weeks, key="wk_review")
            perf = metrics.add_attainment(db.weekly_performance(conn, week_start=week))
            only_flagged = st.toggle("Show only missed / not reported", key="wk_only")
            if only_flagged:
                perf = perf[perf["status"] != metrics.STATUS_MET]
            st.dataframe(
                perf[["full_name", "status", "missed_metrics",
                      "target_hours", "actual_hours", "hours_pct",
                      "target_miles", "actual_miles", "miles_pct",
                      "target_scenarios", "actual_scenarios", "scenarios_pct",
                      "upload_success_pct"]],
                hide_index=True, width="stretch",
                column_config={
                    "full_name": "Operator", "status": "Status", "missed_metrics": "Missed on",
                    "target_hours": "Target hrs", "actual_hours": "Actual hrs",
                    "hours_pct": pct_column("Hrs %"),
                    "target_miles": "Target mi", "actual_miles": "Actual mi",
                    "miles_pct": pct_column("Miles %"),
                    "target_scenarios": "Target scen.", "actual_scenarios": "Actual scen.",
                    "scenarios_pct": pct_column("Scen. %"),
                    "upload_success_pct": "Upload %",
                },
            )
            st.caption(f"A metric counts as missed below {metrics.DEFAULT_RULES.miss_threshold_pct:.0f}% of target.")

    # ---- Set targets -------------------------------------------------------
    with targets:
        st.markdown("**Copy a full week of targets forward** (existing targets are not overwritten).")
        if weeks:
            next_monday = (date.fromisoformat(weeks[0]) + timedelta(days=7)).isoformat()
            col_a, col_b = st.columns(2)
            src = col_a.selectbox("Copy from", weeks, format_func=week_label, key="copy_src")
            dst = col_b.date_input("To week starting", date.fromisoformat(next_monday), key="copy_dst")
            if st.button("Copy targets", key="copy_btn"):
                dst_iso = monday_of(dst).isoformat()
                created = db.copy_targets(conn, src, dst_iso)
                flash(f"Created {created} targets for {week_label(dst_iso)}.")

        st.divider()
        st.markdown("**Set or update one operator's target**")
        with st.form("target_form", clear_on_submit=False):
            op_id = operator_picker(ops, key="tgt_op")
            wk = st.date_input("Week (any day; saved as that week's Monday)", date.today(), key="tgt_week")
            c1, c2, c3 = st.columns(3)
            hrs = c1.number_input("Drive hours", 0.0, 80.0, 30.0, 0.5)
            mi = c2.number_input("Miles", 0.0, 3000.0, 600.0, 10.0)
            sc = c3.number_input("Scenarios", 0, 1000, 120, 5)
            if st.form_submit_button("Save target", type="primary"):
                wk_iso = monday_of(wk).isoformat()
                db.upsert_weekly_target(conn, op_id, wk_iso, hrs, mi, sc)
                flash(f"Target saved for {week_label(wk_iso)}.")

    # ---- Log results -------------------------------------------------------
    with results:
        if not weeks:
            st.info("Set a target first; results are logged against a target week.")
        else:
            with st.form("result_form"):
                op_id = operator_picker(ops, key="res_op")
                wk = st.selectbox("Week", weeks, format_func=week_label, key="res_week")
                c1, c2, c3, c4 = st.columns(4)
                hrs = c1.number_input("Actual drive hours", 0.0, 80.0, 0.0, 0.5)
                mi = c2.number_input("Actual miles", 0.0, 3000.0, 0.0, 10.0)
                sc = c3.number_input("Scenarios captured", 0, 1000, 0, 1)
                up = c4.number_input("Upload success %", 0.0, 100.0, 100.0, 0.5)
                if st.form_submit_button("Save results", type="primary"):
                    db.upsert_weekly_result(conn, op_id, wk, hrs, mi, sc, up)
                    flash("Results saved. Re-saving the same operator and week updates the entry.")
