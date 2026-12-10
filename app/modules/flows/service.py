"""S3 增量7：AI 工作流编排（flows）——纯逻辑层。

多步编排 = 顺序执行 tool/note 步骤；定时触发 = ai_flow_schedules + 外部 tick
（app.main lifespan 每 60s 调 run_due_schedules）。工具步骤复用 ai executor
（注册表 + 参数校验 + 超时 + 审计），不新造执行通道。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.core.database import db
from app.modules.ai.tools import executor
from app.modules.ai.tools.registry import registry

_KINDS = ("tool", "note")
_MAX_STEPS = 20
_USER = {"id": 0, "username": "flows"}


def _now() -> datetime:
    return datetime.now()


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_steps(raw) -> list[dict]:
    try:
        items = json.loads(raw or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    return items if isinstance(items, list) else []


def validate_steps(steps) -> list[dict]:
    """步骤结构校验：tool 必须命中暴露集，note 必须非空。返回归一化列表。"""
    if not isinstance(steps, list) or not steps:
        raise ValueError("步骤不能为空")
    if len(steps) > _MAX_STEPS:
        raise ValueError(f"单流程最多 {_MAX_STEPS} 步")
    out: list[dict] = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"第 {i + 1} 步格式错误")
        kind = str(step.get("kind") or "")
        if kind not in _KINDS:
            raise ValueError(f"第 {i + 1} 步：类型必须是 tool 或 note")
        if kind == "tool":
            name = str(step.get("tool_name") or "").strip()
            if name not in registry.names():
                raise ValueError(f"第 {i + 1} 步：工具不在暴露集：{name or '(空)'}")
            args = step.get("args") or {}
            if not isinstance(args, dict):
                raise ValueError(f"第 {i + 1} 步：参数必须是对象")
            out.append({"kind": "tool", "tool_name": name, "args": args})
        else:
            note = str(step.get("note") or "").strip()
            if not note:
                raise ValueError(f"第 {i + 1} 步：备注内容不能为空")
            out.append({"kind": "note", "note": note})
    return out


def _row(r) -> dict:
    return {
        "id": r[0], "name": r[1], "stop_on_error": bool(r[2]),
        "steps": _parse_steps(r[3]), "created_at": r[4], "updated_at": r[5],
    }


_SELECT = "SELECT id, name, stop_on_error, steps_json, created_at, updated_at FROM ai_flows"


def list_flows() -> list[dict]:
    conn = db.conn()
    return [_row(r) for r in conn.execute(_SELECT + " ORDER BY id").fetchall()]


def get_flow(flow_id: int) -> dict | None:
    conn = db.conn()
    r = conn.execute(_SELECT + " WHERE id=?", (flow_id,)).fetchone()
    return _row(r) if r else None


def create_flow(name: str, steps, stop_on_error: bool = True) -> dict:
    name = str(name or "").strip()
    if not name:
        raise ValueError("流程名不能为空")
    normalized = validate_steps(steps)
    conn = db.conn()
    if conn.execute("SELECT 1 FROM ai_flows WHERE name=?", (name,)).fetchone():
        raise ValueError(f"流程名已存在：{name}")
    now = _fmt(_now())
    cur = conn.execute(
        "INSERT INTO ai_flows(name, stop_on_error, steps_json, created_at, updated_at) VALUES (?,?,?,?,?)",
        (name, int(bool(stop_on_error)), json.dumps(normalized, ensure_ascii=False), now, now))
    conn.commit()
    return get_flow(cur.lastrowid)


def update_flow(flow_id: int, name: str, steps, stop_on_error: bool) -> dict:
    if get_flow(flow_id) is None:
        raise KeyError(f"流程不存在：{flow_id}")
    name = str(name or "").strip()
    if not name:
        raise ValueError("流程名不能为空")
    normalized = validate_steps(steps)
    conn = db.conn()
    if conn.execute("SELECT 1 FROM ai_flows WHERE name=? AND id<>?", (name, flow_id)).fetchone():
        raise ValueError(f"流程名已存在：{name}")
    conn.execute(
        "UPDATE ai_flows SET name=?, stop_on_error=?, steps_json=?, updated_at=? WHERE id=?",
        (name, int(bool(stop_on_error)), json.dumps(normalized, ensure_ascii=False),
         _fmt(_now()), flow_id))
    conn.commit()
    return get_flow(flow_id)


def delete_flow(flow_id: int) -> bool:
    conn = db.conn()
    if get_flow(flow_id) is None:
        return False
    conn.execute("DELETE FROM ai_flow_schedules WHERE flow_id=?", (flow_id,))
    conn.execute("DELETE FROM ai_flow_runs WHERE flow_id=?", (flow_id,))
    conn.execute("DELETE FROM ai_flows WHERE id=?", (flow_id,))
    conn.commit()
    return True


def run_flow(flow_id: int, trigger: str = "manual") -> dict:
    """顺序执行步骤。stop_on_error 时首败即停、后续标记 skipped；否则跑完标 partial。"""
    flow = get_flow(flow_id)
    if flow is None:
        raise KeyError(f"流程不存在：{flow_id}")
    stop = flow["stop_on_error"]
    results: list[dict] = []
    halted = False
    for i, step in enumerate(flow["steps"]):
        entry = {"index": i, "kind": step["kind"], "tool_name": step.get("tool_name", ""),
                 "ok": True, "duration_ms": 0, "preview": "", "skipped": False}
        if halted:
            entry["ok"] = False
            entry["skipped"] = True
            entry["preview"] = "前序失败，已跳过"
            results.append(entry)
            continue
        if step["kind"] == "tool":
            res = executor.execute_tool(step["tool_name"], step["args"], _USER, ip="flows")
            entry["ok"] = bool(res.get("ok"))
            entry["preview"] = str(res.get("result", ""))[:200]
            entry["duration_ms"] = int(res.get("duration_ms", 0))
        else:
            entry["preview"] = step["note"][:200]
        if not entry["ok"] and stop:
            halted = True
        results.append(entry)
    failed = any(not r["ok"] and not r["skipped"] for r in results)
    status = "ok" if not failed else ("failed" if any(r["skipped"] for r in results) else "partial")
    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO ai_flow_runs(flow_id, trigger, status, detail_json, created_at) VALUES (?,?,?,?,?)",
        (flow_id, trigger, status, json.dumps(results, ensure_ascii=False), _fmt(_now())))
    conn.commit()
    return {"id": cur.lastrowid, "flow_id": flow_id, "trigger": trigger, "status": status,
            "steps": results, "created_at": _fmt(_now())}


def list_runs(flow_id: int | None = None, limit: int = 20) -> list[dict]:
    conn = db.conn()
    if flow_id is None:
        rows = conn.execute(
            "SELECT id, flow_id, trigger, status, detail_json, created_at FROM ai_flow_runs "
            "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, flow_id, trigger, status, detail_json, created_at FROM ai_flow_runs "
            "WHERE flow_id=? ORDER BY id DESC LIMIT ?", (flow_id, limit)).fetchall()
    return [{"id": r[0], "flow_id": r[1], "trigger": r[2], "status": r[3],
             "steps": _parse_steps(r[4]), "created_at": r[5]} for r in rows]


def list_schedules() -> list[dict]:
    conn = db.conn()
    rows = conn.execute(
        "SELECT s.id, s.flow_id, f.name, s.interval_minutes, s.enabled, s.next_run_at, "
        "s.last_run_at, s.last_status FROM ai_flow_schedules s JOIN ai_flows f ON f.id=s.flow_id "
        "ORDER BY s.id").fetchall()
    return [{"id": r[0], "flow_id": r[1], "name": r[2], "interval_minutes": r[3],
             "enabled": bool(r[4]), "next_run_at": r[5], "last_run_at": r[6],
             "last_status": r[7]} for r in rows]


def set_schedule(flow_id: int, interval_minutes: int, enabled: bool = True) -> dict:
    if get_flow(flow_id) is None:
        raise KeyError(f"流程不存在：{flow_id}")
    interval = int(interval_minutes)
    if interval < 1 or interval > 43200:
        raise ValueError("间隔须在 1 分钟到 30 天之间")
    conn = db.conn()
    now = _now()
    next_run = _fmt(now + timedelta(minutes=interval)) if enabled else ""
    cur = conn.execute("SELECT id FROM ai_flow_schedules WHERE flow_id=?", (flow_id,)).fetchone()
    if cur:
        conn.execute(
            "UPDATE ai_flow_schedules SET interval_minutes=?, enabled=?, next_run_at=? WHERE flow_id=?",
            (interval, int(bool(enabled)), next_run, flow_id))
    else:
        conn.execute(
            "INSERT INTO ai_flow_schedules(flow_id, interval_minutes, enabled, next_run_at, "
            "last_run_at, last_status) VALUES (?,?,?,?,?,?)",
            (flow_id, interval, int(bool(enabled)), next_run, "", ""))
    conn.commit()
    return get_schedule(flow_id)


def get_schedule(flow_id: int) -> dict | None:
    for row in list_schedules():
        if row["flow_id"] == flow_id:
            return row
    return None


def delete_schedule(flow_id: int) -> bool:
    conn = db.conn()
    cur = conn.execute("DELETE FROM ai_flow_schedules WHERE flow_id=?", (flow_id,))
    conn.commit()
    return cur.rowcount > 0


def run_due_schedules(now: datetime | None = None) -> list[dict]:
    """执行所有到期（enabled 且 next_run_at 非空且 <= now）的调度；推进 next_run_at。"""
    now = now or _now()
    now_s = _fmt(now)
    conn = db.conn()
    rows = conn.execute(
        "SELECT flow_id, interval_minutes FROM ai_flow_schedules "
        "WHERE enabled=1 AND next_run_at!='' AND next_run_at<=?", (now_s,)).fetchall()
    executed = []
    for flow_id, interval in rows:
        run = run_flow(int(flow_id), trigger="schedule")
        conn.execute(
            "UPDATE ai_flow_schedules SET next_run_at=?, last_run_at=?, last_status=? WHERE flow_id=?",
            (_fmt(now + timedelta(minutes=int(interval))), now_s, run["status"], flow_id))
        conn.commit()
        executed.append({"flow_id": flow_id, "run_id": run["id"], "status": run["status"]})
    return executed
