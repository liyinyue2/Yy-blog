"""日程服务：事件存储 + 重复规则展开（月视图消费）。

重复语义（2026-12-10 定）：
- none    单日事件；
- daily   自当日起每天；
- weekly  自当日起每周同 weekday；
- monthly 自当月起每月同 day-of-month，月份天数不足则跳过（如 31 日遇 2 月）；
- repeat_until 为任一规则的终止日（含），空串=无限（展开时以查询月边界截断）。
展开在服务端完成，前端只消费 occurrence 列表，避免前后端两套日历算法漂移。
"""
from __future__ import annotations

import calendar as pycal
from datetime import date, timedelta

from app.core.database import db

REPEAT_RULES = ("none", "daily", "weekly", "monthly")


def _row(r) -> dict:
    return {
        "id": r["id"], "title": r["title"], "day": r["day"],
        "start_time": r["start_time"], "end_time": r["end_time"],
        "place": r["place"], "note": r["note"],
        "repeat_rule": r["repeat_rule"], "repeat_until": r["repeat_until"],
    }


def _occurrences(ev: dict, lo: date, hi: date) -> list[date]:
    day = date.fromisoformat(ev["day"])
    until = date.fromisoformat(ev["repeat_until"]) if ev.get("repeat_until") else None
    hi_eff = min(hi, until) if until else hi
    if hi_eff < day:
        return []
    out: list[date] = []
    rule = ev["repeat_rule"]
    if rule == "none":
        if lo <= day <= hi_eff:
            out.append(day)
    elif rule == "daily":
        d = max(day, lo)
        while d <= hi_eff:
            out.append(d)
            d += timedelta(days=1)
    elif rule == "weekly":
        d = max(day, lo)
        while d <= hi_eff:
            if d.weekday() == day.weekday():
                out.append(d)
            d += timedelta(days=1)
    elif rule == "monthly":
        start = max(day, lo)
        y, m = start.year, start.month
        while (y, m) <= (hi.year, hi.month):
            if pycal.monthrange(y, m)[1] >= day.day:
                cand = date(y, m, day.day)
                if lo <= cand <= hi_eff:
                    out.append(cand)
            m += 1
            if m == 13:
                m, y = 1, y + 1
    return out


def list_month(month: str) -> list[dict]:
    """返回 month（YYYY-MM）内的全部 occurrence，按 日→时间→标题 排序。"""
    y, m = (int(part) for part in month.split("-"))
    lo, hi = date(y, m, 1), date(y, m, pycal.monthrange(y, m)[1])
    rows = [dict(r) for r in db.conn().execute(
        "SELECT * FROM workspace.calendar_events ORDER BY id")]
    out = []
    for ev in rows:
        for occ in _occurrences(ev, lo, hi):
            out.append({**_row(ev), "occurrence": occ.isoformat()})
    out.sort(key=lambda x: (x["occurrence"], x["start_time"], x["title"]))
    return out


def get_event(event_id: int) -> dict | None:
    r = db.conn().execute(
        "SELECT * FROM workspace.calendar_events WHERE id = ?", (event_id,)).fetchone()
    return dict(r) if r else None


def create_event(data: dict, user: str, ip: str) -> dict:
    conn = db.conn()
    cur = conn.execute(
        """INSERT INTO workspace.calendar_events
           (title, day, start_time, end_time, place, note, repeat_rule, repeat_until)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (data["title"], data["day"], data["start_time"], data["end_time"],
         data["place"], data["note"], data["repeat_rule"], data["repeat_until"]))
    conn.commit()
    return get_event(cur.lastrowid)


def update_event(event_id: int, data: dict) -> dict | None:
    conn = db.conn()
    conn.execute(
        """UPDATE workspace.calendar_events SET title=?, day=?, start_time=?, end_time=?,
           place=?, note=?, repeat_rule=?, repeat_until=?,
           updated_at=datetime('now','localtime') WHERE id=?""",
        (data["title"], data["day"], data["start_time"], data["end_time"],
         data["place"], data["note"], data["repeat_rule"], data["repeat_until"], event_id))
    conn.commit()
    return get_event(event_id)


def delete_event(event_id: int) -> bool:
    conn = db.conn()
    cur = conn.execute("DELETE FROM workspace.calendar_events WHERE id = ?", (event_id,))
    conn.commit()
    return cur.rowcount > 0
