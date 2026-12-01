"""工具调用的持久化与两阶段确认。

状态机：
    pending ──confirm──> executing ──> done / failed
       │
       ├──cancel──> cancelled
       └──超时────> expired

防重放三层：
1. idempotency_key（会话+调用 id+工具+参数 的 sha256）唯一索引，挡重复插入；
2. confirm 用 `UPDATE ... WHERE id=? AND status='pending'` 原子抢锁，rowcount 判胜者；
3. 已完成/已取消的动作再次确认直接返回当前状态，不重复执行。
"""
import hashlib
import json
import sqlite3
from datetime import datetime

from app.core.audit import audit_log
from app.core.config import settings
from app.core.database import db
from app.modules.ai.tools.executor import execute_tool
from app.modules.ai.tools.registry import registry

MAX_PREVIEW = 400
PRIORITY_LABEL = {0: "普通", 1: "重要", 2: "紧急"}
TOOL_LABEL = {
    "create_project": "创建项目",
    "create_todo": "创建待办",
    "create_project_with_todos": "创建项目并生成待办",
    "create_learning_plan": "创建学习计划",
    "update_todo": "修改待办",
    "create_note": "创建笔记",
    "log_pomodoro": "记录专注",
    "batch_write": "批量写入",
}


class ActionError(Exception):
    """动作不可用（不存在 / 已过期 / 已取消）。status 供路由映射 HTTP 码。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _idem_key(conversation_id: int, call_id: str, tool_name: str, args: dict) -> str:
    raw = f"{conversation_id}|{call_id}|{tool_name}|" \
          f"{json.dumps(args, sort_keys=True, ensure_ascii=False)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _is_expired(created_at: str) -> bool:
    try:
        made = datetime.fromisoformat(created_at)
    except (TypeError, ValueError):
        return True
    return (datetime.now() - made).total_seconds() > settings.AGENT_ACTION_TTL


# ---------- 写入记录 ----------

def create_pending(conversation_id: int, call_id: str, tool_name: str,
                   args: dict, user: dict) -> dict:
    """登记一条待确认动作；同键重复调用返回已有记录（幂等）。"""
    conn = db.conn()
    key = _idem_key(conversation_id, call_id, tool_name, args)
    try:
        cur = conn.execute(
            """INSERT INTO ai_tool_calls
               (conversation_id, tool_call_id, tool_name, args_json, status,
                requires_confirmation, idempotency_key, user_id)
               VALUES (?,?,?,?, 'pending', 1, ?, ?)""",
            (conversation_id, call_id, tool_name,
             json.dumps(args, ensure_ascii=False), key, user.get("id")))
        conn.commit()
        return {"id": cur.lastrowid, "status": "pending", "reused": False}
    except sqlite3.IntegrityError:
        row = conn.execute("SELECT id, status FROM ai_tool_calls WHERE idempotency_key = ?",
                           (key,)).fetchone()
        return {"id": row["id"], "status": row["status"], "reused": True}


def _result_text(result: dict | str) -> str:
    """工具结果统一成字符串：预览字段与完整字段同源，避免两处口径漂移。"""
    if isinstance(result, str):
        return result
    text = result.get("result", "") if isinstance(result, dict) else ""
    return text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)


def _full_of(row) -> str:
    """兼容迁移前的行：没有 result_full 时退回预览，绝不返回 None。"""
    keys = row.keys() if hasattr(row, "keys") else ()
    if "result_full" in keys and row["result_full"]:
        return row["result_full"]
    return row["result_json"] or ""


def record_read(conversation_id: int, call_id: str, tool_name: str, args: dict,
                result: dict, user: dict) -> None:
    """只读工具也留痕（便于执行轨迹与审计），失败不影响主流程。

    result_json 只存预览，result_full 存完整返回；列表查询不取后者，
    审计需要原文时走单条查询（actions.get / GET .../actions/{id}）。
    """
    conn = db.conn()
    try:
        full = _result_text(result)
        conn.execute(
            """INSERT OR IGNORE INTO ai_tool_calls
               (conversation_id, tool_call_id, tool_name, args_json, result_json, result_full,
                status, requires_confirmation, idempotency_key, duration_ms, user_id, executed_at)
               VALUES (?,?,?,?,?,?,?, 0, ?, ?, ?, datetime('now','localtime'))""",
            (conversation_id, call_id, tool_name,
             json.dumps(args, ensure_ascii=False), full[:MAX_PREVIEW], full,
             "done" if result["ok"] else "failed",
             _idem_key(conversation_id, call_id, tool_name, args),
             result["duration_ms"], user.get("id")))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()   # 不留未提交事务，避免线程本地连接长期持有写锁


def preview_ops(tool_name: str, args: dict | None) -> list[dict]:
    """前端确认卡用的结构化预览，只含已生成字段，不含敏感信息。"""
    args = args or {}
    ops: list[dict] = []
    if tool_name == "batch_write":
        for item in args.get("ops") or []:
            ops.extend(preview_ops(item.get("tool") or "", item.get("args") or {}))
        return ops
    if tool_name == "create_project_with_todos":
        ops.append(_project_op(args))
        for todo in args.get("todos") or []:
            ops.append(_todo_op(todo if isinstance(todo, dict) else {}))
        return ops
    if tool_name == "create_learning_plan":
        ops.append({"type": "create_project", "label": "创建项目",
                    "name": args.get("plan_name") or ""})
        if args.get("goal"):
            ops.append({"type": "plan_goal", "label": "学习目标",
                        "name": args["goal"]})
        if args.get("total_days"):
            ops.append({"type": "plan_meta", "label": "总周期",
                        "name": f"{args['total_days']} 天"})
        for phase in args.get("phases") or []:
            if not isinstance(phase, dict):
                continue
            ops.append({"type": "plan_phase", "label": "阶段",
                        "name": phase.get("name") or "",
                        "days": phase.get("days") or "",
                        "objective": phase.get("objective") or "",
                        "deliverable": phase.get("deliverable") or ""})
            for t in phase.get("tasks") or []:
                if not isinstance(t, dict):
                    continue
                ops.append(_todo_op(t))
        return ops
    if tool_name == "create_project":
        return [_project_op(args)]
    if tool_name == "create_todo":
        return [_todo_op(args)]
    if tool_name == "update_todo":
        return [{"type": "update_todo", "label": TOOL_LABEL["update_todo"],
                 "id": args.get("id"), "content": args.get("content"),
                 "due": args.get("due"), "priority": args.get("priority"),
                 "priority_label": PRIORITY_LABEL.get(args.get("priority"), None),
                 "done": args.get("done")}]
    if tool_name == "create_note":
        return [{"type": "create_note", "label": TOOL_LABEL["create_note"],
                 "title": args.get("title") or "(无标题)"}]
    if tool_name == "log_pomodoro":
        return [{"type": "log_pomodoro", "label": TOOL_LABEL["log_pomodoro"],
                 "minutes": args.get("minutes"), "title": args.get("label")}]
    return [{"type": tool_name, "label": TOOL_LABEL.get(tool_name, tool_name)}]


def _project_op(args: dict) -> dict:
    item = {"type": "create_project", "label": "创建项目", "name": args.get("name") or ""}
    if args.get("summary"):
        item["summary"] = args["summary"]
    if args.get("status"):
        item["status"] = args["status"]
    return item


def write_summary(tool_name: str, args: dict | None) -> dict:
    """统计口径：只有真正落库的业务对象才算"写入"。

    projects / todos  创建的业务实体（各计 1 行）
    phases            计划阶段，仅作分组展示，**不计入写入**
    others            更新/笔记/专注等非新建变更
    writes            projects + todos + others（阶段与目标/周期不算）
    """
    args = args or {}
    projects = todos = phases = others = 0

    if tool_name == "create_learning_plan":
        projects = 1
        for phase in args.get("phases") or []:
            if not isinstance(phase, dict):
                continue
            phases += 1
            todos += sum(1 for t in phase.get("tasks") or [] if isinstance(t, dict))
    elif tool_name == "create_project_with_todos":
        projects = 1
        todos = sum(1 for t in args.get("todos") or [] if isinstance(t, dict))
    elif tool_name == "create_project":
        projects = 1
    elif tool_name == "create_todo":
        todos = 1
    elif tool_name in ("update_todo", "create_note", "log_pomodoro"):
        others = 1
    elif tool_name == "batch_write":
        for item in args.get("ops") or []:
            if not isinstance(item, dict):
                continue
            sub = write_summary(item.get("tool") or "", item.get("args") or {})
            projects += sub["projects"]
            todos += sub["todos"]
            phases += sub["phases"]
            others += sub["others"]

    return {"projects": projects, "todos": todos, "phases": phases,
            "others": others, "writes": projects + todos + others}


def _todo_op(args: dict) -> dict:
    title = (args.get("content") or args.get("title") or "").strip()
    item = {"type": "create_todo", "label": "创建待办", "title": title}
    if args.get("due"):
        item["due"] = args["due"]
    if args.get("priority") is not None:
        item["priority"] = args["priority"]
        item["priority_label"] = PRIORITY_LABEL.get(int(args["priority"]), str(args["priority"]))
    if args.get("project_id"):
        item["project_id"] = args["project_id"]
    return item


def serialize(row, *, include_full: bool = False) -> dict:
    """审计记录转输出。默认只带预览；单条查询显式 include_full 才带完整结果。"""
    try:
        args = json.loads(row["args_json"] or "{}")
    except ValueError:
        args = {}
    status = row["status"]
    expired = False
    if status == "pending" and _is_expired(row["created_at"]):
        status = "expired"
        expired = True
    remaining = 0
    if status == "pending":
        try:
            made = datetime.fromisoformat(row["created_at"])
            remaining = max(0, int(settings.AGENT_ACTION_TTL - (datetime.now() - made).total_seconds()))
        except (TypeError, ValueError):
            remaining = 0
    item = {
        "id": row["id"],
        "tool": row["tool_name"],
        "args": args,
        "ops": preview_ops(row["tool_name"], args),
        "summary": write_summary(row["tool_name"], args),
        "status": status,
        "expired": expired or status == "expired",
        "message": "",
        "result": row["result_json"] or "",
        "created_at": row["created_at"],
        "expires_in": remaining,
        "requires_confirmation": bool(row["requires_confirmation"]),
        "duration_ms": row["duration_ms"] or 0,
    }
    if include_full:
        item["result_full"] = _full_of(row)
    return item


def get(action_id: int) -> dict:
    """单条查询：附 result_full，供审计/排障取回未被预览截断的原始结果。"""
    row = db.conn().execute("SELECT * FROM ai_tool_calls WHERE id = ?", (action_id,)).fetchone()
    if row is None:
        raise ActionError("动作不存在", 404)
    item = serialize(row, include_full=True)
    if item["status"] == "expired" and row["status"] == "pending":
        db.conn().execute(
            "UPDATE ai_tool_calls SET status='expired' WHERE id=? AND status='pending'",
            (action_id,))
        db.conn().commit()
    return item


# ---------- 确认 / 取消 ----------

def confirm(action_id: int, user: dict, ip: str = "-") -> dict:
    conn = db.conn()
    row = conn.execute("SELECT * FROM ai_tool_calls WHERE id = ?", (action_id,)).fetchone()
    if row is None:
        raise ActionError("动作不存在", 404)

    if row["status"] in ("done", "failed"):
        return {"ok": row["status"] == "done", "status": row["status"],
                "duplicate": True, "result": _full_of(row),
                "message": "该动作已执行，无需重复确认"}
    if row["status"] == "cancelled":
        raise ActionError("动作已取消", 410)
    if row["status"] == "expired" or _is_expired(row["created_at"]):
        conn.execute("UPDATE ai_tool_calls SET status='expired' WHERE id=? AND status='pending'",
                     (action_id,))
        conn.commit()
        raise ActionError("动作已过期，请重新发起", 410)

    # 原子抢锁：并发确认只有一个能成功
    cur = conn.execute(
        "UPDATE ai_tool_calls SET status='executing' WHERE id=? AND status='pending'",
        (action_id,))
    conn.commit()
    if cur.rowcount != 1:
        again = conn.execute("SELECT status, result_json, result_full FROM ai_tool_calls WHERE id=?",
                             (action_id,)).fetchone()
        return {"ok": again["status"] == "done", "status": again["status"],
                "duplicate": True, "result": _full_of(again),
                "message": "该动作正在执行或已处理"}

    tool_name = row["tool_name"]
    try:
        args = json.loads(row["args_json"] or "{}")
    except ValueError:
        args = {}

    if tool_name == "batch_write":
        result = _run_batch(args, user, ip)
    else:
        spec = registry.get(tool_name)
        if spec is None:
            conn.execute("UPDATE ai_tool_calls SET status='failed', error=?,"
                         " executed_at=datetime('now','localtime') WHERE id=?",
                         ("工具已下线", action_id))
            conn.commit()
            raise ActionError("工具已下线，无法执行", 400)
        result = execute_tool(tool_name, args, user, ip)

    status = "done" if result["ok"] else "failed"
    full = _result_text(result)
    conn.execute(
        """UPDATE ai_tool_calls
           SET status=?, result_json=?, result_full=?, duration_ms=?, error=?,
               executed_at=datetime('now','localtime')
           WHERE id=?""",
        (status, full[:MAX_PREVIEW], full, result["duration_ms"],
         "" if result["ok"] else full[:300], action_id))
    conn.commit()
    audit_log("ai-tool-confirm", f"{tool_name} id={action_id} ok={result['ok']}",
              ip, user=user.get("username", "-"))
    return {"ok": result["ok"], "status": status, "duplicate": False,
            "result": result["result"], "truncated": result.get("truncated", False)}


def _run_batch(args: dict, user: dict, ip: str) -> dict:
    """按顺序执行一组已校验的写操作；部分失败会写入结果，不再继续后续项。"""
    ops = args.get("ops") or []
    parts = []
    all_ok = True
    duration = 0
    for item in ops:
        name = item.get("tool") or ""
        one = execute_tool(name, item.get("args") or {}, user, ip)
        duration += one.get("duration_ms") or 0
        parts.append({"tool": name, "ok": one["ok"], "result": one["result"]})
        if not one["ok"]:
            all_ok = False
            break
    text = json.dumps({"ops": parts, "ok": all_ok}, ensure_ascii=False)
    return {"ok": all_ok, "result": text, "truncated": False, "duration_ms": duration}


def cancel(action_id: int, user: dict, ip: str = "-") -> dict:
    conn = db.conn()
    row = conn.execute("SELECT status, tool_name FROM ai_tool_calls WHERE id = ?",
                       (action_id,)).fetchone()
    if row is None:
        raise ActionError("动作不存在", 404)
    if row["status"] != "pending":
        raise ActionError(f"动作当前状态为 {row['status']}，无法取消", 409)
    conn.execute("UPDATE ai_tool_calls SET status='cancelled',"
                 " executed_at=datetime('now','localtime') WHERE id=? AND status='pending'",
                 (action_id,))
    conn.commit()
    audit_log("ai-tool-cancel", f"{row['tool_name']} id={action_id}",
              ip, user=user.get("username", "-"))
    return {"ok": True, "status": "cancelled"}


# ---------- 轨迹 ----------

def list_calls(conversation_id: int, limit: int = 50) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    rows = db.conn().execute(
        """SELECT id, tool_name, args_json, result_json, status, requires_confirmation,
                  duration_ms, created_at, executed_at
           FROM ai_tool_calls WHERE conversation_id = ? ORDER BY id DESC LIMIT ?""",
        (conversation_id, limit)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["args"] = item.pop("args_json")
        item["preview"] = (item.pop("result_json") or "")[:MAX_PREVIEW]
        out.append(item)
    return out
