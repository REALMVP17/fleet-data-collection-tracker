"""Fleet Data Collection Tracker: Streamlit entry point.

Run locally:   streamlit run app.py

This file only does three things: page setup, opening the database (and filling
it with simulated data on first run), and routing to the selected page.
"""

from __future__ import annotations

import streamlit as st

from tracker import db, seed
from views import about, audits, coaching, dashboard, operator, timecards, weekly

st.set_page_config(page_title="Fleet Data Collection Tracker", page_icon="🚗", layout="wide")


@st.cache_resource
def get_conn():
    """One shared connection for the app's lifetime (cached across reruns).

    On first run, or on a fresh cloud deploy, the database is empty, so it is
    filled with simulated data automatically.
    """
    conn = db.get_connection()
    db.init_db(conn)
    if db.is_empty(conn):
        seed.seed_database(conn)
    return conn


PAGES = {
    "Manager dashboard": dashboard.render,
    "Targets & results": weekly.render,
    "Timecards": timecards.render,
    "Audits": audits.render,
    "Coaching notes": coaching.render,
    "Operator profile": operator.render,
    "About & data": about.render,
}

with st.sidebar:
    st.markdown("### 🚗 Fleet Data Collection Tracker")
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    st.divider()
    st.caption("🧪 All data is **simulated** for demonstration.")
    st.caption("Built with Python · SQLite · Streamlit")

PAGES[choice](get_conn())
