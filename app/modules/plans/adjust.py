"""计划调整提案与应用（P2.5 起，P2.6 补强为七态状态机 + 部分成功 + 过期）。

两段式，绝不"AI 说完就改库"：

1. `build_proposal()` 只往 `workspace.plan_adjustments` 写一条 `status='proposed'` 草稿，
   业务表（todos / plan_phases）零变更；
2. `apply_proposal()` 才执行变更，逐条校验 `before` 是否仍等于库中当前值。

P2.6 的两处模型变更（相对 P2.5）：

- **七态状态机**：`proposed → accepted → executing → succeeded / partial / failed`，
  旁支 `rejected`（用户拒绝）、`expired`（超过 TTL 未处理）。
  `accepted` 与 `executing` 是落库的中间态，不是内存里的临时变量——出事后能看出
  提案究竟是"没开始"还是"执行到一半崩了"。
- **部分成功**：逐条执行、逐条记录，单条失败不再拖累其他条目。
  P2.5 的"整笔回滚"已废弃：一次提案动 8 条任务，其中 1 条被用户改过就全部作废，
  用户体验上是纯损失。现在改为记下失败原因，状态置 `partial`，由 `retry()` 只重跑失败项。

业务表字段没有任何新增（表结构由 `migrate_v2.py` 固定）：执行结果写 `payload_json._run`，
过期用 `created_at + TTL` 现算，故不需要迁移。

状态迁移表（唯一合法来源见 `TRANSITIONS`，其余一律拒绝）：

```
proposed ──apply──> accepted ──> executing ──┬──> succeeded
   │                                          ├──> partial ──retry──> executing
   ├──reject──> rejected                      └──> failed  ──retry──> executing
   └──ttl──> expired
```

`applied` 是 P2.5 的历史值，仅作**只读兼容**：读到它时按 `succeeded` 看待，
但新代码不会再写入该值（老库里已有的行不必回填）。
"""
import json
import os
from datetime import date, datetime, timedelta

from app.core.audit import audit_log
from app.core.database import db
from app.modules.plans import analysis

ADJUST_KINDS = ("reschedule", "split", "rebalance", "reprioritize")
KIND_LABELS = {
    "reschedule": "顺延",
    "split": "拆分",
    "rebalance": "重排日期",
    "reprioritize": "调整优先级",
}

MAX_SHIFT_DAYS = 30      # 一次最多后移 30 天，防止把计划推到不可信的远期
MAX_ITEMS = 60           # 单个提案最多改动的条目数，超出则只处理最紧急的
DEFAULT_TTL_HOURS = 24   # 提案草稿的有效期，超时由读取路径惰性置 expired

STATUS_PROPOSED = "proposed"
STATUS_ACCEPTED = "accepted"
STATUS_EXECUTING = "executing"
STATUS_SUCCEEDED = "succeeded"
STATUS_PARTIAL = "partial"
STATUS_FAILED = "failed"
STATUS_REJECTED = "rejected"
STATUS_EXPIRED = "expired"

# 终态：不再接受任何流转（retry 例外，见 TRANSITIONS['partial'] / ['failed']）
TRANSITIONS: dict[str, set[str]] = {
    STATUS_PROPOSED: {STATUS_ACCEPTED, STATUS_REJECTED, STATUS_EXPIRED},
    STATUS_ACCEPTED: {STATUS_EXECUTING, STATUS_FAILED},
    STATUS_EXECUTING: {STATUS_SUCCEEDED, STATUS_PARTIAL, STATUS_FAILED},
    STATUS_PARTIAL: {STATUS_EXECUTING},
    STATUS_FAILED: {STATUS_EXECUTING},
    STATUS_SUCCEEDED: set(),
    STATUS_REJECTED: set(),
    STATUS_EXPIRED: set(),
    "applied": set(),        # P2.5 历史值，只读兼容
}
OPEN_STATUSES = (STATUS_PROPOSED,)
APPLYABLE_STATUSES = (STATUS_PROPOSED,)
RETRYABLE_STATUSES = (STATUS_PARTIAL, STATUS_FAILED)


# ---------------- 时间与 TTL ----------------

def _now() -> datetime:
    return datetime.now()


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def ttl_hours() -> int:
    """提案有效期（小时）。常量优先，允许用环境变量临时调（不改 .env）。"""
    try:
        value = int(os.environ.get("PLAN_ADJUST_TTL_HOURS", "") or DEFAULT_TTL_HOURS)
    except (TypeError, ValueError):
        value = DEFAULT_TTL_HOURS
    return max(1, min(720, value))


def expires_at(row) -> datetime | None:
    created = _parse_ts(row["created_at"])
    if created is None:
        return None
    return created + timedelta(hours=ttl_hours())


def _is_expired(row) -> bool:
    """只对 proposed 判断；已经在执行/终态的提案不因 TTL 失效。"""
    if row["status"] != STATUS_PROPOSED:
        return False
    limit = expires_at(row)
    return limit is not None and _now() >= limit


# ---------------- 状态流转 ----------------

def _read_status(conn, adjustment_id: int) -> str:
    row = conn.execute("SELECT status FROM workspace.plan_adjustments WHERE id = ?",
                       (int(adjustment_id),)).fetchone()
    if row is None:
        raise ValueError(f"提案 {adjustment_id} 不存在")
    return row["status"]


def _transition(conn, adjustment_id: int, expects: tuple[str, ...], new: str,
                *, mark_applied: bool = False) -> None:
    """带来源校验的状态流转。来源不符或状态表不允许 → ValueError。

    用 `WHERE status = <当前值>` 做乐观锁：两个并发 apply 只有一个能推进状态，
    另一个拿到 rowcount=0 后报错，不会重复改业务数据。
    """
    current = _read_status(conn, adjustment_id)
    if current not in expects:
        raise ValueError(
            f"非法状态流转：{current} → {new}（该操作只接受 "
            f"{'/'.join(expects)}，当前为 {current}）")
    if new not in TRANSITIONS.get(current, set()):
        raise ValueError(f"非法状态流转：{current} → {new}（状态机不允许）")
    sets = "status = ?"
    params: list = [new]
    if mark_applied:
        sets += ", applied_at = datetime('now','localtime')"
    cur = conn.execute(
        f"UPDATE workspace.plan_adjustments SET {sets} WHERE id = ? AND status = ?",
        params + [int(adjustment_id), current])
    if cur.rowcount == 0:
        raise ValueError(f"非法状态流转：{current} → {new}（记录已被并发修改）")


def _expire_if_due(conn, row) -> bool:
    """惰性过期：读取/应用时发现超时才置 expired，不起后台扫描任务。"""
    if not _is_expired(row):
        return False
    try:
        _transition(conn, row["id"], (STATUS_PROPOSED,), STATUS_EXPIRED)
        conn.commit()
    except ValueError:
        return False
    return True


# ---------------- 提案生成：公共 ----------

def _parse(day: str) -> date | None:
    try:
        return date.fromisoformat((day or "").strip())
    except (TypeError, ValueError):
        return None


def _shift(day: str, days: int, floor: date | None = None) -> str:
    """把日期后移 days 天；floor 用于保证顺延后不早于某个基准日。"""
    base = _parse(day)
    if base is None:
        return ""
    moved = base + timedelta(days=int(days))
    if floor is not None and moved < floor:
        moved = floor
    return moved.isoformat()


def _reason_text(analysis_data: dict, drift: int) -> str:
    parts = []
    for g in analysis_data.get("gaps") or []:
        ev = g.get("evidence") or {}
        if g["kind"] == "task_overdue":
            parts.append(f"{ev.get('count')} 项任务逾期（最久 {ev.get('max_days')} 天）")
        elif g["kind"] == "phase_stalled":
            parts.append(f"阶段「{ev.get('phase_name') or ev.get('phase_id')}」"
                         f"已超期 {ev.get('stall_days')} 天")
        elif g["kind"] == "plan_lagging":
            parts.append(f"时间进度领先完成率 {ev.get('lag_points')} 个百分点")
        elif g["kind"] == "next_phase_soon":
            parts.append(f"下一阶段 {ev.get('days_to_start')} 天后开始")
        elif g["kind"] == "high_priority_backlog":
            parts.append(f"{ev.get('count')} 项重要/紧急任务积压")
    head = "；".join(parts[:4]) or "计划存在偏差"
    return f"{head}。建议整体顺延 {drift} 天。"


def _open_tasks(project_id: int) -> list[dict]:
    return [t for t in analysis.list_tasks(int(project_id)) if not t["done"]]


def _save(conn, project_id: int, kind: str, title: str, reason: str,
          payload: dict, diff: dict) -> int:
    payload = dict(payload)
    payload.setdefault("kind_params", {})
    payload["ttl_hours"] = ttl_hours()
    cur = conn.execute(
        "INSERT INTO workspace.plan_adjustments"
        " (project_id, kind, title, reason, payload_json, diff_json, status, created_at)"
        " VALUES (?,?,?,?,?,?, 'proposed', datetime('now','localtime'))",
        (int(project_id), kind, title, reason,
         json.dumps(payload, ensure_ascii=False),
         json.dumps(diff, ensure_ascii=False)))
    return int(cur.lastrowid)


def _proposal_out(conn, project_id: int, adjustment_id: int, kind: str,
                  title: str, reason: str, diff: dict, params: dict) -> dict:
    row = conn.execute("SELECT created_at FROM workspace.plan_adjustments WHERE id = ?",
                       (adjustment_id,)).fetchone()
    limit = (expires_at(row) or _now()).isoformat(timespec="seconds")
    return {
        "adjustment_id": adjustment_id, "status": STATUS_PROPOSED, "kind": kind,
        "kind_label": KIND_LABELS.get(kind, kind),
        "title": title, "reason": reason, "diff": diff,
        "params": params, "expires_at": limit,
        "requires_confirmation": True,
        "confirm_hint": f"调用 POST /api/space/plans/{project_id}/adjustments/"
                        f"{adjustment_id}/apply 才会真正修改数据；"
                        f"提案在 {limit} 后自动过期",
    }


# ---------------- 提案生成：四种 kind ----------------

def _propose_reschedule(project_id: int, data: dict, shift_days: int) -> tuple:
    if not data["gaps"]:
        # 无差异不产出空提案：避免"确认了个寂寞"
        raise ValueError("当前计划与预期一致，没有需要调整的差异")

    drift = int(shift_days or 0) or analysis.drift_days(data)
    drift = max(1, min(MAX_SHIFT_DAYS, drift))
    today = date.today()
    floor = today + timedelta(days=1)     # 顺延后至少排到明天，否则等于没改

    todo_items: list[dict] = []
    for t in analysis.list_tasks(int(project_id)):
        if t["done"] or not t["due"] or t["overdue_days"] <= 0:
            continue
        after = _shift(t["due"], drift, floor)
        if not after or after == t["due"]:
            continue
        todo_items.append({
            "id": t["id"], "title": t["title"], "phase": t["phase_name"],
            "action": "reschedule",
            "before": {"due": t["due"]}, "after": {"due": after},
            "overdue_days": t["overdue_days"],
        })
        if len(todo_items) >= MAX_ITEMS:
            break

    phase_items: list[dict] = []
    for ph in data["phases"]:
        if ph["status"] == "done" or not ph["end_date"] or ph["todo"] == 0:
            continue
        end = _parse(ph["end_date"])
        if end is None or end >= today:
            continue
        after = _shift(ph["end_date"], drift, floor)
        if not after or after == ph["end_date"]:
            continue
        phase_items.append({
            "id": ph["phase_id"], "name": ph["name"], "action": "reschedule",
            "before": {"end_date": ph["end_date"]}, "after": {"end_date": after},
        })

    if not todo_items and not phase_items:
        raise ValueError("没有可顺延的逾期任务或超期阶段（可能已全部处理）")

    diff = {
        "todos": todo_items,
        "phases": phase_items,
        "summary": {"shift_days": drift, "todos": len(todo_items),
                    "phases": len(phase_items)},
    }
    title = f"顺延 {drift} 天：{len(todo_items)} 条任务" + (
        f"、{len(phase_items)} 个阶段" if phase_items else "")
    payload = {"shift_days": drift, "kind_params": {"shift_days": drift},
               "gap_kinds": [g["kind"] for g in data["gaps"]]}
    return title, _reason_text(data, drift), diff, payload


def _split_count(title: str) -> int:
    """短标题拆 2 条、长标题拆 3 条——拆太细会产生"打开电脑"这种碎任务。"""
    return 3 if len(title or "") >= 10 else 2


def _propose_split(project_id: int, data: dict, task_id: int) -> tuple:
    tasks = _open_tasks(project_id)
    if not tasks:
        raise ValueError("没有未完成的任务可拆分")
    if task_id:
        target = next((t for t in tasks if int(t["id"]) == int(task_id)), None)
        if target is None:
            raise ValueError(f"任务 {task_id} 不存在、已完成或不属于项目 {project_id}")
    else:
        # 自动选：逾期最久的优先，其次截止日最早的
        target = sorted(tasks, key=lambda t: (-int(t["overdue_days"] or 0),
                                              t["due"] or "9999-12-31", t["id"]))[0]

    today = date.today()
    n = _split_count(target["title"])
    base = _parse(target["due"]) if target["due"] else None
    horizon = base if (base and base > today) else (today + timedelta(days=n))
    span = max(n, (horizon - today).days)
    children = []
    for i in range(n):
        offset = max(1, int(round(span * (i + 1) / n)))
        due = (today + timedelta(days=offset)).isoformat()
        children.append({
            "title": f"{target['title']}（{i + 1}/{n}）",
            "due": due,
            "priority": int(target["priority"] or 0),
        })

    item = {
        "id": target["id"], "title": target["title"], "phase": target["phase_name"],
        "action": "split",
        "before": {"content": target["content"], "due": target["due"]},
        "after": {"children": children, "count": len(children)},
    }
    diff = {
        "todos": [item], "phases": [],
        "summary": {"split": 1, "children": len(children), "todos": 1, "phases": 0},
    }
    late = int(target["overdue_days"] or 0)
    late_text = f"，已逾期 {late} 天" if late else ""
    title = f"拆分任务「{target['title'][:16]}」为 {n} 条"
    reason = (f"任务「{target['title']}」截止 {target['due'] or '未设定'}{late_text}。"
              f"建议拆成 {n} 条粒度更小的子任务，按 {children[0]['due']} ~ "
              f"{children[-1]['due']} 依次推进。原任务将被删除，改为这 {n} 条。")
    payload = {"kind_params": {"task_id": target["id"], "children": len(children)},
               "gap_kinds": [g["kind"] for g in data.get("gaps") or []]}
    return title, reason, diff, payload


def _propose_rebalance(project_id: int, data: dict) -> tuple:
    plan = data.get("plan") or {}
    end = _parse(plan.get("end_date") or "")
    if end is None:
        raise ValueError("计划缺少结束日期，无法按剩余时间重排")
    today = date.today()
    if end < today:
        raise ValueError(f"计划已于 {end.isoformat()} 结束，无法按剩余时间重排")
    tasks = _open_tasks(project_id)
    if len(tasks) < 2:
        raise ValueError("未完成任务少于 2 条，无需重排")

    tasks.sort(key=lambda t: (t["due"] or "9999-12-31", -int(t["priority"] or 0), t["id"]))
    last = (end - today).days          # 最晚只能排到计划结束日当天
    span = (end - today).days + 1
    n = len(tasks)
    items: list[dict] = []
    for i, t in enumerate(tasks):
        if last <= 0:
            offset = 0
        else:
            offset = max(1, min(last, int(round(last * (i + 1) / n))))
        after = (today + timedelta(days=offset)).isoformat()
        if after == (t["due"] or ""):
            continue
        items.append({
            "id": t["id"], "title": t["title"], "phase": t["phase_name"],
            "action": "rebalance",
            "before": {"due": t["due"]}, "after": {"due": after},
        })
        if len(items) >= MAX_ITEMS:
            break

    if not items:
        raise ValueError("当前截止日分配已符合剩余时间，无需重排")

    diff = {"todos": items, "phases": [],
            "summary": {"rebalanced": len(items), "remaining_days": span,
                        "todos": len(items), "phases": 0}}
    title = f"重排 {len(items)}/{n} 条任务到剩余 {span} 天"
    reason = (f"计划剩余 {span} 天（{today.isoformat()} ~ {end.isoformat()}），"
              f"尚有 {n} 条任务未完成。按剩余时间均匀铺开，最晚不超过计划结束日 {end.isoformat()}；"
              f"任务总数不变。")
    payload = {"kind_params": {"remaining_days": span, "open_tasks": n},
               "gap_kinds": [g["kind"] for g in data.get("gaps") or []]}
    return title, reason, diff, payload


def _propose_reprioritize(project_id: int, data: dict) -> tuple:
    tasks = _open_tasks(project_id)
    if len(tasks) < 2:
        raise ValueError("未完成任务少于 2 条，无需调整优先级")

    tasks.sort(key=lambda t: (t["due"] or "9999-12-31", t["id"]))
    n = len(tasks)
    high_edge = max(1, round(n / 3))
    mid_edge = max(high_edge, round(n * 2 / 3))
    items: list[dict] = []
    for i, t in enumerate(tasks):
        want = 2 if i < high_edge else (1 if i < mid_edge else 0)
        if int(t["priority"] or 0) == want:
            continue
        items.append({
            "id": t["id"], "title": t["title"], "phase": t["phase_name"],
            "action": "reprioritize",
            "before": {"priority": int(t["priority"] or 0)},
            "after": {"priority": want},
        })
        if len(items) >= MAX_ITEMS:
            break

    if not items:
        raise ValueError("当前优先级顺序已符合截止顺序，无需调整")

    diff = {"todos": items, "phases": [],
            "summary": {"reprioritized": len(items), "todos": len(items), "phases": 0}}
    title = f"调整 {len(items)} 条任务的优先级"
    reason = (f"按截止日先后重排 {n} 条未完成任务的重要性：最近到期的标为「紧急」，"
              f"其次「重要」，其余「普通」。只改优先级，不改任何日期。")
    payload = {"kind_params": {"open_tasks": n}, "gap_kinds": []}
    return title, reason, diff, payload


def build_proposal(project_id: int, kind: str = "reschedule",
                   shift_days: int = 0, task_id: int = 0) -> dict:
    """生成调整提案（只写草稿）。返回 {adjustment_id, diff, summary, expires_at}。"""
    if kind not in ADJUST_KINDS:
        raise ValueError(f"暂不支持 kind={kind}，可选：{'/'.join(ADJUST_KINDS)}")

    data = analysis.analyze_gaps(int(project_id))
    if data is None:
        raise ValueError(f"项目 {project_id} 没有分阶段计划")

    if kind == "reschedule":
        title, reason, diff, payload = _propose_reschedule(project_id, data, shift_days)
    elif kind == "split":
        title, reason, diff, payload = _propose_split(project_id, data, task_id)
    elif kind == "rebalance":
        title, reason, diff, payload = _propose_rebalance(project_id, data)
    else:
        title, reason, diff, payload = _propose_reprioritize(project_id, data)

    conn = db.conn()
    adjustment_id = _save(conn, project_id, kind, title, reason, payload, diff)
    conn.commit()
    audit_log("plan-adjust-propose",
              f"project={project_id} adj={adjustment_id} kind={kind} "
              f"items={len(diff.get('todos') or []) + len(diff.get('phases') or [])}")
    return _proposal_out(conn, project_id, adjustment_id, kind, title, reason, diff, payload)


# ---------------- 逐条执行 ----------------

def _todo_reschedule(conn, project_id: int, item: dict) -> dict:
    cur = conn.execute(
        "SELECT due, done FROM workspace.todos WHERE id = ? AND project_id = ?",
        (item["id"], int(project_id))).fetchone()
    if cur is None:
        raise ValueError("任务已不存在")
    if cur["done"]:
        raise ValueError("任务已完成，无需调整")
    if (cur["due"] or "") != (item["before"].get("due") or ""):
        raise ValueError(f"截止日已被改为 {cur['due'] or '空'}")
    conn.execute("UPDATE workspace.todos SET due = ? WHERE id = ?",
                 (item["after"]["due"], item["id"]))
    return {"due": item["after"]["due"]}


def _todo_split(conn, project_id: int, item: dict) -> dict:
    cur = conn.execute(
        "SELECT content, due, done, phase_id, priority FROM workspace.todos"
        " WHERE id = ? AND project_id = ?", (item["id"], int(project_id))).fetchone()
    if cur is None:
        raise ValueError("任务已不存在")
    if cur["done"]:
        raise ValueError("任务已完成，无需拆分")
    if (cur["content"] or "") != (item["before"].get("content") or ""):
        raise ValueError("任务内容已被修改，请重新生成提案")
    if (cur["due"] or "") != (item["before"].get("due") or ""):
        raise ValueError(f"截止日已被改为 {cur['due'] or '空'}")

    children = item["after"].get("children") or []
    if not children:
        raise ValueError("提案未包含子任务")
    stamp = _ts(_now())[:19]
    new_ids: list[int] = []
    for child in children:
        ins = conn.execute(
            "INSERT INTO workspace.todos"
            " (content, done, created_at, due, priority, project_id, phase_id)"
            " VALUES (?, 0, ?, ?, ?, ?, ?)",
            (str(child["title"])[:500], stamp, child.get("due") or "",
             int(child.get("priority") or 0), int(project_id), int(cur["phase_id"] or 0)))
        new_ids.append(int(ins.lastrowid))
    # 拆分是"替换"语义：原任务被这些子任务取代，否则任务数凭空翻倍
    conn.execute("DELETE FROM workspace.todos WHERE id = ?", (item["id"],))
    return {"children": new_ids, "count": len(new_ids), "removed": item["id"]}


def _todo_rebalance(conn, project_id: int, item: dict) -> dict:
    return _todo_reschedule(conn, project_id, item)


def _todo_reprioritize(conn, project_id: int, item: dict) -> dict:
    cur = conn.execute(
        "SELECT priority, done FROM workspace.todos WHERE id = ? AND project_id = ?",
        (item["id"], int(project_id))).fetchone()
    if cur is None:
        raise ValueError("任务已不存在")
    if cur["done"]:
        raise ValueError("任务已完成，无需调整")
    if int(cur["priority"] or 0) != int(item["before"].get("priority") or 0):
        raise ValueError(f"优先级已被改为 {cur['priority']}")
    conn.execute("UPDATE workspace.todos SET priority = ? WHERE id = ?",
                 (int(item["after"]["priority"]), item["id"]))
    return {"priority": int(item["after"]["priority"])}


def _phase_reschedule(conn, project_id: int, item: dict) -> dict:
    cur = conn.execute(
        "SELECT end_date FROM workspace.plan_phases WHERE id = ? AND project_id = ?",
        (item["id"], int(project_id))).fetchone()
    if cur is None:
        raise ValueError("阶段已不存在")
    if (cur["end_date"] or "") != (item["before"].get("end_date") or ""):
        raise ValueError(f"结束日已被改为 {cur['end_date'] or '空'}")
    conn.execute("UPDATE workspace.plan_phases SET end_date = ? WHERE id = ?",
                 (item["after"]["end_date"], item["id"]))
    return {"end_date": item["after"]["end_date"]}


_TODO_RUNNERS = {
    "reschedule": _todo_reschedule,
    "split": _todo_split,
    "rebalance": _todo_rebalance,
    "reprioritize": _todo_reprioritize,
}


def _iter_items(diff: dict) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    for item in diff.get("todos") or []:
        out.append(("todo", item))
    for item in diff.get("phases") or []:
        out.append(("phase", item))
    return out


def _run_item(conn, project_id: int, scope: str, item: dict) -> dict:
    """执行单条并返回 {id, ok, before, after, error}；异常不外抛，记进 error。"""
    result = {
        "id": item.get("id"),
        "scope": scope,
        "action": item.get("action") or "reschedule",
        "ok": False,
        "before": item.get("before") or {},
        "after": item.get("after") or {},
        "error": "",
    }
    try:
        if scope == "phase":
            result["after"] = _phase_reschedule(conn, project_id, item)
        else:
            runner = _TODO_RUNNERS.get(item.get("action") or "reschedule",
                                       _todo_reschedule)
            result["after"] = runner(conn, project_id, item)
        result["ok"] = True
    except Exception as exc:                       # noqa: BLE001
        result["error"] = str(exc)
    return result


def _outcome(results: list[dict]) -> str:
    if not results:
        return STATUS_FAILED
    ok = sum(1 for r in results if r["ok"])
    if ok == len(results):
        return STATUS_SUCCEEDED
    if ok == 0:
        return STATUS_FAILED
    return STATUS_PARTIAL


def _counts(results: list[dict]) -> dict:
    ok_todo = sum(1 for r in results if r["ok"] and r["scope"] == "todo")
    ok_phase = sum(1 for r in results if r["ok"] and r["scope"] == "phase")
    return {
        "total": len(results),
        "ok": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
        "todos": ok_todo,
        "phases": ok_phase,
    }


def _error_text(results: list[dict]) -> str:
    bad = [r for r in results if not r["ok"]]
    if not bad:
        return ""
    head = "；".join(f"#{r['id']} {r['error']}" for r in bad[:5])
    return f"{len(bad)} 条未执行：{head}"


def _write_run(conn, adjustment_id: int, run: dict) -> None:
    row = conn.execute("SELECT payload_json FROM workspace.plan_adjustments WHERE id = ?",
                       (int(adjustment_id),)).fetchone()
    try:
        payload = json.loads(row["payload_json"] or "{}") if row else {}
    except ValueError:
        payload = {}
    payload["_run"] = run
    conn.execute("UPDATE workspace.plan_adjustments SET payload_json = ? WHERE id = ?",
                 (json.dumps(payload, ensure_ascii=False), int(adjustment_id)))


def _load(conn, project_id: int, adjustment_id: int):
    row = conn.execute(
        "SELECT * FROM workspace.plan_adjustments WHERE id = ? AND project_id = ?",
        (int(adjustment_id), int(project_id))).fetchone()
    if row is None:
        raise ValueError(f"提案 {adjustment_id} 不存在或不属于项目 {project_id}")
    return row


def apply_proposal(project_id: int, adjustment_id: int,
                   user: dict | None = None) -> dict:
    """应用提案：proposed → accepted → executing → succeeded/partial/failed。

    逐条执行、逐条记录：单条失败只记进 `_run.items`，不影响其他条目。
    只有真正的程序级异常（SQL 报错）才回滚并整笔记 failed。
    """
    conn = db.conn()
    row = _load(conn, project_id, adjustment_id)
    if _expire_if_due(conn, row):
        limit = (expires_at(row) or _now()).isoformat(timespec="seconds")
        raise ValueError(f"提案已于 {limit} 过期（有效期 {ttl_hours()} 小时），请重新生成")
    row = _load(conn, project_id, adjustment_id)
    if row["status"] != STATUS_PROPOSED:
        raise ValueError(f"提案当前状态为 {row['status']}，只有 {STATUS_PROPOSED} 可以应用")

    diff = json.loads(row["diff_json"] or "{}")
    items = _iter_items(diff)
    if not items:
        raise ValueError("提案没有可执行的条目")

    _transition(conn, adjustment_id, (STATUS_PROPOSED,), STATUS_ACCEPTED)
    _transition(conn, adjustment_id, (STATUS_ACCEPTED,), STATUS_EXECUTING)
    conn.commit()

    results: list[dict] = []
    try:
        for scope, item in items:
            results.append(_run_item(conn, int(project_id), scope, item))
        status = _outcome(results)
        counts = _counts(results)
        run = {"error": _error_text(results), "at": _ts(_now()),
               "attempt": 1, "items": results, "counts": counts}
        _transition(conn, adjustment_id, (STATUS_EXECUTING,), status,
                    mark_applied=status != STATUS_FAILED)
        _write_run(conn, adjustment_id, run)
        conn.commit()
    except Exception as exc:                       # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                          # noqa: BLE001
            pass
        run = {"error": str(exc), "at": _ts(_now()), "attempt": 1,
               "items": results, "counts": _counts(results)}
        try:
            conn.execute(
                "UPDATE workspace.plan_adjustments SET status = ?, payload_json = ?"
                " WHERE id = ?",
                (STATUS_FAILED,
                 json.dumps({"error": str(exc), "_run": run}, ensure_ascii=False),
                 int(adjustment_id)))
            conn.commit()
        except Exception:                          # noqa: BLE001
            pass
        audit_log("plan-adjust-apply-fail",
                  f"project={project_id} adj={adjustment_id} err={str(exc)[:120]}",
                  user=(user or {}).get("username", "-"))
        return {"ok": False, "adjustment_id": int(adjustment_id),
                "status": STATUS_FAILED, "error": str(exc),
                "applied": {"todos": 0, "phases": 0},
                "counts": _counts(results), "failed": results}

    audit_log("plan-adjust-apply",
              f"project={project_id} adj={adjustment_id} status={status} "
              f"ok={counts['ok']}/{counts['total']}",
              user=(user or {}).get("username", "-"))
    return {
        "ok": status == STATUS_SUCCEEDED,
        "adjustment_id": int(adjustment_id),
        "status": status,
        "applied": {"todos": counts["todos"], "phases": counts["phases"]},
        "counts": counts,
        "failed": [r for r in results if not r["ok"]],
        "message": _error_text(results) or "全部条目已执行",
    }


def retry_proposal(project_id: int, adjustment_id: int,
                   user: dict | None = None) -> dict:
    """只重跑失败条目（partial / failed）。已成功的条目不会被重复执行。"""
    conn = db.conn()
    row = _load(conn, project_id, adjustment_id)
    status = row["status"]
    if status not in RETRYABLE_STATUSES:
        raise ValueError(f"提案当前状态为 {status}，只有 {'/'.join(RETRYABLE_STATUSES)} "
                         f"可以重试失败项")

    try:
        payload = json.loads(row["payload_json"] or "{}")
    except ValueError:
        payload = {}
    run = payload.get("_run") or {}
    previous = run.get("items") or []
    failed_ids = {r["id"] for r in previous if not r["ok"]}
    if not failed_ids:
        raise ValueError("没有失败条目需要重试")

    diff = json.loads(row["diff_json"] or "{}")
    targets = [(scope, item) for scope, item in _iter_items(diff)
               if item.get("id") in failed_ids]
    if not targets:
        raise ValueError("失败条目已不在提案中，请重新生成")

    _transition(conn, adjustment_id, RETRYABLE_STATUSES, STATUS_EXECUTING)
    conn.commit()

    fixed: list[dict] = []
    try:
        for scope, item in targets:
            fixed.append(_run_item(conn, int(project_id), scope, item))
        merged = [r for r in previous if r["ok"]] + fixed
        merged.sort(key=lambda r: (str(r.get("scope") or ""), int(r.get("id") or 0)))
        new_status = _outcome(merged)
        counts = _counts(merged)
        run_out = {"error": _error_text(merged), "at": _ts(_now()),
                   "attempt": int(run.get("attempt") or 1) + 1,
                   "items": merged, "counts": counts,
                   "retried": len(targets)}
        _transition(conn, adjustment_id, (STATUS_EXECUTING,), new_status,
                    mark_applied=new_status != STATUS_FAILED)
        _write_run(conn, adjustment_id, run_out)
        conn.commit()
    except Exception as exc:                       # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                          # noqa: BLE001
            pass
        raise ValueError(f"重试失败：{exc}") from exc

    audit_log("plan-adjust-retry",
              f"project={project_id} adj={adjustment_id} retried={len(targets)} "
              f"status={new_status}",
              user=(user or {}).get("username", "-"))
    return {
        "ok": new_status == STATUS_SUCCEEDED,
        "adjustment_id": int(adjustment_id),
        "status": new_status,
        "retried": len(targets),
        "applied": {"todos": counts["todos"], "phases": counts["phases"]},
        "counts": counts,
        "failed": [r for r in merged if not r["ok"]],
        "message": _error_text(merged) or "全部条目已执行",
    }


def reject_proposal(project_id: int, adjustment_id: int,
                    user: dict | None = None) -> dict:
    conn = db.conn()
    row = _load(conn, project_id, adjustment_id)
    if _expire_if_due(conn, row):
        raise ValueError("提案已过期，无需拒绝")
    _transition(conn, adjustment_id, (STATUS_PROPOSED,), STATUS_REJECTED)
    conn.commit()
    audit_log("plan-adjust-reject", f"project={project_id} adj={adjustment_id}",
              user=(user or {}).get("username", "-"))
    return {"ok": True, "status": STATUS_REJECTED}


# ---------------- 查询 ----------------

def _row_out(row) -> dict:
    item = {k: row[k] for k in ("id", "project_id", "kind", "title", "reason",
                                "status", "created_at", "applied_at")}
    try:
        item["diff"] = json.loads(row["diff_json"] or "{}")
    except ValueError:
        item["diff"] = {}
    try:
        payload = json.loads(row["payload_json"] or "{}")
    except ValueError:
        payload = {}
    run = payload.get("_run") or {}
    item["kind_label"] = KIND_LABELS.get(item["kind"], item["kind"])
    item["params"] = payload.get("kind_params") or {}
    item["run"] = run
    item["counts"] = run.get("counts") or {}
    item["error"] = run.get("error") or ""
    item["failed_items"] = [r for r in (run.get("items") or []) if not r.get("ok")]
    item["can_apply"] = row["status"] == STATUS_PROPOSED and not _is_expired(row)
    item["can_retry"] = (row["status"] in RETRYABLE_STATUSES
                         and bool(item["failed_items"]))
    limit = expires_at(row)
    item["expires_at"] = limit.isoformat(timespec="seconds") if limit else ""
    return item


def list_adjustments(project_id: int, status: str = "", limit: int = 20) -> list[dict]:
    sql = ("SELECT * FROM workspace.plan_adjustments WHERE project_id = ?")
    params: list = [int(project_id)]
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(50, int(limit))))
    conn = db.conn()
    out = []
    for row in conn.execute(sql, params):
        if _expire_if_due(conn, row):
            row = conn.execute("SELECT * FROM workspace.plan_adjustments WHERE id = ?",
                               (row["id"],)).fetchone()
        out.append(_row_out(row))
    return out


def get_adjustment(project_id: int, adjustment_id: int) -> dict:
    conn = db.conn()
    row = _load(conn, project_id, adjustment_id)
    if _expire_if_due(conn, row):
        row = _load(conn, project_id, adjustment_id)
    return _row_out(row)
