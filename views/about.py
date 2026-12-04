"""About & data: the business rules, CSV exports, and a reset button."""

from __future__ import annotations

from dataclasses import asdict

import pandas as pd
import streamlit as st

from tracker import db, metrics, seed
from views.common import SIM_NOTICE, flash, show_flash

RULE_DESCRIPTIONS = {
    "miss_threshold_pct": "A weekly metric below this % of target counts as missed",
    "max_shift_hours": "Paid hours in one shift above this are flagged",
    "break_required_after_hours": "Shifts longer than this require a break",
    "min_break_minutes": "Minimum break length for those shifts",
    "overtime_weekly_hours": "Paid hours per week above this are overtime",
    "drive_tolerance_hours": "Allowed gap before drive hours > paid hours is flagged",
    "audit_pass_score": "Audit pass mark",
    "at_risk_streak": "Consecutive missed/unreported weeks that make an operator high priority",
}


def render(conn) -> None:
    st.title("About & data")
    show_flash()
    st.warning(SIM_NOTICE, icon="🧪")
    st.markdown(
        "This is a portfolio project: a supervisor tool for a team of vehicle operators "
        "collecting driving data. It tracks weekly targets against results, logs audits "
        "and coaching, flags missed targets and timecard problems, and rolls everything "
        "up into a manager dashboard. It is not affiliated with any company."
    )

    st.subheader("Business rules")
    rules = pd.DataFrame(
        [(RULE_DESCRIPTIONS[k], v) for k, v in asdict(metrics.DEFAULT_RULES).items()],
        columns=["Rule", "Value"],
    )
    st.dataframe(rules, hide_index=True, width="stretch")
    st.caption("Defined once in tracker/metrics.py (the Rules dataclass).")

    st.subheader("Export data (CSV)")
    cols = st.columns(4)
    for i, table in enumerate(["operators", "weekly_targets", "weekly_results", "timecards",
                               "audits", "coaching_notes", "vehicles"]):
        csv = db.export_table(conn, table).to_csv(index=False).encode("utf-8")
        cols[i % 4].download_button(table, csv, file_name=f"{table}_SIMULATED.csv",
                                    mime="text/csv", key=f"dl_{table}")

    st.subheader("Reset simulated data")
    st.caption(f"Seeded on {db.get_meta(conn, 'seeded_on')} with random seed "
               f"{db.get_meta(conn, 'random_seed')}. Resetting rebuilds 12 weeks ending last week.")
    confirm = st.checkbox("I understand this deletes everything entered in the app")
    if st.button("Reset and regenerate", disabled=not confirm):
        db.reset_db(conn)
        seed.seed_database(conn)
        flash("Database rebuilt with fresh simulated data.")
