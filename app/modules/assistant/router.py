"""主动陪伴 HTTP 端点（全部 `require_admin`，全部按 `user_id` 隔离）。

职责边界：**只做 HTTP 编解码与鉴权**，不写业务逻辑、不拼 prompt、不判定风险。

跨用户访问一律 404 而不是 403：403 等于告诉对方"这条确实存在，只是你不能看"。
单管理员现状也照此写 `WHERE user_id = ?` —— 隔离靠 SQL，不靠"反正只有一个用户"。
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.security import require_admin
from app.modules.assistant import context, events, memory, settings_store

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class ContextBody(BaseModel):
    """前端只传标识，不传数字（`entity_id` 是主键，不是计数）。"""

    route: str = Field(default="", max_length=64)
    entity_id: int = Field(default=0, ge=0)
    session_id: str = Field(default="", max_length=64)   # 登录会话标识（问候去重用）


class SettingsBody(BaseModel):
    """10 项偏好，全部可选（部分更新）；未传的字段保持原值。"""

    proactive_enabled: int | None = Field(default=None, ge=0, le=1)
    greeting_enabled: int | None = Field(default=None, ge=0, le=1)
    task_reminders: int | None = Field(default=None, ge=0, le=1)
    project_risk_reminders: int | None = Field(default=None, ge=0, le=1)
    completion_feedback: int | None = Field(default=None, ge=0, le=1)
    frequency: str | None = Field(default=None, max_length=16)
    dnd_start: str | None = Field(default=None, max_length=5)
    dnd_end: str | None = Field(default=None, max_length=5)
    show_bubble: int | None = Field(default=None, ge=0, le=1)
    reply_style: str | None = Field(default=None, max_length=16)


class MemoryBody(BaseModel):
    """手工新增记忆（用户显式填写 → 直接 active）。"""

    kind: str = Field(default="note", max_length=16)
    content: str = Field(default="", max_length=200)


class MemoryEditBody(BaseModel):
    content: str = Field(default="", max_length=200)


class CandidateBody(BaseModel):
    """候选提取的输入：用户刚发的一句话。

    服务端做关键词闸门 —— 没命中就**一次模型调用都不发**，
    所以前端可以放心每次都传，不必自己维护一份关键词表。
    """

    text: str = Field(default="", max_length=2000)


def _uid(user: dict) -> int:
    return int((user or {}).get("id") or 0)


@router.post("/context")
def report_context(body: ContextBody, request: Request, user: dict = Depends(require_admin)) -> dict:
    """页面进入时上报 route（+ 实体 id），后端按 allowlist 自取数据并产出事件。

    返回：
        {"event": {...} | null, "skipped": "原因", "greeting": {...} | null}

    - 未知 route → 400 `unsupported_route`，**不写库**；
    - 实体不存在 → 404 `entity_not_found`；
    - 闸门拦下（重复/免打扰/额度/偏好）→ 200 + `skipped` 原因，前端静默忽略。
    """
    uid = _uid(user)
    route = (body.route or "").strip()
    if route not in context.ROUTES:
        raise HTTPException(status_code=400, detail="unsupported_route")

    greeting = None
    if (body.session_id or "").strip():
        # 问候的窗口是"登录会话"：同一 session_id 只问候一次，换会话才可能再来一次
        result = events.emit(uid, "greeting", payload=context.greeting_payload(),
                             source_type="client", source_ref="login",
                             session_id=body.session_id)
        greeting = result.get("event")

    built = context.build(route, body.entity_id)
    if built is None:
        raise HTTPException(status_code=404, detail="entity_not_found")
    if built.get("skipped"):
        # "没有可说的"（例如项目列表页还没建过带计划的项目）：
        # 200 + skipped，**不写库**；前端据此不把该 route 永久标记为已上报。
        return {"event": None, "skipped": built["skipped"], "greeting": greeting}

    result = events.emit(uid, built["kind"], scope=built["scope"], window=built["window"],
                         payload=built["payload"], source_type="client",
                         source_ref=route)
    return {"event": result.get("event"), "skipped": result.get("skipped") or "",
            "greeting": greeting}


@router.get("/inbox")
def get_inbox(after: int = 0, user: dict = Depends(require_admin)) -> dict:
    """轮询入口：只返回 `status='ready'` 且未 seen 的事件，最多 5 条。

    读操作不改状态（标记已读要显式 `ack`）—— 轮询是幂等的，
    否则两个标签页会互相把对方的消息"吃掉"。
    """
    return events.inbox(_uid(user), after=after)


@router.post("/inbox/{event_id}/ack")
def ack_event(event_id: int, user: dict = Depends(require_admin)) -> dict:
    item = events.ack(_uid(user), event_id)
    if item is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, "event": item}


@router.post("/inbox/{event_id}/dismiss")
def dismiss_event(event_id: int, user: dict = Depends(require_admin)) -> dict:
    item = events.dismiss(_uid(user), event_id)
    if item is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, "event": item}


@router.get("/settings")
def get_settings(user: dict = Depends(require_admin)) -> dict:
    """无行时返回默认值且**不落库**（默认值只有 `settings_store.DEFAULTS` 一处事实源）。"""
    return {"settings": settings_store.get(_uid(user))}


@router.put("/settings")
def put_settings(body: SettingsBody, user: dict = Depends(require_admin)) -> dict:
    try:
        saved = settings_store.save(_uid(user), body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "settings": saved}


# ---------- 记忆（模型提候选 + 用户确认；不提供任何"自动落库"入口） ----------

@router.get("/memories")
def list_memories(status: str = "", kind: str = "", user: dict = Depends(require_admin)) -> dict:
    """列表：可按 status（pending/active/rejected）与 kind 过滤。

    只返回当前用户的；`WHERE user_id = ?` 在 SQL 里，不靠"反正只有一个账号"。
    """
    return memory.list_items(_uid(user), status, kind)


@router.post("/memories")
def create_memory(body: MemoryBody, user: dict = Depends(require_admin)) -> dict:
    """手工新增：用户自己写的，直接 `active`（不需要再确认一次）。"""
    try:
        item = memory.create(_uid(user), body.kind, body.content, status="active", source="user")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "memory": item}


@router.put("/memories/{mid}")
def update_memory(mid: int, body: MemoryEditBody, user: dict = Depends(require_admin)) -> dict:
    try:
        item = memory.update(_uid(user), mid, body.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if item is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, "memory": item}


@router.delete("/memories/{mid}")
def delete_memory(mid: int, user: dict = Depends(require_admin)) -> dict:
    """硬删（理由见 `memory.delete` 的 docstring）。跨用户 / 不存在都是 404。"""
    if not memory.delete(_uid(user), mid):
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, "deleted": int(mid)}


@router.post("/memories/{mid}/confirm")
def confirm_memory(mid: int, user: dict = Depends(require_admin)) -> dict:
    """确认候选 → `active`，此后才会被注入提示词。"""
    item = memory.set_status(_uid(user), mid, "active")
    if item is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, "memory": item}


@router.post("/memories/{mid}/reject")
def reject_memory(mid: int, user: dict = Depends(require_admin)) -> dict:
    """忽略候选 → `rejected`（保留可追溯，不再注入、不再出现在待确认里）。"""
    item = memory.set_status(_uid(user), mid, "rejected")
    if item is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, "memory": item}


@router.post("/memories/candidates")
def memory_candidates(body: CandidateBody, user: dict = Depends(require_admin)) -> dict:
    """从一句话里提候选记忆（**关键词闸门，未命中零模型调用**）。

    返回 `model_calls` 让前端/测试能核对成本；候选一律 `pending`，
    必须由用户点「记住」才生效 —— 这里没有任何自动落库路径。
    """
    return memory.extract_candidates(_uid(user), body.text)
