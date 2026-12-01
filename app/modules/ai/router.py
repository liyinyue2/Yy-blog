"""AI 中心：对话 CRUD + SSE 流式聊天。

安全红线：
- API 密钥仅存服务端 .env（AI_API_KEY），任何响应体/前端代码不出现；
- 上游为 OpenAI 兼容 /chat/completions（stream=true），经服务端转发；
- /chat 限流 60s/10 次；聊天与对话增删均有审计埋点（不记录正文，只记录元信息）；
- 前端一律 textContent 渲染，杜绝注入；CSP 不放宽（SSE 同源，connect-src 'self' 即可）。
"""
import json
import sqlite3
import time
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.config import settings
from app.core.database import db
from app.core.ratelimit import client_ip, rate_hit
from app.core.security import require_admin
from app.modules.ai import actions as action_store
from app.modules.ai import config_store, context, engine
from app.modules.ai.tools import registry

router = APIRouter(prefix="/api/space/ai", tags=["ai"])

AI_RATE_LIMIT = (60, 10)      # 兼容旧引用；实际取值见 settings.AI_RATE_*
MAX_HISTORY = 20              # 送入上游的历史消息条数上限
MAX_CONTENT = 8000            # 单条消息长度上限

SYSTEM_PROMPT = ("你是站长个人的 AI 助手，回答简洁、实用、友好。"
                 "使用与用户相同的语言（默认中文）。")


class ConversationBody(BaseModel):
    title: str = Field(default="新的对话", max_length=120)


class ChatBody(BaseModel):
    conversation_id: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=MAX_CONTENT)


def _get_conversation(cid: int):
    row = db.conn().execute("SELECT * FROM ai_conversations WHERE id = ?", (cid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="对话不存在")
    return row


# ---------- 会话 CRUD ----------

@router.get("/conversations")
def list_conversations(user: dict = Depends(require_admin)):
    rows = db.conn().execute(
        """SELECT c.id, c.title, c.created_at, c.updated_at,
                  (SELECT COUNT(*) FROM ai_messages m WHERE m.conversation_id = c.id) AS message_count
           FROM ai_conversations c ORDER BY c.updated_at DESC, c.id DESC LIMIT 100""").fetchall()
    return [dict(r) for r in rows]


@router.post("/conversations")
def create_conversation(body: ConversationBody, request: Request,
                        user: dict = Depends(require_admin)):
    conn = db.conn()
    cur = conn.execute("INSERT INTO ai_conversations (title) VALUES (?)",
                       (body.title.strip()[:120] or "新的对话",))
    conn.commit()
    audit_log("ai-conversation-create", f"id={cur.lastrowid}",
              client_ip(request), user=user["username"])
    return {"ok": True, "id": cur.lastrowid, "title": body.title.strip()[:120] or "新的对话"}


@router.delete("/conversations/{cid}")
def delete_conversation(cid: int, request: Request, user: dict = Depends(require_admin)):
    _get_conversation(cid)
    conn = db.conn()
    conn.execute("DELETE FROM ai_conversations WHERE id = ?", (cid,))  # 消息级联
    conn.commit()
    audit_log("ai-conversation-delete", f"id={cid}", client_ip(request), user=user["username"])
    return {"ok": True, "deleted": cid}


@router.get("/conversations/{cid}/messages")
def list_messages(cid: int, user: dict = Depends(require_admin)):
    """历史消息。助手消息会带上该轮的工具调用轨迹（刷新后也能看到"做了什么"）。

    归属规则：一次运行 = 用户消息 + 若干工具调用 + 一条助手消息，
    因此把"上一条助手消息之后、这一条助手消息之前"的工具调用归给当前这条。
    """
    _get_conversation(cid)
    conn = db.conn()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, role, content, created_at FROM ai_messages"
        " WHERE conversation_id = ? ORDER BY id ASC", (cid,)).fetchall()]
    calls = [dict(r) for r in conn.execute(
        "SELECT * FROM ai_tool_calls WHERE conversation_id = ? ORDER BY id ASC",
        (cid,)).fetchall()]

    out: list[dict] = []
    window_start = ""          # 上一条助手消息的时间，作为本轮工具调用的下界
    used_action_ids: set[int] = set()
    for m in rows:
        item = m
        if m["role"] == "assistant":
            mine = [c for c in calls
                    if window_start < (c["created_at"] or "") <= (m["created_at"] or "")]
            extra = {}
            tools = [c for c in mine if not c["requires_confirmation"]]
            acts = [c for c in mine if c["requires_confirmation"]]
            if tools:
                extra["tools"] = [{
                    "id": c["tool_call_id"] or f"hist_{i}",
                    "name": c["tool_name"],
                    "ok": c["status"] == "done",
                    "ms": c["duration_ms"] or 0,
                    "args": _safe_args(c),
                    "preview": (c["result_json"] or "")[:160],
                } for i, c in enumerate(tools)]
            if acts:
                extra["actions"] = [_action_out(c) for c in acts]
                used_action_ids.update(c["id"] for c in acts)
            item = {**m, **extra} if extra else m
            window_start = m["created_at"] or ""
        out.append(item)
    leftover = [c for c in calls
                if c["requires_confirmation"] and c["id"] not in used_action_ids]
    if leftover:
        out.append({
            "role": "assistant", "content": "", "created_at": leftover[-1]["created_at"],
            "actions": [_action_out(c) for c in leftover],
        })
    return out


def _safe_args(row) -> dict:
    try:
        args = json.loads(row["args_json"] or "{}")
        return args if isinstance(args, dict) else {}
    except ValueError:
        return {}


def _action_out(row) -> dict:
    item = action_store.serialize(row)
    if item["status"] == "expired" and row["status"] == "pending":
        db.conn().execute(
            "UPDATE ai_tool_calls SET status='expired' WHERE id=? AND status='pending'",
            (row["id"],))
        db.conn().commit()
    return item


# ---------- 待确认动作（两阶段写入）----------

@router.get("/actions/{action_id}")
def get_action(action_id: int, user: dict = Depends(require_admin)):
    """单条审计详情：附 result_full（完整工具返回）；列表接口仍只给预览。"""
    try:
        return action_store.get(action_id)
    except action_store.ActionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@router.post("/actions/{action_id}/confirm")
def confirm_action(action_id: int, request: Request,
                   user: dict = Depends(require_admin)):
    """确认并执行一条待确认动作。重复确认幂等（不会二次执行）。"""
    ip = client_ip(request)
    if rate_hit(f"aiact:{user['username']}:{ip}", 60, 20):
        raise HTTPException(status_code=429, detail="操作太频繁，请稍后再试")
    try:
        return action_store.confirm(action_id, user, ip)
    except action_store.ActionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@router.post("/actions/{action_id}/cancel")
def cancel_action(action_id: int, request: Request,
                  user: dict = Depends(require_admin)):
    ip = client_ip(request)
    try:
        return action_store.cancel(action_id, user, ip)
    except action_store.ActionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@router.get("/conversations/{cid}/tools")
def list_tool_calls(cid: int, user: dict = Depends(require_admin)):
    """执行轨迹：该会话的工具调用记录（含待确认、已完成、失败）。"""
    _get_conversation(cid)
    return action_store.list_calls(cid)


# ---------- SSE 流式聊天 ----------

def _upstream_stream(messages: list[dict]):
    """旧通道（AGENT_ENABLED=0）：流式取文本。

    产出的结构与 Agent 通道保持一致：正常 {"delta": 文本}，
    失败 {"type":"error","kind":...,"message":...} —— 让前端只维护一套渲染逻辑，
    也避免错误文案混进助手正文被落库。
    """
    cfg = config_store.effective()
    if not cfg.base_url:
        yield {"type": "error", "kind": "config",
               "message": "未配置模型服务地址：请在「AI 模型配置」中填写 Base URL"}
        return
    url = engine.endpoint_url(cfg.base_url, "/chat/completions")
    payload = {
        "model": cfg.model,
        "messages": messages,
        "stream": True,
    }
    req = engine.build_request(url, payload, cfg.api_key)   # 密钥为空时不发 Authorization
    host = cfg.base_url.split("//")[-1].split("/")[0]
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    chunk = json.loads(data)
                    delta = chunk["choices"][0].get("delta", {}).get("content")
                except (ValueError, KeyError, IndexError):
                    continue
                if delta:
                    yield {"delta": delta}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        yield {"type": "error", "kind": "upstream",
               "message": f"模型服务返回错误 {exc.code}（{host}）：{detail}"}
    except urllib.error.URLError as exc:
        yield {"type": "error", "kind": "network",
               "message": f"无法连接模型服务 {host}：{exc.reason}"}
    except (TimeoutError, OSError) as exc:
        yield {"type": "error", "kind": "network",
               "message": f"模型服务连接异常（{host}）：{type(exc).__name__}"}


@router.post("/chat")
def chat(body: ChatBody, request: Request, user: dict = Depends(require_admin)):
    # 密钥可以不配置（vLLM / SGLang / 内网服务常无鉴权）；地址与模型名必需。
    # 每次请求重新解析：后台「保存并启用」后立即生效，无需重启。
    active = config_store.effective()
    if not active.base_url or not active.model:
        raise HTTPException(
            status_code=503,
            detail="AI 服务未配置：请在「AI 模型配置」中填写 Base URL 与模型名称，"
                   "或在 .env 中设置 AI_BASE_URL / AI_MODEL（AI_API_KEY 可留空）")
    ip = client_ip(request)
    if rate_hit(f"aichat:{user['username']}:{ip}",
                settings.AI_RATE_WINDOW, settings.AI_RATE_MAX):
        raise HTTPException(status_code=429, detail="AI 请求太频繁，请一分钟后再试")

    _get_conversation(body.conversation_id)
    content = body.content.strip()
    conn = db.conn()
    for attempt in (1, 2):
        try:
            conn.execute(
                "INSERT INTO ai_messages (conversation_id, role, content) VALUES (?,?,?)",
                (body.conversation_id, "user", content[:MAX_CONTENT]))
            break
        except sqlite3.OperationalError:
            # 写锁竞争（Agent 线程池与请求线程并发写 WAL）：回滚残留事务后重试一次
            conn.rollback()
            if attempt == 2:
                raise HTTPException(status_code=503, detail="数据库繁忙，请稍后重试")
            time.sleep(0.3)
    # 首条消息自动作为会话标题
    title_row = conn.execute(
        "SELECT title FROM ai_conversations WHERE id = ?", (body.conversation_id,)).fetchone()
    if title_row and title_row["title"] == "新的对话":
        conn.execute("UPDATE ai_conversations SET title = ? WHERE id = ?",
                     (content[:60], body.conversation_id))
    history = conn.execute(
        "SELECT role, content FROM ai_messages WHERE conversation_id = ?"
        " ORDER BY id DESC LIMIT ?", (body.conversation_id, MAX_HISTORY)).fetchall()
    conn.execute("UPDATE ai_conversations SET updated_at=datetime('now','localtime') WHERE id=?",
                 (body.conversation_id,))
    conn.commit()

    upstream_messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    upstream_messages += [{"role": r["role"], "content": r["content"]}
                          for r in reversed(history)]

    conversation_id = body.conversation_id

    # Agent 模式：注入工具 schema 与工具调用循环；关闭后退化为纯文本聊天
    agent_on = settings.AGENT_ENABLED and bool(registry.names())
    if agent_on:
        upstream_messages = context.build_messages(list(reversed(history)), registry.names())

    def event_stream():
        full: list[str] = []
        yield engine.sse({"ok": True, "conversation_id": conversation_id})
        try:
            if agent_on:
                yield from engine.agent_stream(conversation_id, user, ip, upstream_messages, full)
            else:
                for evt in _upstream_stream(upstream_messages):
                    if "delta" in evt:
                        full.append(evt["delta"])
                        yield engine.sse({"delta": evt["delta"]})
                    else:
                        yield engine.sse(evt)     # 独立错误事件，不落库
        finally:
            text = "".join(full)
            if text.strip():
                c = db.conn()
                c.execute(
                    "INSERT INTO ai_messages (conversation_id, role, content) VALUES (?,?,?)",
                    (conversation_id, "assistant", text[:MAX_CONTENT * 2]))
                c.execute("UPDATE ai_conversations SET updated_at=datetime('now','localtime') WHERE id=?",
                          (conversation_id,))
                c.commit()
            audit_log("ai-chat", f"conv={conversation_id} chars={len(text)}",
                      ip, user=user["username"])
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
