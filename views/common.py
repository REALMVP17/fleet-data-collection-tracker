"""Shared UI helpers used by every page."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd
import streamlit as st

SIM_NOTICE = (
    "**Simulated data.** Every operator, vehicle, timecard, audit and coaching note in "
    "this app is randomly generated for demonstration. None of it is real company or "
    "employee data."
)


def sim_banner() -> None:
    st.info(SIM_NOTICE, icon="🧪")


def week_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    end = d + timedelta(days=6)
    return f"Week of {d:%b} {d.day}, {d.year} (to {end:%b} {end.day})"


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_picker(weeks: list[str], key: str, label: str = "Week") -> str:
    return st.selectbox(label, weeks, format_func=week_label, key=key)


def operator_picker(ops: pd.DataFrame, key: str, label: str = "Operator") -> int:
    labels = {
        int(r.operator_id): f"{r.full_name} ({r.employee_code}, {r.shift})"
        for r in ops.itertuples(index=False)
    }
    return st.selectbox(label, list(labels), format_func=lambda i: labels[i], key=key)


def fmt_pct(value: float) -> str:
    return "n/a" if value is None or (isinstance(value, float) and math.isnan(value)) else f"{value:.0f}%"


def pct_column(label: str) -> st.column_config.ProgressColumn:
    return st.column_config.ProgressColumn(label, format="%.0f%%", min_value=0, max_value=120)


# Flash messages survive one st.rerun(), so "Saved" still shows after the page refreshes.
def flash(message: str) -> None:
    st.session_state["_flash"] = message
    st.rerun()


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if message:
        st.success(message)
