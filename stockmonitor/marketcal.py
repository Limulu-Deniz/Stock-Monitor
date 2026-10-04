"""美股交易日历：休市日、提前收盘日、期权到期日、FOMC 会议日。

规则来自 NYSE 公布的常规假期安排（节假日落在周六则提前到周五、落在周日则顺延到周一；
唯一例外是元旦落在周六时周五照常开市）。临时休市（如国家哀悼日）无法预知，不在此列。
FOMC 日期来自美联储官网公布的 2026 年会议日程；其他年份请以官网为准。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

# 联储官网公布的 2026 年 FOMC 会议（起止日；决议在第二天公布）
FOMC_MEETINGS: dict[int, list[tuple[date, date]]] = {
    2026: [
        (date(2026, 1, 27), date(2026, 1, 28)),
        (date(2026, 3, 17), date(2026, 3, 18)),
        (date(2026, 4, 28), date(2026, 4, 29)),
        (date(2026, 6, 16), date(2026, 6, 17)),
        (date(2026, 7, 28), date(2026, 7, 29)),
        (date(2026, 9, 15), date(2026, 9, 16)),
        (date(2026, 10, 27), date(2026, 10, 28)),
        (date(2026, 12, 8), date(2026, 12, 9)),
    ],
}


def easter(year: int) -> date:
    """复活节（格里高利历，匿名算法）。"""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month, day = divmod(h + l_ - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """当月第 n 个星期几（weekday: 周一=0）。"""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(d: date, *, saturday_to_friday: bool = True) -> date | None:
    if d.weekday() == 5:
        return d - timedelta(days=1) if saturday_to_friday else None
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def nyse_holidays(year: int) -> dict[date, str]:
    """某年的 NYSE 全天休市日 → 名称。"""
    out: dict[date, str] = {}

    def add(d: date | None, name: str) -> None:
        if d is not None and d.year == year:
            out[d] = name

    add(_observed(date(year, 1, 1), saturday_to_friday=False), "元旦")
    add(_nth_weekday(year, 1, 0, 3), "马丁·路德·金纪念日")
    add(_nth_weekday(year, 2, 0, 3), "总统日")
    add(easter(year) - timedelta(days=2), "耶稣受难日")
    add(_last_weekday(year, 5, 0), "阵亡将士纪念日")
    if year >= 2022:
        add(_observed(date(year, 6, 19)), "六月节（Juneteenth）")
    add(_observed(date(year, 7, 4)), "独立日")
    add(_nth_weekday(year, 9, 0, 1), "劳动节")
    add(_nth_weekday(year, 11, 3, 4), "感恩节")
    add(_observed(date(year, 12, 25)), "圣诞节")
    # 下一年元旦落在周六时，NYSE 不会在去年最后一个周五休市，所以这里无需处理
    return out


def early_closes(year: int) -> dict[date, str]:
    """13:00 ET 提前收盘的日子。"""
    out: dict[date, str] = {}
    holidays = nyse_holidays(year)
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    out[thanksgiving + timedelta(days=1)] = "感恩节次日"
    jul3 = date(year, 7, 3)
    if jul3.weekday() < 4 and jul3 not in holidays:
        out[jul3] = "独立日前一天"
    dec24 = date(year, 12, 24)
    if dec24.weekday() < 4 and dec24 not in holidays:
        out[dec24] = "平安夜"
    return out


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in nyse_holidays(d.year)


def next_trading_day(d: date) -> date:
    """严格晚于 d 的下一个交易日。"""
    nxt = d + timedelta(days=1)
    while not is_trading_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def prev_trading_day(d: date) -> date:
    """严格早于 d 的上一个交易日。"""
    prv = d - timedelta(days=1)
    while not is_trading_day(prv):
        prv -= timedelta(days=1)
    return prv


def monthly_opex(year: int, month: int) -> date:
    """月度期权到期日：当月第三个周五；若休市则提前到前一个交易日。"""
    d = _nth_weekday(year, month, 4, 3)
    return d if is_trading_day(d) else prev_trading_day(d)


def _eastern_offset(now_utc: datetime) -> timedelta:
    """纽约相对 UTC 的偏移（夏令时：3 月第二个周日 2:00 起，到 11 月第一个周日 2:00 止）。"""
    y = now_utc.year
    dst_start = datetime.combine(_nth_weekday(y, 3, 6, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=7)
    dst_end = datetime.combine(_nth_weekday(y, 11, 6, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=6)
    return timedelta(hours=-4) if dst_start <= now_utc < dst_end else timedelta(hours=-5)


def eastern_date(now_utc: datetime) -> date:
    """UTC 时刻对应的美东日期（不依赖系统时区库）。"""
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_utc = now_utc.astimezone(timezone.utc)
    return (now_utc + _eastern_offset(now_utc)).date()


def upcoming_events(today: date, horizon_days: int = 45) -> list[dict[str, object]]:
    """未来 horizon_days 天内值得知道的日子：休市、提前收盘、期权到期、FOMC。"""
    end = today + timedelta(days=horizon_days)
    events: list[dict[str, object]] = []

    def push(d: date, label: str, kind: str, note: str = "") -> None:
        if today <= d <= end:
            events.append({"date": d.isoformat(), "days": (d - today).days, "label": label, "kind": kind, "note": note})

    for year in {today.year, end.year}:
        for d, name in nyse_holidays(year).items():
            push(d, f"休市：{name}", "closed")
        for d, name in early_closes(year).items():
            push(d, f"提前收盘（13:00 ET）：{name}", "early")
        for month in range(1, 13):
            d = monthly_opex(year, month)
            if month in (3, 6, 9, 12):
                push(d, "季度期权到期（三巫日）", "opex", "股指期货、股指期权、个股期权同日到期，成交量和波动常放大")
            else:
                push(d, "月度期权到期", "opex", "到期周内个股常被“钉”在大持仓行权价附近")
        for start, stop in FOMC_MEETINGS.get(year, []):
            push(stop, "FOMC 利率决议", "fomc", f"会议 {start.month}/{start.day}–{stop.month}/{stop.day}，决议与发布会在最后一天美东 14:00 起")
    events.sort(key=lambda e: (e["date"], e["kind"]))
    return events


def holiday_payload(today: date) -> dict[str, list[str]]:
    """给前端 JS 判断“今天是否开市”用：覆盖今年和明年。"""
    holidays: list[str] = []
    early: list[str] = []
    for year in (today.year, today.year + 1):
        holidays += [d.isoformat() for d in sorted(nyse_holidays(year))]
        early += [d.isoformat() for d in sorted(early_closes(year))]
    return {"holidays": holidays, "early": early}


def eastern_now(now_utc: datetime) -> datetime:
    """UTC 时刻对应的美东“墙上时间”（不带时区信息）。"""
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_utc = now_utc.astimezone(timezone.utc)
    return (now_utc + _eastern_offset(now_utc)).replace(tzinfo=None)


def session_phase(now_utc: datetime) -> tuple[str, str]:
    """当前美股所处时段 → (机器可读, 中文)：pre 盘前 / open 盘中 / post 盘后 / closed 休市日。"""
    et = eastern_now(now_utc)
    d = et.date()
    if not is_trading_day(d):
        return "closed", "休市日"
    minutes = et.hour * 60 + et.minute
    if minutes < 9 * 60 + 30:
        return "pre", "盘前"
    close = 13 * 60 if d in early_closes(d.year) else 16 * 60
    if minutes < close:
        return "open", "盘中"
    return "post", "盘后"
