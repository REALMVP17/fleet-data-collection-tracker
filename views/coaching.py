"""Coaching notes: document conversations, set follow-ups, close the loop."""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from tracker import db, metrics
from views.common import flash, operator_picker, show_flash, sim_banner


def render(conn) -> None:
    st.title("Coaching notes")
    sim_banner()
    show_flash()
    today = date.today()
    if db.list_operators(conn).empty:
        st.info("No operators yet. Use About & data → Reset to load simulated data.")
        return

    with st.expander("Add a coaching note", expanded=False):
        with st.form("coach_form", clear_on_submit=True):
            op_id = operator_picker(db.list_operators(conn), key="coach_op")
            c1, c2, c3 = st.columns(3)
            note_date = c1.date_input("Date", today)
            category = c2.selectbox("Category", db.COACHING_CATEGORIES)
            follow_up = c3.date_input("Follow up by", today + timedelta(days=7))
            note = st.text_area("What was discussed")
            action = st.text_area("Action plan / commitments")
            if st.form_submit_button("Save note", type="primary"):
                if not note.strip():
                    st.error("Write a short summary of the conversation.")
                elif follow_up < note_date:
                    st.error("Follow-up date can't be before the note date.")
                else:
                    db.add_coaching_note(conn, op_id, note_date.isoformat(), category, note.strip(),
                                         action.strip(), follow_up.isoformat(), "Supervisor (SIM)")
                    flash("Coaching note saved.")

    notes = db.list_coaching_notes(conn)
    overdue_ids = set(metrics.overdue_followups(notes, today)["note_id"]) if not notes.empty else set()
    notes = notes.assign(overdue=notes["note_id"].isin(overdue_ids))

    c1, c2, c3 = st.columns(3)
    c1.metric("Open", int((notes["status"] == "Open").sum()), border=True)
    c2.metric("Overdue follow-ups", len(overdue_ids), border=True)
    c3.metric("Closed (last 30 days)",
              int(((notes["status"] == "Closed") &
                   (notes["closed_date"] >= (today - timedelta(days=30)).isoformat())).sum()),
              border=True)

    open_tab, all_tab = st.tabs(["Open items", "All notes"])
    cols = ["note_date", "full_name", "category", "note", "action_plan", "follow_up_date",
            "overdue", "status", "closed_date"]
    config = {"note_date": "Date", "full_name": "Operator", "category": "Category",
              "note": st.column_config.TextColumn("Note", width="large"),
              "action_plan": st.column_config.TextColumn("Action plan", width="medium"),
              "follow_up_date": "Follow up by", "overdue": st.column_config.CheckboxColumn("Overdue"),
              "status": "Status", "closed_date": "Closed"}

    with open_tab:
        open_notes = notes[notes["status"] == "Open"].sort_values("follow_up_date")
        if open_notes.empty:
            st.success("No open coaching items.")
        else:
            st.dataframe(open_notes[cols], hide_index=True, width="stretch", column_config=config)
            labels = {int(r.note_id): f"{r.full_name}: {r.category} (due {r.follow_up_date})"
                      for r in open_notes.itertuples(index=False)}
            to_close = st.selectbox("Close a completed item", list(labels), format_func=labels.get)
            if st.button("Mark as closed", type="primary"):
                db.close_coaching_note(conn, to_close, today.isoformat())
                flash("Coaching item closed.")

    with all_tab:
        category = st.multiselect("Category", db.COACHING_CATEGORIES, key="coach_cat")
        view = notes[notes["category"].isin(category)] if category else notes
        st.dataframe(view[cols], hide_index=True, width="stretch", column_config=config)
