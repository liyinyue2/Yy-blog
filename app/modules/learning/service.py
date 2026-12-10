"""学习记录：workspace.learning_records 的纯逻辑层（S3 增量 4）。

记录口径：一条 = 某天在某主题上投入的分钟数 + 可选笔记；统计按周一起算的自然周。
"""
from __future__ import annotations

import datetime as dt

from app.core.database import db


def _today() -> str:
    return dt.date.today().isoformat()


def _week_start(day: str) -> str:
    d = dt.date.fromisoformat(day)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def list_records(limit: int = 200, topic: str = "") -> list[dict]:
    conn = db.conn()
    q = "SELECT * FROM learning_records"
    args: list = []
    if topic:
        q += " WHERE topic = ?"
        args.append(topic)
    q += " ORDER BY record_date DESC, id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(q, args).fetchall()]


def create_record(payload: dict) -> dict:
    conn = db.conn()
    now = dt.datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO learning_records (title, minutes, topic, note, record_date, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (payload["title"], int(payload["minutes"]), payload.get("topic", ""),
         payload.get("note", ""), payload.get("record_date") or _today(), now, now),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM learning_records WHERE id = ?", (cur.lastrowid,)).fetchone())


def update_record(rid: int, payload: dict) -> dict | None:
    conn = db.conn()
    row = conn.execute("SELECT * FROM learning_records WHERE id = ?", (rid,)).fetchone()
    if not row:
        return None
    fields = {k: payload[k] for k in ("title", "minutes", "topic", "note", "record_date") if k in payload}
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(
            f"UPDATE learning_records SET {sets}, updated_at = ? WHERE id = ?",
            (*fields.values(), dt.datetime.now().isoformat(timespec="seconds"), rid),
        )
        conn.commit()
    return dict(conn.execute("SELECT * FROM learning_records WHERE id = ?", (rid,)).fetchone())


def delete_record(rid: int) -> bool:
    conn = db.conn()
    cur = conn.execute("DELETE FROM learning_records WHERE id = ?", (rid,))
    conn.commit()
    return cur.rowcount > 0


def stats(days: int = 14) -> dict:
    conn = db.conn()
    rows = [dict(r) for r in conn.execute("SELECT record_date, minutes, topic FROM learning_records").fetchall()]
    total_minutes = sum(r["minutes"] for r in rows)
    today = dt.date.today()
    week_start = dt.date.fromisoformat(_week_start(today.isoformat()))
    week_minutes = sum(r["minutes"] for r in rows if r["record_date"] >= week_start.isoformat())
    active_days = len({r["record_date"] for r in rows})
    # 近 N 天每日分钟数（缺日补 0，前端直接画柱）
    series = []
    for i in range(days - 1, -1, -1):
        d = (today - dt.timedelta(days=i)).isoformat()
        series.append({"day": d, "minutes": sum(r["minutes"] for r in rows if r["record_date"] == d)})
    topics: dict[str, int] = {}
    for r in rows:
        if r["topic"]:
            topics[r["topic"]] = topics.get(r["topic"], 0) + r["minutes"]
    top_topics = [{"topic": t, "minutes": m} for t, m in sorted(topics.items(), key=lambda kv: -kv[1])[:5]]
    return {
        "count": len(rows),
        "total_minutes": total_minutes,
        "week_minutes": week_minutes,
        "active_days": active_days,
        "series": series,
        "top_topics": top_topics,
    }
