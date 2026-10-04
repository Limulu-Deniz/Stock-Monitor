from __future__ import annotations

from datetime import date, datetime, timezone

from stockmonitor import marketcal as mc


def test_easter_known_dates():
    assert mc.easter(2024) == date(2024, 3, 31)
    assert mc.easter(2025) == date(2025, 4, 20)
    assert mc.easter(2026) == date(2026, 4, 5)
    assert mc.easter(2027) == date(2027, 3, 28)


def test_nyse_holidays_2026():
    h = mc.nyse_holidays(2026)
    assert set(h) == {
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
        date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3),  # 7/4 周六 → 7/3 周五休市
        date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
    }


def test_nyse_holidays_2027_weekend_shifts():
    h = mc.nyse_holidays(2027)
    assert date(2027, 6, 18) in h      # 6/19 周六 → 周五
    assert date(2027, 7, 5) in h       # 7/4 周日 → 周一
    assert date(2027, 12, 24) in h     # 12/25 周六 → 周五
    assert date(2027, 3, 26) in h      # 耶稣受难日


def test_new_years_on_saturday_is_not_observed_on_friday():
    # 2022-01-01 是周六：2021-12-31 照常开市
    assert date(2021, 12, 31) not in mc.nyse_holidays(2021)
    assert mc.is_trading_day(date(2021, 12, 31))


def test_new_years_on_sunday_observed_monday():
    assert date(2023, 1, 2) in mc.nyse_holidays(2023)


def test_trading_day_navigation():
    assert mc.is_trading_day(date(2026, 10, 2))
    assert not mc.is_trading_day(date(2026, 10, 3))   # 周六
    assert mc.next_trading_day(date(2026, 7, 2)) == date(2026, 7, 6)  # 跳过 7/3 休市和周末
    assert mc.prev_trading_day(date(2026, 7, 6)) == date(2026, 7, 2)


def test_monthly_opex():
    assert mc.monthly_opex(2026, 10) == date(2026, 10, 16)
    assert mc.monthly_opex(2026, 9) == date(2026, 9, 18)
    # 2022-04-15 既是第三个周五又是耶稣受难日 → 提前到周四
    assert mc.monthly_opex(2022, 4) == date(2022, 4, 14)


def test_early_closes_2026():
    e = mc.early_closes(2026)
    assert date(2026, 11, 27) in e        # 感恩节次日
    assert date(2026, 12, 24) in e        # 周四平安夜
    assert date(2026, 7, 3) not in e      # 当天是正式休市


def test_eastern_date_handles_dst_and_midnight():
    # 夏令时 UTC-4：2026-10-05 02:00 UTC = 10-04 22:00 ET
    assert mc.eastern_date(datetime(2026, 10, 5, 2, 0, tzinfo=timezone.utc)) == date(2026, 10, 4)
    # 冬令时 UTC-5：2026-12-01 04:30 UTC = 11-30 23:30 ET
    assert mc.eastern_date(datetime(2026, 12, 1, 4, 30, tzinfo=timezone.utc)) == date(2026, 11, 30)
    # 切换日：2026-11-01 06:30 UTC 起为 UTC-5（01:30 EDT 之后回拨）
    assert mc.eastern_date(datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)) == date(2026, 11, 1)
    assert mc.eastern_date(datetime(2026, 11, 1, 3, 59, tzinfo=timezone.utc)) == date(2026, 10, 31)


def test_upcoming_events_from_oct_4_2026():
    ev = mc.upcoming_events(date(2026, 10, 4), 30)
    kinds = [(e["date"], e["kind"]) for e in ev]
    assert ("2026-10-16", "opex") in kinds
    assert ("2026-10-28", "fomc") in kinds
    assert all(e["days"] >= 0 for e in ev)
    assert ev == sorted(ev, key=lambda e: (e["date"], e["kind"]))


def test_holiday_payload_covers_two_years():
    p = mc.holiday_payload(date(2026, 10, 4))
    assert "2026-12-25" in p["holidays"] and "2027-01-01" in p["holidays"]


def test_session_phase_across_the_day():
    utc = lambda y, m, d, h, mi: datetime(y, m, d, h, mi, tzinfo=timezone.utc)
    # 2026-10-02 周五，夏令时 UTC-4：09:30 ET = 13:30 UTC
    assert mc.session_phase(utc(2026, 10, 2, 13, 29))[0] == "pre"
    assert mc.session_phase(utc(2026, 10, 2, 13, 30))[0] == "open"
    assert mc.session_phase(utc(2026, 10, 2, 19, 59))[0] == "open"
    assert mc.session_phase(utc(2026, 10, 2, 20, 0))[0] == "post"
    assert mc.session_phase(utc(2026, 10, 3, 15, 0))[0] == "closed"   # 周六
    assert mc.session_phase(utc(2026, 7, 3, 15, 0))[0] == "closed"    # 独立日休市
    assert mc.session_phase(utc(2026, 11, 27, 18, 0))[0] == "post"    # 感恩节次日 13:00 提前收盘，冬令时 18:00 UTC = 13:00 ET
    assert mc.session_phase(utc(2026, 11, 27, 17, 59))[0] == "open"
