"""Operator profile: everything about one person on one page (prep for a 1:1)."""

from __future__ import annotations

import streamlit as st

from tracker import db, metrics
from views.common import operator_picker, pct_column, sim_banner


def render(conn) -> None:
    st.title("Operator profile")
    sim_banner()

    ops = db.list_operators(conn)
    if ops.empty:
        st.info("No operators yet.")
        return
    op_id = operator_picker(ops, key="prof_op")
    op = ops[ops["operator_id"] == op_id].iloc[0]

    perf = metrics.add_attainment(db.weekly_performance(conn, operator_id=op_id))
    tc = metrics.flag_timecards(db.list_timecards(conn, operator_id=op_id))
    audits = metrics.add_audit_result(db.list_audits(conn, operator_id=op_id))
    notes = db.list_coaching_notes(conn, operator_id=op_id)

    st.caption(f"{op.employee_code} · {op.shift} shift · Home vehicle {op.vehicle_code} "
               f"({op.platform}) · Hired {op.hire_date}")

    reported = perf[perf["status"] != metrics.STATUS_NOT_REPORTED]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Weeks on target", f"{int((perf['status'] == metrics.STATUS_MET).sum())} of {len(perf)}", border=True)
    c2.metric("Avg attainment", f"{reported['overall_pct'].mean():.0f}%" if not reported.empty else "n/a", border=True)
    c3.metric("Timecard issues", int(tc["issue_count"].sum()) if not tc.empty else 0, border=True)
    c4.metric("Avg audit score", f"{audits['score'].mean():.0f}" if not audits.empty else "n/a", border=True)

    st.subheader("Weekly attainment trend")
    if not perf.empty:
        chart = perf.set_index("week_start")[["overall_pct"]].rename(columns={"overall_pct": "Attainment %"})
        chart["Miss line"] = metrics.DEFAULT_RULES.miss_threshold_pct
        st.line_chart(chart, y_label="% of target")
        st.dataframe(
            perf[["week_start", "status", "missed_metrics", "hours_pct", "miles_pct",
                  "scenarios_pct", "upload_success_pct"]].sort_values("week_start", ascending=False),
            hide_index=True, width="stretch",
            column_config={"week_start": "Week", "status": "Status", "missed_metrics": "Missed on",
                           "hours_pct": pct_column("Hrs %"), "miles_pct": pct_column("Miles %"),
                           "scenarios_pct": pct_column("Scen. %"), "upload_success_pct": "Upload %"},
        )

    left, right = st.columns(2)
    with left:
        st.subheader("Timecard issues")
        issues = tc[tc["issue_count"] > 0] if not tc.empty else tc
        if issues.empty:
            st.success("No timecard issues on record.")
        else:
            st.dataframe(issues[["work_date", "clock_in", "clock_out", "paid_hours", "issues"]],
                         hide_index=True, width="stretch")
    with right:
        st.subheader("Audits")
        if audits.empty:
            st.info("No audits on record.")
        else:
            st.dataframe(audits[["audit_date", "audit_type", "score", "passed", "findings"]],
                         hide_index=True, width="stretch")

    st.subheader("Coaching history")
    if notes.empty:
        st.info("No coaching notes on record.")
    else:
        st.dataframe(notes[["note_date", "category", "note", "action_plan", "follow_up_date", "status"]],
                     hide_index=True, width="stretch")
