"""Audits: log ride-alongs and quality checks, see pass rates by type."""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from tracker import db, metrics
from views.common import flash, fmt_pct, operator_picker, show_flash, sim_banner


def render(conn) -> None:
    st.title("Audits")
    sim_banner()
    show_flash()
    rules = metrics.DEFAULT_RULES
    if db.list_operators(conn).empty:
        st.info("No operators yet. Use About & data → Reset to load simulated data.")
        return

    with st.expander("Log a new audit", expanded=False):
        with st.form("audit_form", clear_on_submit=True):
            op_id = operator_picker(db.list_operators(conn), key="aud_op")
            c1, c2, c3 = st.columns(3)
            audit_date = c1.date_input("Audit date", date.today())
            audit_type = c2.selectbox("Type", db.AUDIT_TYPES)
            score = c3.slider("Score", 0, 100, 90)
            auditor = st.text_input("Auditor", "Supervisor (SIM)")
            findings = st.text_area("Findings", placeholder="What went well, what needs work")
            if st.form_submit_button("Save audit", type="primary"):
                if not auditor.strip():
                    st.error("Auditor is required.")
                else:
                    db.add_audit(conn, op_id, audit_date.isoformat(), audit_type, auditor.strip(),
                                 score, findings.strip())
                    result = "passed" if score >= rules.audit_pass_score else "did not pass"
                    flash(f"Audit saved ({result}; pass mark is {rules.audit_pass_score}).")

    days = st.select_slider("Look back", options=[7, 14, 30, 60, 90], value=30,
                            format_func=lambda d: f"{d} days")
    start = (date.today() - timedelta(days=days)).isoformat()
    audits = metrics.add_audit_result(db.list_audits(conn, start=start))

    if audits.empty:
        st.info("No audits in this period.")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Audits", len(audits), border=True)
    c2.metric("Average score", f"{audits['score'].mean():.0f}", border=True)
    c3.metric("Pass rate", fmt_pct(audits["passed"].mean() * 100), border=True)

    st.subheader("Pass rate by audit type")
    by_type = (audits.groupby("audit_type")["passed"].mean() * 100).rename("Pass rate %")
    st.bar_chart(by_type, horizontal=True)

    st.subheader("Audit log")
    only_failed = st.toggle("Show only failed audits", key="aud_failed")
    view = audits[~audits["passed"]] if only_failed else audits
    st.dataframe(
        view[["audit_date", "full_name", "audit_type", "score", "passed", "auditor", "findings"]],
        hide_index=True, width="stretch",
        column_config={"audit_date": "Date", "full_name": "Operator", "audit_type": "Type",
                       "score": st.column_config.ProgressColumn("Score", format="%d", min_value=0, max_value=100),
                       "passed": st.column_config.CheckboxColumn("Passed"), "auditor": "Auditor",
                       "findings": st.column_config.TextColumn("Findings", width="large")},
    )
