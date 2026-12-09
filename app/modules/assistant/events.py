"""主动陪伴事件：落库去重 → 偏好/免打扰/额度闸门 → 原子认领 → 生成一次文字。

这一层是"主动 ≠ 打扰 ≠ 刷模型"的落点，四道闸门**顺序不可调换**：

1. **键是否已存在**：`INSERT OR IGNORE` + `rowcount`，唯一索引是部分索引
   (`WHERE dedup_key <> ''`)。去重靠数据库，不靠内存 —— 所以重启不复活、
   dismiss 也不复活（行还在，只是 `status` 变了）。
2. **偏好**：总开关 / 分类开关 / 频率档位。
3. **免打扰**：跨日环形判定；命中则把 `not_before` 推到 DND 结束，**不丢弃事件**。
4. **额度**：全局最小间隔（按 frequency）/ 每小时 ≤6 / 每日 ≤30，都以
   `ready_at`（真正产生文字的时刻）为基准统计，避免"只插行没花钱"被算进额度。
5. **原子认领**：`UPDATE ... WHERE id=? AND status='new'`，`rowcount==1` 才生成。
   多 worker 同时扫到同一条时只有一个能生成，另一个静默退出。

失败不重试：`compose` 一次调用内完成"模型或规则"的取舍，事件一律落到
`status='ready'`（文字非空），所以 HTTP 侧永远是 200，前端永远有东西可显示。
"""
import json
import logging
from datetime import datetime, timedelta

from app.core.database import db
from app.modules.assistant import compose, settings_store

logger = logging.getLogger(__name__)

# 单类冷却（秒）。与 `plans.alerts` 的"窗口"同思路，但这里是投递层，
# 只影响"多久之内不再生成文字"，不影响事件本身是否入库。
KIND_COOLDOWN = {
    "greeting": 12 * 3600,
    "daily_brief": 6 * 3600,
    "todo_insight": 2 * 3600,
    "project_insight": 6 * 3600,
    "note_insight": 6 * 3600,
    "focus_insight": 3 * 3600,
    "chat_injected": 2 * 3600,
    "task_due_soon": 24 * 3600,
    "task_overdue": 24 * 3600,
    "task_done": 0,                  # 一生一次，键本身就不会重复
    "project_risk": 12 * 3600,
    "weekly_ready": 24 * 3600,
    "focus_done": 3600,
}

KIND_PRIORITY = {
    "greeting": "low",
    "daily_brief": "normal",
    "todo_insight": "normal",
    "project_insight": "normal",
    "note_insight": "low",
    "focus_insight": "low",
    "chat_injected": "normal",
    "task_due_soon": "normal",
    "task_overdue": "high",
    "task_done": "normal",
    "project_risk": "high",
    "weekly_ready": "normal",
    "focus_done": "low",
}

# 分类开关映射：None 表示只受总开关约束
KIND_SWITCH = {
    "greeting": "greeting_enabled",
    "daily_brief": "task_reminders",
    "todo_insight": "task_reminders",
    "task_due_soon": "task_reminders",
    "task_overdue": "task_reminders",
    "weekly_ready": "task_reminders",
    "project_risk": "project_risk_reminders",
    "project_insight": "project_risk_reminders",
    "task_done": "completion_feedback",
    "focus_done": "completion_feedback",
    "note_insight": None,
    "focus_insight": None,
    "chat_injected": None,
}

# 频率档位 → 全局最小间隔（秒）
MIN_INTERVAL = {"quiet": 240, "normal": 90, "chatty": 30}
# quiet 档只放行这三类（其余静默入库不投递）
QUIET_KINDS = frozenset({"task_overdue", "project_risk", "weekly_ready"})

MAX_PER_HOUR = 6
MAX_PER_DAY = 30
MAX_INBOX = 5

ACTION = {
    "greeting": ("和我说说话", "/space/ai/chat"),
    "daily_brief": ("查看待办", "/space/todos"),
    "todo_insight": ("查看待办", "/space/todos"),
    "task_due_soon": ("查看待办", "/space/todos"),
    "task_overdue": ("查看待办", "/space/todos"),
    "task_done": ("查看待办", "/space/todos"),
    "project_risk": ("查看项目", "/space/projects-manage"),
    "project_insight": ("查看项目", "/space/projects-manage"),
    "weekly_ready": ("查看周报", "/space/dashboard"),
    "focus_done": ("查看专注", "/space/pomodoro"),
    "focus_insight": ("查看专注", "/space/pomodoro"),
    "note_insight": ("查看笔记", "/space/notes"),
    "chat_injected": ("和我说说话", "/space/ai/chat"),
}

_COLS = ("id, user_id, kind, scope, window, dedup_key, priority, payload_json, text,"
         " text_source, status, model, trace, model_calls, source_type, source_ref,"
         " not_before, created_at, ready_at, seen_at, dismissed_at, expires_at")


# ---------- 时间工具（全链路本地时间，不引入 UTC 偏移） ----------

def _now() -> datetime:
    return datetime.now()


def _fmt(moment: datetime) -> str:
    """统一写成 SQLite `datetime('now','localtime')` 的格式（空格分隔）。

    统一格式是为了让字符串比较与 `datetime()` 函数都能直接用；
    混用 'T' 与空格会让 `WHERE ready_at >= ?` 得出荒谬结果。
    """
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _parse(text: str) -> datetime | None:
    raw = (text or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    return None


def _parse_hm(text: str) -> tuple[int, int]:
    parts = (text or "").split(":")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        return (0, 0)
    return (max(0, min(23, hour)), max(0, min(59, minute)))


def in_dnd(now_t, start_s: str, end_s: str) -> bool:
    """免打扰判定：**跨日环形**。

    `23:00–07:00` 用 `s <= t < e` 会得到"全天静音"的荒谬结果，所以跨日时
    拆成 `t >= s or t < e`。起止相同（如 00:00–00:00）视为关闭，而不是全天。
    """
    sh, sm = _parse_hm(start_s)
    eh, em = _parse_hm(end_s)
    if (sh, sm) == (eh, em):
        return False
    start = now_t.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = now_t.replace(hour=eh, minute=em, second=0, microsecond=0)
    if start < end:
        return start <= now_t < end
    return now_t >= start or now_t < end


def next_dnd_end(now: datetime, start_s: str, end_s: str) -> datetime:
    """DND 结束时刻：事件到此为止才允许投递（不丢弃，只是推迟）。"""
    sh, sm = _parse_hm(start_s)
    eh, em = _parse_hm(end_s)
    today_end = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    if (sh, sm) < (eh, em):
        return today_end if now < today_end else today_end + timedelta(days=1)
    # 跨日窗口：今天 23:00–明天 07:00
    return today_end if now.time() < today_end.time() else today_end + timedelta(days=1)


def iso_week(day) -> str:
    """ISO 周标识，如 `2026W48`（与 plans.alerts 的窗口口径一致）。"""
    iso = day.isocalendar()
    return f"{iso[0]}W{iso[1]:02d}"


def day_window(day=None) -> str:
    return "day:" + (day or _now().date()).isoformat()


# ---------- 键 ----------

def dedup_key(user_id: int, kind: str, scope: str, window: str) -> str:
    """`f"{user_id}:{kind}:{scope}:{window}"`。

    kind 只用枚举值，绝不用标题/文案拼键 —— 文案会随模型变化，用它拼键等于
    每次生成都换新键，去重立刻失效。
    """
    return f"{int(user_id)}:{kind}:{scope}:{window or 'once'}"


def existing_key(user_id: int, kind: str, scope: str, window: str) -> dict | None:
    row = db.conn().execute(
        "SELECT " + _COLS + " FROM assistant_events WHERE user_id = ? AND dedup_key = ?",
        (int(user_id), dedup_key(user_id, kind, scope, window))).fetchone()
    return _out(row) if row else None


# ---------- 偏好/额度 ----------

def kind_block_reason(prefs: dict, kind: str) -> str:
    """偏好闸门：返回 '' 表示放行，否则是**可诊断的原因串**。

    取值：`preference:proactive_enabled` / `preference:<分类开关>` / `preference:frequency`。
    写成"哪个开关/哪一档"而不是笼统的 preference —— 关掉"完成反馈"和关掉总开关
    是完全不同的处置，排障时必须一眼看出。
    """
    if not int(prefs.get("proactive_enabled") or 0):
        return "preference:proactive_enabled"
    switch = KIND_SWITCH.get(kind)
    if switch and not int(prefs.get(switch) or 0):
        return f"preference:{switch}"
    if (prefs.get("frequency") or "normal") == "quiet" and kind not in QUIET_KINDS:
        return "preference:frequency"
    return ""


def kind_allowed(prefs: dict, kind: str) -> bool:
    return kind_block_reason(prefs, kind) == ""


def _quota_reason(conn, user_id: int, prefs: dict, kind: str = "") -> str:
    """额度闸门；返回 '' 表示放行，否则是给人看的原因（也落 trace）。

    `greeting` 不占"全局最小间隔"额度：它已经被 session 键限成"每次登录一次"，
    再让它把登录后的第一条页面消息挤掉，等于"打了招呼就整天不说话"。
    每小时/每日上限对它照常生效（一次请求里最多多出一条问候，不会刷屏）。
    """
    freq = prefs.get("frequency") or "normal"
    gap = MIN_INTERVAL.get(freq, MIN_INTERVAL["normal"])
    uid = int(user_id)
    row = conn.execute(
        "SELECT MAX(ready_at) AS m FROM assistant_events"
        " WHERE user_id = ? AND ready_at <> '' AND kind <> 'greeting'", (uid,)).fetchone()
    last = _parse(row["m"] if row else "")
    if kind != "greeting" and last is not None:
        elapsed = (_now() - last).total_seconds()
        if elapsed < gap:
            return f"min_interval({int(elapsed)}s<{gap}s)"
    hour = conn.execute(
        "SELECT COUNT(*) AS n FROM assistant_events"
        " WHERE user_id = ? AND ready_at >= datetime('now','localtime','-1 hour')",
        (uid,)).fetchone()["n"]
    if hour >= MAX_PER_HOUR:
        return f"hour_quota({hour}>={MAX_PER_HOUR})"
    day = conn.execute(
        "SELECT COUNT(*) AS n FROM assistant_events"
        " WHERE user_id = ? AND ready_at >= datetime('now','localtime','-1 day')",
        (uid,)).fetchone()["n"]
    if day >= MAX_PER_DAY:
        return f"day_quota({day}>={MAX_PER_DAY})"
    return ""


# ---------- 输出形状 ----------

def _out(row) -> dict:
    data = dict(row)
    try:
        payload = json.loads(data.get("payload_json") or "{}")
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    label, to = ACTION.get(data.get("kind"), ("查看", "/space/dashboard"))
    return {
        "id": data["id"],
        "kind": data["kind"],
        "scope": data["scope"],
        "priority": data["priority"],
        "status": data["status"],
        "text": data.get("text") or "",
        "text_source": data.get("text_source") or "",
        "payload": payload,
        "source": {"type": data.get("source_type") or "", "ref": data.get("source_ref") or ""},
        "action": {"label": label, "to": to},
        "created_at": data.get("created_at") or "",
        "ready_at": data.get("ready_at") or "",
        "expires_at": data.get("expires_at") or "",
    }


def get(user_id: int, event_id: int) -> dict | None:
    """按用户取单条；跨用户一律 None（路由层转 404，不泄露存在性）。"""
    row = db.conn().execute(
        "SELECT " + _COLS + " FROM assistant_events WHERE id = ? AND user_id = ?",
        (int(event_id), int(user_id))).fetchone()
    return _out(row) if row else None


def default_user_id() -> int:
    """后台扫描（plans.alerts / reports）没有 request 上下文，取管理员账号 id。

    当前是单管理员模型；多用户阶段这里必须换成"按项目负责人分发"，
    已写入遗留问题清单，不在本轮扩大范围。
    """
    try:
        row = db.conn().execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id ASC LIMIT 1").fetchone()
        if row is None:
            row = db.conn().execute("SELECT id FROM users ORDER BY id ASC LIMIT 1").fetchone()
        return int(row["id"]) if row else 0
    except Exception:                                  # noqa: BLE001
        return 0


# ---------- 写入 ----------

def emit(user_id: int, kind: str, scope: str = "global", window: str = "",
         payload: dict | None = None, *, priority: str = "",
         source_type: str = "", source_ref: str = "",
         expires_in: int = 0, session_id: str = "") -> dict:
    """写入一条事件并（在闸门允许时）生成一次文字。

    返回值固定形状：
        {"created": bool, "skipped": str, "event": dict|None}
    `skipped` 为空字符串表示文字已生成（或事件已就绪）；其余取值是闸门原因，
    便于测试与排障，但**不会**抛给业务调用方（业务侧一律 try/except 静默）。

    闸门顺序（**先后不可调换，两类语义必须分开**）：
        偏好 → 免打扰 → 额度 → 插入(去重) → 原子认领 → 生成

    - **偏好 = 这件事本就不该发生**：关掉"完成反馈"后完成待办，不该在库里留下
      任何痕迹。否则那一行会占住 `dedup_key`，用户以后重新打开开关时
      `promote()` 还会把这条**陈旧**提醒补发出去；同一待办再次完成也永远不再播报。
      所以偏好在 INSERT **之前**判定，拦下就完全不入库。
    - **免打扰 / 额度 = 该发生但得等**：这两条必须入库（`status='new'`、`text=''`、
      `not_before` 指向可投递时刻），到点由 `promote()` 补生成。它们**不能**在
      INSERT 之前拦，否则"推迟"会退化成"丢弃"。
    """
    try:
        uid = int(user_id or 0)
    except (TypeError, ValueError):
        uid = 0
    if uid <= 0:
        return {"created": False, "skipped": "no_user", "event": None}

    # 问候的窗口是"登录会话"，缺 session_id 时宁可不问候，
    # 也不退化成"每次刷新都问候"（那是最伤体验的 bug）。
    if kind == "greeting":
        if not (session_id or "").strip():
            return {"created": False, "skipped": "no_session", "event": None}
        scope, window = "login", session_id.strip()[:64]

    window = window or "once"
    key = dedup_key(uid, kind, scope, window)
    conn = db.conn()
    now = _now()
    prefs = settings_store.get(uid)

    # —— 闸门 ①：用户偏好（拦下则**不入库**，见上面 docstring） ——
    blocked = kind_block_reason(prefs, kind)
    if blocked:
        logger.info("assistant.emit skip user=%s kind=%s reason=%s", uid, kind, blocked)
        return {"created": False, "skipped": blocked, "event": None}

    # —— 闸门 ②：免打扰（先算出要推迟到什么时候，随行一起入库） ——
    dnd_start = prefs.get("dnd_start") or "23:00"
    dnd_end = prefs.get("dnd_end") or "07:00"
    if in_dnd(now.time(), dnd_start, dnd_end):
        not_before = _fmt(next_dnd_end(now, dnd_start, dnd_end))
        gate, gate_trace = "dnd", "dnd"
    else:
        not_before = ""
        gate = _quota_reason(conn, uid, prefs, kind)   # —— 闸门 ③：最小间隔/每小时/每日 ——
        gate_trace = gate

    expires_at = _fmt(now + timedelta(seconds=int(expires_in))) if expires_in else ""
    payload_json = json.dumps(payload or {}, ensure_ascii=False)

    # —— 闸门 ④：插入（部分唯一索引去重；空键不参与） ——
    cur = conn.execute(
        "INSERT OR IGNORE INTO assistant_events"
        " (user_id, kind, scope, window, dedup_key, priority, payload_json, status,"
        "  source_type, source_ref, created_at, expires_at, not_before, trace)"
        " VALUES (?,?,?,?,?,?,?, 'new', ?,?,?,?,?,?)",
        (uid, kind, scope, window, key, priority or KIND_PRIORITY.get(kind, "normal"),
         payload_json, source_type, str(source_ref or ""),
         _fmt(now), expires_at, not_before, (gate_trace or "")[:300]))
    conn.commit()
    if cur.rowcount == 0:
        logger.info("assistant.emit skip user=%s kind=%s reason=duplicate", uid, kind)
        return {"created": False, "skipped": "duplicate",
                "event": existing_key(uid, kind, scope, window)}
    event_id = int(cur.lastrowid)

    if gate:
        # 推迟/限额：行已经在库里（status='new'，text 为空），到点由 promote() 补生成
        logger.info("assistant.emit skip user=%s kind=%s reason=%s", uid, kind, gate)
        return {"created": True, "skipped": gate.split("(")[0], "event": get(uid, event_id)}

    # —— 闸门 ⑤：原子认领（多 worker 只有一个能继续） ——
    if not claim(event_id):
        return {"created": True, "skipped": "claimed", "event": get(uid, event_id)}

    # —— 生成一次文字：失败也落到 ready（规则文案），绝不重试 ——
    result = compose.compose(kind, payload or {}, user_id=uid)
    conn.execute(
        "UPDATE assistant_events"
        " SET text = ?, text_source = ?, model = ?, trace = ?, model_calls = ?,"
        "     status = 'ready', ready_at = datetime('now','localtime')"
        " WHERE id = ? AND status = 'claiming'",
        (result["text"], result["source"], result.get("model") or "",
         (result.get("trace") or "")[:300], int(result.get("model_calls") or 0), event_id))
    conn.commit()
    event = get(uid, event_id)
    return {"created": True, "skipped": "", "event": event}


def claim(event_id: int) -> bool:
    """原子认领：只有 `status='new'` 的行能被抢到，`rowcount==1` 才算赢。"""
    conn = db.conn()
    cur = conn.execute(
        "UPDATE assistant_events SET status = 'claiming' WHERE id = ? AND status = 'new'",
        (int(event_id),))
    conn.commit()
    return cur.rowcount == 1


def fail(event_id: int, reason: str = "") -> None:
    """认领后发生不可恢复错误时收尾（正常路径不会用到：compose 从不抛异常）。"""
    conn = db.conn()
    conn.execute("UPDATE assistant_events SET status = 'failed', trace = ? WHERE id = ?",
                 ((reason or "")[:300], int(event_id)))
    conn.commit()


# ---------- 收件箱 ----------

def promote(user_id: int, limit: int = 1) -> int:
    """把"被免打扰/额度推迟"的事件在条件满足时补生成，返回补生成条数。

    **没有定时器**：唯一的节拍器是前端轮询（`GET /inbox` → 本函数）。
    没有它，被 DND 推迟的事件会永远停在 `new`（`not_before` 写进库了，
    却没有人回来读），"不丢弃只推迟"就变成了一句空话。多 worker 下
    靠 `claim()` 的原子性保证同一条只生成一次。
    """
    conn = db.conn()
    rows = conn.execute(
        "SELECT id, kind, payload_json FROM assistant_events"
        " WHERE user_id = ? AND status = 'new'"
        " AND (not_before = '' OR not_before <= datetime('now','localtime'))"
        " ORDER BY id ASC LIMIT 3", (int(user_id),)).fetchall()
    budget = max(1, min(int(limit or 1), 3))
    done = 0
    for row in rows:
        if done >= budget:
            break
        prefs = settings_store.get(user_id)
        now = _now()
        if not kind_allowed(prefs, row["kind"]):
            continue         # 偏好关掉就永远不生成（用户以后开了还能补上）
        if in_dnd(now.time(), prefs.get("dnd_start") or "23:00",
                  prefs.get("dnd_end") or "07:00"):
            break            # 还在免打扰：让 not_before 留在原地，下轮再看
        if _quota_reason(conn, user_id, prefs, row["kind"]):
            break            # 额度不够：一条都不生成，避免"补发"绕过上限
        if not claim(int(row["id"])):
            continue
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except ValueError:
            payload = {}
        result = compose.compose(row["kind"], payload if isinstance(payload, dict) else {},
                                 user_id=int(user_id))
        conn.execute(
            "UPDATE assistant_events"
            " SET text = ?, text_source = ?, model = ?, trace = ?, model_calls = ?,"
            "     status = 'ready', ready_at = datetime('now','localtime')"
            " WHERE id = ? AND status = 'claiming'",
            (result["text"], result["source"], result.get("model") or "",
             (result.get("trace") or "")[:300], int(result.get("model_calls") or 0),
             int(row["id"])))
        conn.commit()
        done += 1
    return done


def inbox(user_id: int, after: int = 0, limit: int = MAX_INBOX) -> dict:
    """只给 `status='ready'` 且未 `seen` 的事件，按 id 升序。

    `new / claiming / failed` 一律不外泄：它们没有可读文字，
    前端拿到只会显示空气泡。

    轮询顺带调用 `promote(1)` 解冻被推迟的事件：这不改变任何已就绪事件的
    可见性，只是让"免打扰结束后该出现的那条"有机会出现。
    """
    try:
        promote(int(user_id), 1)
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant: promote 失败 user_id=%s", user_id, exc_info=True)
    limit = max(1, min(int(limit or MAX_INBOX), MAX_INBOX))
    rows = db.conn().execute(
        "SELECT " + _COLS + " FROM assistant_events"
        " WHERE user_id = ? AND status = 'ready' AND seen_at = '' AND id > ?"
        " AND (expires_at = '' OR expires_at > datetime('now','localtime'))"
        " ORDER BY id ASC LIMIT ?",
        (int(user_id), int(after or 0), limit)).fetchall()
    return {"items": [_out(r) for r in rows], "limit": limit, "after": int(after or 0)}


def ack(user_id: int, event_id: int) -> dict | None:
    """标记已送达：`status='seen'` + `seen_at`。

    **幂等**：已经是 `seen` 的事件再 ack 一次返回 200 与当前事件，而不是 404。
    两个标签页同时轮询同一条消息时，后 ack 的那一端不该收到"不存在"的错误。

    事件不存在 **或** 属于别人 → None（路由层转 404，不泄露存在性）。
    已 `dismissed` 的事件不再接受 ack（它不是"待送达"状态）→ 同样 None。
    """
    conn = db.conn()
    cur = conn.execute(
        "UPDATE assistant_events SET status = 'seen', seen_at = datetime('now','localtime')"
        " WHERE id = ? AND user_id = ? AND status IN ('ready', 'new')",
        (int(event_id), int(user_id)))
    conn.commit()
    if cur.rowcount:
        return get(user_id, event_id)
    row = conn.execute(
        "SELECT status FROM assistant_events WHERE id = ? AND user_id = ?",
        (int(event_id), int(user_id))).fetchone()
    if row is not None and row["status"] == "seen":
        return get(user_id, event_id)          # 幂等：重复 ack 视为成功
    return None


def dismiss(user_id: int, event_id: int) -> dict | None:
    """用户明确"不用了"：`status='dismissed'`。

    行仍在表里、`dedup_key` 仍占着键 → 同一窗口内不会再生成，
    这就是"dismiss 不复活"的实现方式。
    """
    conn = db.conn()
    cur = conn.execute(
        "UPDATE assistant_events"
        " SET status = 'dismissed', dismissed_at = datetime('now','localtime')"
        " WHERE id = ? AND user_id = ? AND status IN ('ready', 'new', 'seen')",
        (int(event_id), int(user_id)))
    conn.commit()
    return get(user_id, event_id) if cur.rowcount else None
