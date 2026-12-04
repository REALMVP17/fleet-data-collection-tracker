-- Fleet Data Collection Tracker: database schema (SQLite)
-- All rows in this database are SIMULATED for demonstration purposes.
--
-- Design notes
--   * Dates are stored as ISO-8601 text ('YYYY-MM-DD'); times as 'HH:MM' (24h).
--     SQLite has no native DATE type, and ISO text sorts correctly as a string.
--   * Targets and results live in separate tables: a supervisor sets targets
--     BEFORE the week, operators report results AFTER it. A view joins them.
--   * CHECK constraints enforce valid values in the database itself, so bad
--     data is rejected even if it does not come through the UI.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
    vehicle_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_code TEXT NOT NULL UNIQUE,          -- e.g. SIM-VEH-01
    platform     TEXT NOT NULL,                 -- generic body type, not a real model
    sensor_kit   TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'In service'
                 CHECK (status IN ('In service', 'Maintenance', 'Retired'))
);

CREATE TABLE IF NOT EXISTS operators (
    operator_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code   TEXT NOT NULL UNIQUE,       -- e.g. SIM-1001
    full_name       TEXT NOT NULL,
    shift           TEXT NOT NULL CHECK (shift IN ('Day', 'Swing', 'Night')),
    home_vehicle_id INTEGER REFERENCES vehicles(vehicle_id) ON DELETE SET NULL,
    hire_date       TEXT NOT NULL,
    is_active       INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS weekly_targets (
    target_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    operator_id      INTEGER NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
    week_start       TEXT NOT NULL,             -- always a Monday
    target_hours     REAL NOT NULL CHECK (target_hours >= 0),
    target_miles     REAL NOT NULL CHECK (target_miles >= 0),
    target_scenarios INTEGER NOT NULL CHECK (target_scenarios >= 0),
    UNIQUE (operator_id, week_start)            -- one target set per operator per week
);

CREATE TABLE IF NOT EXISTS weekly_results (
    result_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    operator_id        INTEGER NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
    week_start         TEXT NOT NULL,
    actual_hours       REAL NOT NULL CHECK (actual_hours >= 0),
    actual_miles       REAL NOT NULL CHECK (actual_miles >= 0),
    actual_scenarios   INTEGER NOT NULL CHECK (actual_scenarios >= 0),
    upload_success_pct REAL NOT NULL CHECK (upload_success_pct BETWEEN 0 AND 100),
    UNIQUE (operator_id, week_start)
);

CREATE TABLE IF NOT EXISTS timecards (
    timecard_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    operator_id         INTEGER NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
    work_date           TEXT NOT NULL,
    clock_in            TEXT NOT NULL,          -- 'HH:MM'
    clock_out           TEXT,                   -- NULL = missing punch
    break_minutes       INTEGER NOT NULL DEFAULT 0 CHECK (break_minutes >= 0),
    drive_hours_logged  REAL NOT NULL DEFAULT 0 CHECK (drive_hours_logged >= 0),
    supervisor_approved INTEGER NOT NULL DEFAULT 0 CHECK (supervisor_approved IN (0, 1)),
    UNIQUE (operator_id, work_date)
);

CREATE TABLE IF NOT EXISTS audits (
    audit_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    operator_id INTEGER NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
    audit_date  TEXT NOT NULL,
    audit_type  TEXT NOT NULL CHECK (audit_type IN
                ('Ride-along', 'Data quality', 'Pre-trip inspection', 'Safety procedure')),
    auditor     TEXT NOT NULL,
    score       INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    findings    TEXT
);

CREATE TABLE IF NOT EXISTS coaching_notes (
    note_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    operator_id    INTEGER NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
    note_date      TEXT NOT NULL,
    category       TEXT NOT NULL CHECK (category IN
                   ('Target attainment', 'Timecard', 'Data quality', 'Safety', 'Recognition')),
    note           TEXT NOT NULL,
    action_plan    TEXT,
    follow_up_date TEXT,
    status         TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Closed')),
    closed_date    TEXT,
    created_by     TEXT NOT NULL
);

-- Indexes on the columns the app filters by most often.
CREATE INDEX IF NOT EXISTS idx_timecards_date      ON timecards(work_date);
CREATE INDEX IF NOT EXISTS idx_audits_date         ON audits(audit_date);
CREATE INDEX IF NOT EXISTS idx_coaching_status     ON coaching_notes(status);
CREATE INDEX IF NOT EXISTS idx_targets_week        ON weekly_targets(week_start);

-- One row per operator per week: target next to actual.
-- LEFT JOIN keeps weeks where a target exists but no result was reported yet.
CREATE VIEW IF NOT EXISTS v_weekly_performance AS
SELECT
    o.operator_id,
    o.employee_code,
    o.full_name,
    o.shift,
    t.week_start,
    t.target_hours,
    r.actual_hours,
    t.target_miles,
    r.actual_miles,
    t.target_scenarios,
    r.actual_scenarios,
    r.upload_success_pct
FROM weekly_targets t
JOIN operators o            ON o.operator_id = t.operator_id
LEFT JOIN weekly_results r  ON r.operator_id = t.operator_id
                           AND r.week_start  = t.week_start
WHERE o.is_active = 1;
