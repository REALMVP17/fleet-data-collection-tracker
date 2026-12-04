"""Timecards: catch punch problems before payroll, approve clean ones in bulk."""

from __future__ import annotations

from datetime import date

import streamlit as st

from tracker import db, metrics
from views.common import flash, operator_picker, show_flash, sim_banner, week_picker


def render(conn) -> None:
    st.title("Timecards")
    sim_banner()
    show_flash()

    weeks = db.list_weeks(conn)
    if not weeks:
        st.info("No data yet.")
        return
    week = week_picker(weeks, key="tc_week")
    tc = metrics.flag_timecards(db.list_timecards(conn, start=week, end=db.week_end(week)))
    hours = metrics.weekly_hours(tc)
    rules = metrics.DEFAULT_RULES

    c1, c2, c3 = st.columns(3)
    c1.metric("Timecards", len(tc), border=True)
    c2.metric("With issues", int((tc["issue_count"] > 0).sum()) if not tc.empty else 0, border=True)
    c3.metric(f"Operators over {rules.overtime_weekly_hours:.0f} hrs",
              int(hours["overtime"].sum()) if not hours.empty else 0, border=True)

    # ---- Review and approve ------------------------------------------------
    st.subheader("Review and approve")
    only_issues = st.toggle("Show only timecards with issues", value=True, key="tc_only")
    view = tc[tc["issue_count"] > 0] if only_issues else tc
    view = view.assign(approve=False, supervisor_approved=view["supervisor_approved"].astype(bool))[
        ["approve", "timecard_id", "full_name", "work_date", "clock_in", "clock_out",
         "break_minutes", "paid_hours", "drive_hours_logged", "issues", "supervisor_approved"]
    ]
    edited = st.data_editor(
        view, hide_index=True, width="stretch", key="tc_editor",
        disabled=[c for c in view.columns if c != "approve"],
        column_config={
            "approve": st.column_config.CheckboxColumn("Approve?"),
            "timecard_id": None,  # hidden, but kept so we know which rows were ticked
            "full_name": "Operator", "work_date": "Date", "clock_in": "In", "clock_out": "Out",
            "break_minutes": "Break (min)", "paid_hours": "Paid hrs",
            "drive_hours_logged": "Drive hrs", "issues": "Issues",
            "supervisor_approved": st.column_config.CheckboxColumn("Approved"),
        },
    )
    ticked = edited.loc[edited["approve"], "timecard_id"].tolist()
    if st.button(f"Approve {len(ticked)} selected", disabled=not ticked, type="primary"):
        db.approve_timecards(conn, ticked)
        flash(f"Approved {len(ticked)} timecard(s).")
    st.caption("Fix a timecard's punches first (below), then approve it.")

    # ---- Weekly hours ------------------------------------------------------
    st.subheader("Paid hours this week")
    st.dataframe(
        hours.sort_values("paid_hours", ascending=False), hide_index=True, width="stretch",
        column_config={"operator_id": None, "week_start": None, "full_name": "Operator",
                       "days_worked": "Days", "paid_hours": st.column_config.NumberColumn("Paid hrs", format="%.2f"),
                       "issue_count": "Issues", "overtime": st.column_config.CheckboxColumn("Overtime")},
    )

    # ---- Add or correct ----------------------------------------------------
    st.subheader("Add or correct a timecard")
    with st.form("tc_form"):
        op_id = operator_picker(db.list_operators(conn), key="tc_op")
        c1, c2, c3 = st.columns(3)
        work_date = c1.date_input("Work date", date.today())
        clock_in = c2.text_input("Clock in (HH:MM, 24h)", "06:00")
        clock_out = c3.text_input("Clock out (HH:MM, blank if missing)", "14:30")
        c4, c5 = st.columns(2)
        brk = c4.number_input("Break minutes", 0, 120, 30, 5)
        drive = c5.number_input("Drive hours logged", 0.0, 16.0, 7.0, 0.25)
        if st.form_submit_button("Save timecard", type="primary"):
            try:
                metrics.shift_hours(clock_in, clock_out or None, brk)  # validates the HH:MM format
            except ValueError:
                st.error("Times must look like 06:00 or 22:30.")
            else:
                db.upsert_timecard(conn, op_id, work_date.isoformat(), clock_in.strip(),
                                   clock_out.strip() or None, brk, drive)
                flash("Timecard saved. It needs approval again after a correction.")
