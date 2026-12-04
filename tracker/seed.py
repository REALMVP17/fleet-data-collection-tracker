"""Simulated data generator.

EVERYTHING this module creates is fake: names, employee codes, vehicles,
timecards, audits and coaching notes. It exists so the app has realistic
data to show without using any real company or employee information.

Design choices worth knowing:
  * A fixed random seed (default 42) makes the data reproducible: the same
    seed always produces the same dataset, which keeps tests stable.
  * Each operator gets a performance "profile" (strong, steady, struggling,
    improving) so the dashboard tells believable stories instead of noise.
  * Weekly actual hours are the SUM of daily drive hours on the timecards,
    so the two data sources agree with each other the way real data should.
  * A small number of problems are injected on purpose (missing punches,
    long shifts, skipped breaks, a week with no results) so every flag in
    the app has something to catch.

Run from the project root to rebuild the database:
    python -m tracker.seed --reset
"""

from __future__ import annotations

import argparse
import random
import sqlite3
from datetime import date, timedelta

from tracker import db

FIRST_NAMES = ["Jordan", "Avery", "Marcus", "Priya", "Diego", "Keisha", "Tyler", "Mei",
               "Andre", "Sofia", "Malik", "Hannah", "Omar", "Lena", "Carlos", "Tasha"]
LAST_NAMES = ["Reyes", "Brooks", "Nguyen", "Patel", "Coleman", "Ortiz", "Bennett", "Hayes",
              "Kim", "Foster", "Ramirez", "Sullivan", "Grant", "Wallace", "Moreno", "Price"]

PROFILES = ["strong", "steady", "steady", "struggling", "improving"]
SHIFT_START = {"Day": "06:00", "Swing": "14:00", "Night": "22:00"}
PLATFORMS = ["Sedan test rig", "SUV test rig", "Crossover test rig"]
SENSOR_KITS = ["Camera suite A", "Camera suite B"]
SUPERVISOR = "Supervisor (SIM)"
AUDITORS = ["QA Lead 1 (SIM)", "QA Lead 2 (SIM)", SUPERVISOR]

PASS_FINDINGS = [
    "Followed route plan and logging procedure.",
    "Clean pre-trip checklist; sensors verified before departure.",
    "Good scenario tagging; notes were clear and complete.",
    "Upload completed on time with no corrupted files.",
]
FAIL_FINDINGS = [
    "Skipped camera calibration check during pre-trip.",
    "Several scenarios mislabeled; re-tag required.",
    "Upload started late; partial data loss on one drive.",
    "Did not complete the safety checklist before departure.",
]


def _performance_factor(rng: random.Random, profile: str, week_index: int, total_weeks: int) -> float:
    """How close to target this operator lands in a given week (1.0 = exactly on target)."""
    if profile == "strong":
        return rng.uniform(1.00, 1.12)
    if profile == "steady":
        return rng.uniform(0.95, 1.07)
    if profile == "struggling":
        return rng.uniform(0.80, 0.99)
    # improving: starts low and climbs over the period
    progress = week_index / max(total_weeks - 1, 1)
    return rng.uniform(0.78, 0.86) + progress * 0.22


def _add_minutes(hhmm: str, minutes: int) -> str:
    h, m = map(int, hhmm.split(":"))
    total = (h * 60 + m + minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def seed_database(conn: sqlite3.Connection, weeks: int = 12, operator_count: int = 14,
                  today: date | None = None, seed: int = 42) -> dict:
    """Fill an empty database with simulated data. Returns row counts."""
    rng = random.Random(seed)
    today = today or date.today()
    this_monday = today - timedelta(days=today.weekday())
    # Completed weeks only, oldest first.
    week_starts = [this_monday - timedelta(weeks=i) for i in range(weeks, 0, -1)]

    # ---- Vehicles ----------------------------------------------------------
    vehicle_rows = [
        (f"SIM-VEH-{i:02d}", PLATFORMS[i % len(PLATFORMS)], SENSOR_KITS[i % len(SENSOR_KITS)], "In service")
        for i in range(1, 9)
    ]
    conn.executemany(
        "INSERT INTO vehicles (vehicle_code, platform, sensor_kit, status) VALUES (?, ?, ?, ?)",
        vehicle_rows,
    )

    # ---- Operators ---------------------------------------------------------
    names = rng.sample([f"{f} {l}" for f in FIRST_NAMES for l in LAST_NAMES], operator_count)
    operators = []  # (operator_id, shift, profile)
    for i, name in enumerate(names):
        shift = db.SHIFTS[i % 3]
        profile = PROFILES[i % len(PROFILES)]
        hire = this_monday - timedelta(days=rng.randint(60, 900))
        cur = conn.execute(
            """INSERT INTO operators (employee_code, full_name, shift, home_vehicle_id, hire_date)
               VALUES (?, ?, ?, ?, ?)""",
            (f"SIM-{1001 + i}", name, shift, (i % 8) + 1, hire.isoformat()),
        )
        operators.append((cur.lastrowid, shift, profile))

    # One operator will have no results for the latest week (to show "Not reported").
    unreported_op = operators[-2][0]

    target_rows, result_rows, timecard_rows, audit_rows, note_rows = [], [], [], [], []

    for w_idx, monday in enumerate(week_starts):
        week_iso = monday.isoformat()
        is_last_week = w_idx == len(week_starts) - 1

        for op_id, shift, profile in operators:
            target_hours = 28.0 if shift == "Night" else 30.0
            target_miles = target_hours * 20
            target_scenarios = int(target_hours * 4)
            target_rows.append((op_id, week_iso, target_hours, target_miles, target_scenarios))

            factor = _performance_factor(rng, profile, w_idx, len(week_starts))
            week_drive_hours = 0.0

            # ---- Daily timecards (Mon-Fri, plus an occasional Saturday) ----
            workdays = [monday + timedelta(days=d) for d in range(5)]
            if profile == "strong" and rng.random() < 0.25:
                workdays.append(monday + timedelta(days=5))  # extra shift -> overtime
            for day in workdays:
                if rng.random() < 0.03:
                    continue  # called out sick: no timecard
                clock_in = _add_minutes(SHIFT_START[shift], rng.randint(-8, 10))
                span_minutes = rng.randint(480, 500)          # ~8 hours on site
                break_minutes = 30
                drive = min(target_hours / 5 * factor * rng.uniform(0.95, 1.05), 7.4)

                roll = rng.random()
                clock_out = _add_minutes(clock_in, span_minutes)
                if roll < 0.02:
                    clock_out = None                          # forgot to clock out
                elif roll < 0.05:
                    clock_out = _add_minutes(clock_in, rng.randint(640, 700))  # long shift
                elif roll < 0.08:
                    break_minutes = rng.choice([0, 10, 15])   # short/missed break
                elif roll < 0.10:
                    drive += 2.5                              # logged more drive time than paid

                drive = round(drive, 2)
                week_drive_hours += drive
                approved = 0 if (is_last_week or clock_out is None) else 1
                timecard_rows.append((op_id, day.isoformat(), clock_in, clock_out,
                                      break_minutes, drive, approved))

            # ---- Weekly results (derived from the timecards) ----------------
            if is_last_week and op_id == unreported_op:
                pass  # results never submitted this week
            else:
                hours = round(week_drive_hours, 1)
                miles = round(hours * rng.uniform(19.0, 22.5), 0)      # ~20 mph average
                # Scenario captures track drive time (~4 per hour)
                scenarios = int(hours * rng.uniform(3.9, 4.5))
                upload = (rng.uniform(84, 96) if profile == "struggling" else rng.uniform(93, 100))
                result_rows.append((op_id, week_iso, hours, miles, scenarios, round(upload, 1)))

                missed = (hours < target_hours * 0.9 or miles < target_miles * 0.9
                          or scenarios < target_scenarios * 0.9)
                note_date = monday + timedelta(days=7)
                if missed and rng.random() < 0.6:
                    note_rows.append(_note(rng, op_id, note_date, today, "Target attainment",
                                           f"Week of {week_iso}: below target ({hours} of {target_hours} drive hrs).",
                                           "Review daily plan at start of shift; check vehicle availability."))
                elif not missed and profile == "strong" and rng.random() < 0.15:
                    note_rows.append(_note(rng, op_id, note_date, today, "Recognition",
                                           f"Week of {week_iso}: exceeded all targets.",
                                           "Recognized in team huddle.", closed=True))

            # ---- Audits ------------------------------------------------------
            if rng.random() < 0.35:
                base = {"strong": 93, "steady": 87, "struggling": 76}.get(profile, 78 + w_idx * 1.2)
                score = int(max(50, min(100, rng.gauss(base, 5))))
                audit_type = rng.choice(db.AUDIT_TYPES)
                audit_day = monday + timedelta(days=rng.randint(0, 4))
                passed = score >= 80
                findings = rng.choice(PASS_FINDINGS if passed else FAIL_FINDINGS)
                audit_rows.append((op_id, audit_day.isoformat(), audit_type,
                                   rng.choice(AUDITORS), score, findings))
                if not passed:
                    category = "Safety" if audit_type in ("Safety procedure", "Pre-trip inspection") else "Data quality"
                    note_rows.append(_note(rng, op_id, audit_day + timedelta(days=1), today, category,
                                           f"{audit_type} audit scored {score}: {findings}",
                                           "Walk through the procedure together; re-audit within two weeks."))

    # Timecard coaching notes for missing punches.
    for (op_id, work_date, _ci, clock_out, *_rest) in timecard_rows:
        if clock_out is None and rng.random() < 0.5:
            d = date.fromisoformat(work_date) + timedelta(days=1)
            note_rows.append(_note(rng, op_id, d, today, "Timecard",
                                   f"Missing clock-out on {work_date}.",
                                   "Reviewed punch procedure; set a phone reminder for end of shift."))

    conn.executemany(
        """INSERT INTO weekly_targets (operator_id, week_start, target_hours, target_miles, target_scenarios)
           VALUES (?, ?, ?, ?, ?)""", target_rows)
    conn.executemany(
        """INSERT INTO weekly_results (operator_id, week_start, actual_hours, actual_miles,
                                       actual_scenarios, upload_success_pct)
           VALUES (?, ?, ?, ?, ?, ?)""", result_rows)
    conn.executemany(
        """INSERT INTO timecards (operator_id, work_date, clock_in, clock_out, break_minutes,
                                  drive_hours_logged, supervisor_approved)
           VALUES (?, ?, ?, ?, ?, ?, ?)""", timecard_rows)
    conn.executemany(
        """INSERT INTO audits (operator_id, audit_date, audit_type, auditor, score, findings)
           VALUES (?, ?, ?, ?, ?, ?)""", audit_rows)
    conn.executemany(
        """INSERT INTO coaching_notes (operator_id, note_date, category, note, action_plan,
                                       follow_up_date, status, closed_date, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", note_rows)
    conn.commit()

    db.set_meta(conn, "data_source", "SIMULATED")
    db.set_meta(conn, "seeded_on", today.isoformat())
    db.set_meta(conn, "random_seed", str(seed))

    return {
        "vehicles": len(vehicle_rows), "operators": len(operators), "weeks": len(week_starts),
        "timecards": len(timecard_rows), "audits": len(audit_rows), "coaching_notes": len(note_rows),
    }


def _note(rng, op_id, note_date: date, today: date, category, note, action, closed=False):
    """Build a coaching-note row. Notes older than three weeks are usually closed."""
    follow_up = note_date + timedelta(days=rng.choice([7, 10, 14]))
    if note_date > today:
        note_date = today
    is_closed = closed or (today - note_date).days > 21 or rng.random() < 0.2
    closed_date = min(follow_up, today).isoformat() if is_closed else None
    return (op_id, note_date.isoformat(), category, note, action, follow_up.isoformat(),
            "Closed" if is_closed else "Open", closed_date, SUPERVISOR)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate simulated tracker data.")
    parser.add_argument("--reset", action="store_true", help="drop existing data first")
    parser.add_argument("--weeks", type=int, default=12)
    parser.add_argument("--operators", type=int, default=14)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    conn = db.get_connection()
    if args.reset:
        db.reset_db(conn)
    else:
        db.init_db(conn)
        if not db.is_empty(conn):
            print("Database already has data. Use --reset to rebuild it.")
            return
    counts = seed_database(conn, weeks=args.weeks, operator_count=args.operators, seed=args.seed)
    print("Seeded SIMULATED data:", counts)


if __name__ == "__main__":
    main()
