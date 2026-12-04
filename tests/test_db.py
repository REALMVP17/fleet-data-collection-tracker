"""Tests for the database layer and the simulated data generator.

Each test gets a fresh in-memory SQLite database, so tests never touch the
real data file and never affect each other.
"""

import sqlite3
from datetime import date

import pytest

from tracker import db, metrics, seed

FIXED_TODAY = date(2026, 12, 4)


@pytest.fixture
def conn():
    c = db.get_connection(":memory:")
    db.init_db(c)
    yield c
    c.close()


@pytest.fixture
def seeded(conn):
    seed.seed_database(conn, today=FIXED_TODAY)
    return conn


def test_empty_database(conn):
    assert db.is_empty(conn)
    assert db.list_weeks(conn) == []


def test_seed_creates_expected_shape(seeded):
    assert len(db.list_operators(seeded)) == 14
    weeks = db.list_weeks(seeded)
    assert len(weeks) == 12
    assert weeks[0] == "2026-11-23"            # last completed week before FIXED_TODAY
    assert all(date.fromisoformat(w).weekday() == 0 for w in weeks)   # all Mondays
    assert db.get_meta(seeded, "data_source") == "SIMULATED"


def test_seed_is_reproducible():
    counts = []
    for _ in range(2):
        c = db.get_connection(":memory:")
        db.init_db(c)
        counts.append(seed.seed_database(c, today=FIXED_TODAY, seed=7))
    assert counts[0] == counts[1]


def test_seed_includes_every_kind_of_flag(seeded):
    perf = metrics.add_attainment(db.weekly_performance(seeded))
    assert {metrics.STATUS_MET, metrics.STATUS_MISSED, metrics.STATUS_NOT_REPORTED} <= set(perf["status"])
    issues = " ".join(metrics.flag_timecards(db.list_timecards(seeded))["issues"])
    for issue in (metrics.ISSUE_MISSING_PUNCH, metrics.ISSUE_LONG_SHIFT, metrics.ISSUE_SHORT_BREAK):
        assert issue in issues


def test_weekly_hours_match_timecards(seeded):
    """Data integrity: reported weekly hours equal the sum of daily drive hours."""
    week = db.list_weeks(seeded)[1]
    perf = db.weekly_performance(seeded, week_start=week)
    tcs = db.list_timecards(seeded, start=week, end=db.week_end(week))
    daily = tcs.groupby("operator_id")["drive_hours_logged"].sum().round(1)
    for r in perf.itertuples():
        assert r.actual_hours == pytest.approx(daily[r.operator_id], abs=0.11)


def test_upsert_target_updates_instead_of_duplicating(seeded):
    week = db.list_weeks(seeded)[0]
    op_id = int(db.list_operators(seeded).iloc[0]["operator_id"])
    db.upsert_weekly_target(seeded, op_id, week, 25, 500, 100)
    db.upsert_weekly_target(seeded, op_id, week, 26, 520, 104)
    rows = db.weekly_performance(seeded, week_start=week, operator_id=op_id)
    assert len(rows) == 1
    assert rows.iloc[0]["target_hours"] == 26


def test_copy_targets_does_not_overwrite(seeded):
    src = db.list_weeks(seeded)[0]
    created = db.copy_targets(seeded, src, "2026-11-30")
    assert created == 14
    assert db.copy_targets(seeded, src, "2026-11-30") == 0   # second run creates nothing


def test_foreign_key_is_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        db.upsert_timecard(conn, 999, "2026-12-01", "06:00", "14:30", 30, 7)


def test_check_constraints_reject_bad_values(seeded):
    op_id = int(db.list_operators(seeded).iloc[0]["operator_id"])
    with pytest.raises(sqlite3.IntegrityError):
        db.add_audit(seeded, op_id, "2026-12-01", "Ride-along", "QA", 150)
    with pytest.raises(sqlite3.IntegrityError):
        db.add_audit(seeded, op_id, "2026-12-01", "Not a real type", "QA", 90)


def test_python_lists_match_database_checks(seeded):
    """The dropdown lists in db.py must all be accepted by the CHECK constraints."""
    op_id = int(db.list_operators(seeded).iloc[0]["operator_id"])
    for audit_type in db.AUDIT_TYPES:
        db.add_audit(seeded, op_id, "2026-12-01", audit_type, "QA", 90)
    for category in db.COACHING_CATEGORIES:
        db.add_coaching_note(seeded, op_id, "2026-12-01", category, "n", "a", "2026-12-08", "Sup")


def test_timecard_correction_and_approval(seeded):
    op_id = int(db.list_operators(seeded).iloc[0]["operator_id"])
    db.upsert_timecard(seeded, op_id, "2026-12-01", "06:00", None, 30, 7)
    db.upsert_timecard(seeded, op_id, "2026-12-01", "06:00", "14:30", 30, 7)   # fix the punch
    tc = db.list_timecards(seeded, start="2026-12-01", end="2026-12-01", operator_id=op_id)
    assert len(tc) == 1 and tc.iloc[0]["clock_out"] == "14:30"
    db.approve_timecards(seeded, [int(tc.iloc[0]["timecard_id"])])
    tc = db.list_timecards(seeded, start="2026-12-01", end="2026-12-01", operator_id=op_id)
    assert tc.iloc[0]["supervisor_approved"] == 1


def test_close_coaching_note(seeded):
    op_id = int(db.list_operators(seeded).iloc[0]["operator_id"])
    note_id = db.add_coaching_note(seeded, op_id, "2026-12-01", "Timecard", "n", "a", "2026-12-08", "Sup")
    db.close_coaching_note(seeded, note_id, "2026-12-04")
    notes = db.list_coaching_notes(seeded, operator_id=op_id)
    row = notes[notes["note_id"] == note_id].iloc[0]
    assert row["status"] == "Closed" and row["closed_date"] == "2026-12-04"


def test_export_rejects_unknown_table(seeded):
    with pytest.raises(ValueError):
        db.export_table(seeded, "operators; DROP TABLE audits")


def test_reset_clears_everything(seeded):
    db.reset_db(seeded)
    assert db.is_empty(seeded)
