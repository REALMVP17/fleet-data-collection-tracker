"""Database layer.

Every SQL statement in the app lives in this module. The Streamlit pages call
these functions and never write SQL themselves, which keeps the UI simple and
makes the data access easy to test on its own.

All queries use ``?`` placeholders (parameterized queries) so user input is
never pasted into SQL text. That is the standard defense against SQL injection.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "fleet_tracker.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Allowed values. These mirror the CHECK constraints in schema.sql so the UI
# can build dropdowns from one list (tests confirm the two stay in sync).
SHIFTS = ["Day", "Swing", "Night"]
AUDIT_TYPES = ["Ride-along", "Data quality", "Pre-trip inspection", "Safety procedure"]
COACHING_CATEGORIES = ["Target attainment", "Timecard", "Data quality", "Safety", "Recognition"]

# Child tables first, so dropping never breaks a foreign key.
TABLES = [
    "coaching_notes", "audits", "timecards", "weekly_results",
    "weekly_targets", "operators", "vehicles", "app_meta",
]


# --------------------------------------------------------------------------- #
# Connection and setup
# --------------------------------------------------------------------------- #
def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enforced.

    Pass ":memory:" for a throwaway in-memory database (used by the tests).
    """
    db_path = str(db_path)
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: Streamlit may run reruns on different threads.
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite leaves FKs off by default
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create tables, indexes and views if they do not exist yet."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


def reset_db(conn: sqlite3.Connection) -> None:
    """Drop everything and recreate an empty schema."""
    conn.execute("DROP VIEW IF EXISTS v_weekly_performance")
    for table in TABLES:  # names come from the constant above, never from users
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.commit()
    init_db(conn)


def is_empty(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) FROM operators").fetchone()[0] == 0


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def _df(conn: sqlite3.Connection, sql: str, params: list | tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=list(params))


def week_end(week_start: str) -> str:
    """Sunday that closes the week starting on the given Monday."""
    return (date.fromisoformat(week_start) + timedelta(days=6)).isoformat()


# --------------------------------------------------------------------------- #
# Operators and weeks
# --------------------------------------------------------------------------- #
def list_operators(conn: sqlite3.Connection, active_only: bool = True) -> pd.DataFrame:
    sql = """
        SELECT o.operator_id, o.employee_code, o.full_name, o.shift, o.hire_date,
               o.is_active, v.vehicle_code, v.platform
        FROM operators o
        LEFT JOIN vehicles v ON v.vehicle_id = o.home_vehicle_id
    """
    if active_only:
        sql += " WHERE o.is_active = 1"
    sql += " ORDER BY o.full_name"
    return _df(conn, sql)


def list_weeks(conn: sqlite3.Connection) -> list[str]:
    """Every week that has targets, newest first."""
    rows = conn.execute(
        "SELECT DISTINCT week_start FROM weekly_targets ORDER BY week_start DESC"
    ).fetchall()
    return [r[0] for r in rows]


# --------------------------------------------------------------------------- #
# Weekly targets and results
# --------------------------------------------------------------------------- #
def weekly_performance(
    conn: sqlite3.Connection, week_start: str | None = None, operator_id: int | None = None
) -> pd.DataFrame:
    sql = "SELECT * FROM v_weekly_performance WHERE 1 = 1"
    params: list = []
    if week_start:
        sql += " AND week_start = ?"
        params.append(week_start)
    if operator_id is not None:
        sql += " AND operator_id = ?"
        params.append(int(operator_id))
    sql += " ORDER BY week_start, full_name"
    return _df(conn, sql, params)


def upsert_weekly_target(conn, operator_id, week_start, target_hours, target_miles, target_scenarios):
    """Insert a target, or update it if one already exists for that operator and week."""
    conn.execute(
        """
        INSERT INTO weekly_targets (operator_id, week_start, target_hours, target_miles, target_scenarios)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(operator_id, week_start) DO UPDATE SET
            target_hours     = excluded.target_hours,
            target_miles     = excluded.target_miles,
            target_scenarios = excluded.target_scenarios
        """,
        (int(operator_id), week_start, float(target_hours), float(target_miles), int(target_scenarios)),
    )
    conn.commit()


def copy_targets(conn: sqlite3.Connection, from_week: str, to_week: str) -> int:
    """Copy one week's targets to another week. Existing targets are left alone.

    Returns the number of targets created.
    """
    cur = conn.execute(
        """
        INSERT INTO weekly_targets (operator_id, week_start, target_hours, target_miles, target_scenarios)
        SELECT t.operator_id, ?, t.target_hours, t.target_miles, t.target_scenarios
        FROM weekly_targets t
        JOIN operators o ON o.operator_id = t.operator_id
        WHERE t.week_start = ? AND o.is_active = 1
        ON CONFLICT(operator_id, week_start) DO NOTHING
        """,
        (to_week, from_week),
    )
    conn.commit()
    return cur.rowcount


def upsert_weekly_result(conn, operator_id, week_start, actual_hours, actual_miles,
                         actual_scenarios, upload_success_pct):
    conn.execute(
        """
        INSERT INTO weekly_results (operator_id, week_start, actual_hours, actual_miles,
                                    actual_scenarios, upload_success_pct)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(operator_id, week_start) DO UPDATE SET
            actual_hours       = excluded.actual_hours,
            actual_miles       = excluded.actual_miles,
            actual_scenarios   = excluded.actual_scenarios,
            upload_success_pct = excluded.upload_success_pct
        """,
        (int(operator_id), week_start, float(actual_hours), float(actual_miles),
         int(actual_scenarios), float(upload_success_pct)),
    )
    conn.commit()


# --------------------------------------------------------------------------- #
# Timecards
# --------------------------------------------------------------------------- #
def list_timecards(conn, start: str | None = None, end: str | None = None,
                   operator_id: int | None = None) -> pd.DataFrame:
    sql = """
        SELECT t.timecard_id, t.operator_id, o.employee_code, o.full_name, o.shift,
               t.work_date, t.clock_in, t.clock_out, t.break_minutes,
               t.drive_hours_logged, t.supervisor_approved
        FROM timecards t
        JOIN operators o ON o.operator_id = t.operator_id
        WHERE 1 = 1
    """
    params: list = []
    if start:
        sql += " AND t.work_date >= ?"
        params.append(start)
    if end:
        sql += " AND t.work_date <= ?"
        params.append(end)
    if operator_id is not None:
        sql += " AND t.operator_id = ?"
        params.append(int(operator_id))
    sql += " ORDER BY t.work_date, o.full_name"
    return _df(conn, sql, params)


def upsert_timecard(conn, operator_id, work_date, clock_in, clock_out, break_minutes,
                    drive_hours_logged, supervisor_approved=False):
    """Add a timecard or correct an existing one (one timecard per operator per day)."""
    conn.execute(
        """
        INSERT INTO timecards (operator_id, work_date, clock_in, clock_out, break_minutes,
                               drive_hours_logged, supervisor_approved)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(operator_id, work_date) DO UPDATE SET
            clock_in            = excluded.clock_in,
            clock_out           = excluded.clock_out,
            break_minutes       = excluded.break_minutes,
            drive_hours_logged  = excluded.drive_hours_logged,
            supervisor_approved = excluded.supervisor_approved
        """,
        (int(operator_id), work_date, clock_in, clock_out or None, int(break_minutes),
         float(drive_hours_logged), int(bool(supervisor_approved))),
    )
    conn.commit()


def approve_timecards(conn: sqlite3.Connection, timecard_ids: list[int]) -> int:
    conn.executemany(
        "UPDATE timecards SET supervisor_approved = 1 WHERE timecard_id = ?",
        [(int(i),) for i in timecard_ids],
    )
    conn.commit()
    return len(timecard_ids)


# --------------------------------------------------------------------------- #
# Audits
# --------------------------------------------------------------------------- #
def list_audits(conn, operator_id: int | None = None, start: str | None = None,
                end: str | None = None) -> pd.DataFrame:
    sql = """
        SELECT a.audit_id, a.operator_id, o.employee_code, o.full_name, a.audit_date,
               a.audit_type, a.auditor, a.score, a.findings
        FROM audits a
        JOIN operators o ON o.operator_id = a.operator_id
        WHERE 1 = 1
    """
    params: list = []
    if operator_id is not None:
        sql += " AND a.operator_id = ?"
        params.append(int(operator_id))
    if start:
        sql += " AND a.audit_date >= ?"
        params.append(start)
    if end:
        sql += " AND a.audit_date <= ?"
        params.append(end)
    sql += " ORDER BY a.audit_date DESC, o.full_name"
    return _df(conn, sql, params)


def add_audit(conn, operator_id, audit_date, audit_type, auditor, score, findings="") -> int:
    cur = conn.execute(
        """
        INSERT INTO audits (operator_id, audit_date, audit_type, auditor, score, findings)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (int(operator_id), audit_date, audit_type, auditor, int(score), findings),
    )
    conn.commit()
    return cur.lastrowid


# --------------------------------------------------------------------------- #
# Coaching notes
# --------------------------------------------------------------------------- #
def list_coaching_notes(conn, operator_id: int | None = None,
                        status: str | None = None) -> pd.DataFrame:
    sql = """
        SELECT c.note_id, c.operator_id, o.employee_code, o.full_name, c.note_date,
               c.category, c.note, c.action_plan, c.follow_up_date, c.status,
               c.closed_date, c.created_by
        FROM coaching_notes c
        JOIN operators o ON o.operator_id = c.operator_id
        WHERE 1 = 1
    """
    params: list = []
    if operator_id is not None:
        sql += " AND c.operator_id = ?"
        params.append(int(operator_id))
    if status:
        sql += " AND c.status = ?"
        params.append(status)
    sql += " ORDER BY c.note_date DESC, o.full_name"
    return _df(conn, sql, params)


def add_coaching_note(conn, operator_id, note_date, category, note, action_plan,
                      follow_up_date, created_by) -> int:
    cur = conn.execute(
        """
        INSERT INTO coaching_notes (operator_id, note_date, category, note, action_plan,
                                    follow_up_date, status, created_by)
        VALUES (?, ?, ?, ?, ?, ?, 'Open', ?)
        """,
        (int(operator_id), note_date, category, note, action_plan, follow_up_date, created_by),
    )
    conn.commit()
    return cur.lastrowid


def close_coaching_note(conn, note_id: int, closed_date: str) -> None:
    conn.execute(
        "UPDATE coaching_notes SET status = 'Closed', closed_date = ? WHERE note_id = ?",
        (closed_date, int(note_id)),
    )
    conn.commit()


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #
def export_table(conn: sqlite3.Connection, table: str) -> pd.DataFrame:
    if table not in TABLES:  # whitelist: table names cannot be parameterized
        raise ValueError(f"Unknown table: {table}")
    return _df(conn, f"SELECT * FROM {table}")
