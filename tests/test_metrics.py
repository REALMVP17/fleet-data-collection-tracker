"""Unit tests for the business rules in tracker/metrics.py."""

import math
from datetime import date

import pandas as pd
import pytest

from tracker import metrics as m


def perf_row(op_id=1, name="Test Op", week="2026-11-23", hours=(30, 30), miles=(600, 600),
             scen=(120, 120), upload=99.0):
    return {
        "operator_id": op_id, "full_name": name, "week_start": week,
        "target_hours": hours[0], "actual_hours": hours[1],
        "target_miles": miles[0], "actual_miles": miles[1],
        "target_scenarios": scen[0], "actual_scenarios": scen[1],
        "upload_success_pct": upload,
    }


def tc_row(clock_in="06:00", clock_out="14:30", brk=30, drive=7.0, work_date="2026-11-23", op_id=1):
    return {"timecard_id": 1, "operator_id": op_id, "full_name": "Test Op", "work_date": work_date,
            "clock_in": clock_in, "clock_out": clock_out, "break_minutes": brk,
            "drive_hours_logged": drive, "supervisor_approved": 0}


# ---- Attainment -------------------------------------------------------------
def test_pct_of_target_basic():
    assert m.pct_of_target(27, 30) == 90.0


@pytest.mark.parametrize("actual,target", [(10, 0), (None, 30), (math.nan, 30), (10, None)])
def test_pct_of_target_returns_nan_when_not_comparable(actual, target):
    assert math.isnan(m.pct_of_target(actual, target))


def test_exactly_at_threshold_is_met():
    df = m.add_attainment(pd.DataFrame([perf_row(hours=(30, 27))]))  # exactly 90%
    assert df.loc[0, "status"] == m.STATUS_MET


def test_below_threshold_on_one_metric_is_missed():
    df = m.add_attainment(pd.DataFrame([perf_row(scen=(120, 100))]))  # 83%
    assert df.loc[0, "status"] == m.STATUS_MISSED
    assert df.loc[0, "missed_metrics"] == "Scenarios"


def test_missing_result_is_not_reported():
    df = m.add_attainment(pd.DataFrame([perf_row(hours=(30, None), miles=(600, None), scen=(120, None))]))
    assert df.loc[0, "status"] == m.STATUS_NOT_REPORTED


def test_custom_rules_change_the_threshold():
    strict = m.Rules(miss_threshold_pct=100)
    df = m.add_attainment(pd.DataFrame([perf_row(hours=(30, 29))]), rules=strict)
    assert df.loc[0, "status"] == m.STATUS_MISSED


def test_streak_counts_only_trailing_misses():
    rows = [
        perf_row(week="2026-11-02", hours=(30, 20)),   # missed
        perf_row(week="2026-11-09", hours=(30, 30)),   # met (breaks the streak)
        perf_row(week="2026-11-16", hours=(30, 20)),   # missed
        perf_row(week="2026-11-23", hours=(30, None), miles=(600, None), scen=(120, None)),  # not reported
    ]
    perf = m.add_attainment(pd.DataFrame(rows))
    streaks = m.consecutive_miss_streaks(perf, "2026-11-23")
    assert streaks.loc[0, "streak"] == 2
    # Looking back from an earlier week ignores later weeks.
    assert m.consecutive_miss_streaks(perf, "2026-11-09").loc[0, "streak"] == 0


# ---- Timecards ----------------------------------------------------------------
def test_shift_hours_normal_day():
    assert m.shift_hours("06:00", "14:30", 30) == (8.5, 8.0)


def test_shift_hours_overnight():
    assert m.shift_hours("22:00", "06:30", 30) == (8.5, 8.0)


def test_shift_hours_missing_punch():
    span, paid = m.shift_hours("06:00", None, 30)
    assert math.isnan(span) and math.isnan(paid)


@pytest.mark.parametrize("bad", ["6am", "25:00", "12:75", "noon"])
def test_shift_hours_rejects_bad_times(bad):
    with pytest.raises(ValueError):
        m.shift_hours(bad, "14:00", 30)


@pytest.mark.parametrize("row,expected", [
    (tc_row(), []),
    (tc_row(clock_out=None), [m.ISSUE_MISSING_PUNCH]),
    (tc_row(clock_out="17:30"), [m.ISSUE_LONG_SHIFT]),                       # 11h span, 10.5 paid
    (tc_row(brk=10), [m.ISSUE_SHORT_BREAK]),
    (tc_row(drive=9.0), [m.ISSUE_DRIVE_GT_PAID]),
    (tc_row(drive=8.2), []),                                                 # inside tolerance
    (tc_row(clock_in="06:00", clock_out="11:00", brk=0, drive=4), []),       # 5h: no break needed
])
def test_flag_timecards(row, expected):
    flagged = m.flag_timecards(pd.DataFrame([row]))
    found = [i for i in flagged.loc[0, "issues"].split(", ") if i]
    assert found == expected
    assert flagged.loc[0, "week_start"] == "2026-11-23"


def test_weekly_overtime():
    days = [tc_row(work_date=f"2026-11-{d}", clock_out="15:30") for d in range(23, 28)]  # 9 paid x 5
    hours = m.weekly_hours(m.flag_timecards(pd.DataFrame(days)))
    assert hours.loc[0, "paid_hours"] == 45.0
    assert bool(hours.loc[0, "overtime"]) is True


def test_week_start_of():
    assert m.week_start_of("2026-12-04") == "2026-11-30"   # Friday -> Monday
    assert m.week_start_of("2026-11-30") == "2026-11-30"   # Monday stays Monday


# ---- Coaching and attention list --------------------------------------------
def test_overdue_followups():
    notes = pd.DataFrame([
        {"note_id": 1, "status": "Open", "follow_up_date": "2026-11-01", "full_name": "A"},
        {"note_id": 2, "status": "Open", "follow_up_date": "2026-12-20", "full_name": "B"},
        {"note_id": 3, "status": "Closed", "follow_up_date": "2026-11-01", "full_name": "C"},
    ])
    assert m.overdue_followups(notes, date(2026, 12, 4))["note_id"].tolist() == [1]


def test_attention_list_puts_high_priority_first():
    perf = m.add_attainment(pd.DataFrame([
        perf_row(op_id=1, name="Zed", hours=(30, 25)),                       # missed -> Medium
        perf_row(op_id=2, name="Amy", hours=(30, None), miles=(600, None), scen=(120, None)),  # High
    ]))
    streaks = m.consecutive_miss_streaks(perf, "2026-11-23")
    empty = pd.DataFrame()
    out = m.build_attention_list(perf, streaks, empty, empty, empty,
                                 pd.DataFrame(columns=["status", "follow_up_date", "full_name"]),
                                 date(2026, 12, 4))
    assert out["Priority"].tolist() == ["High", "Medium"]
    assert out["Operator"].tolist() == ["Amy", "Zed"]
