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
from app.modules.ai import config_store, context, engine, personas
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
    content: str = Field(default="", max_length=MAX_CONTENT)
    # 重新生成：指向要重做的那条助手消息。给了它就**不新增用户消息**，
    # 而是删掉这条及其之后的全部消息，用原来那一轮的用户消息重新请求。
    regenerate_message_id: int = Field(default=0, ge=0)


class ProactiveBody(BaseModel):
    event_id: int = Field(ge=1)


class PersonaBody(BaseModel):
    name: str = Field(default="", max_length=60)
    system_prompt: str = Field(default="", max_length=4000)
    tool_allowlist: str = Field(default="", max_length=1000)


class PersonaAssignBody(BaseModel):
    persona_id: int = Field(default=0, ge=0)


def _resolve_regenerate(conn, cid: int, mid: int) -> tuple[int, int]:
    """把 `regenerate_message_id` 解析成 (目标助手消息 id, 该轮用户消息 id)。

    为什么允许"目标不存在"：用户连点两下时，第一次请求已经把那条旧助手消息
    删掉并重新生成；第二次请求带的是旧 id。这时退化成"最后一条助手消息"，
    结果仍是"这一轮只有 1 条回复"，而不是给用户一个 404。
    """
    row = conn.execute("SELECT id, role, origin FROM ai_messages WHERE id = ? AND conversation_id = ?",
                       (int(mid), int(cid))).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT id, role, origin FROM ai_messages WHERE conversation_id = ? AND role = 'assistant'"
            " AND COALESCE(origin, '') <> 'proactive' ORDER BY id DESC LIMIT 1",
            (int(cid),)).fetchone()
        if row is None:
            raise HTTPException(status_code=400, detail="没有可以重新生成的回复")
    if row["role"] != "assistant":
        raise HTTPException(status_code=400, detail="只能重新生成助手消息")
    if (row["origin"] or "") == "proactive":
        # 主动消息重生成会再烧一次模型调用，而且它本来就"一次性"，不给这个入口
        raise HTTPException(status_code=400, detail="主动消息不支持重新生成")
    # 重生成是"截断该轮并重写"，不是"原地替换一条"。若目标后面还有消息，
    # 直接执行会把后续轮次一起删掉——历史对话里的每一条都有重新生成按钮，
    # 点旧消息造成整段对话消失属于数据丢失，必须在服务端挡住。
    later = conn.execute(
        "SELECT COUNT(*) AS n FROM ai_messages WHERE conversation_id = ? AND id > ?",
        (int(cid), int(row["id"]))).fetchone()["n"]
    if later:
        raise HTTPException(status_code=400, detail="只能重新生成最后一条回复")
    target = int(row["id"])
    turn = conn.execute(
        "SELECT MAX(id) AS m FROM ai_messages WHERE conversation_id = ? AND role = 'user' AND id < ?",
        (int(cid), target)).fetchone()
    turn_user = int((turn["m"] if turn else 0) or 0)
    if turn_user <= 0:
        raise HTTPException(status_code=400, detail="找不到这条回复对应的用户消息")
    return target, turn_user


def _get_conversation(cid: int):
    row = db.conn().execute("SELECT * FROM ai_conversations WHERE id = ?", (cid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="对话不存在")
    return row


# ---------- 会话 CRUD ----------

@router.get("/conversations")
def list_conversations(user: dict = Depends(require_admin)):
    rows = db.conn().execute(
        """SELECT c.id, c.title, c.created_at, c.updated_at, c.persona_id,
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


# ---------- 智能体角色（S3 增量6：persona CRUD + 会话指派） ----------

@router.get("/personas/tools")
def list_persona_tools(user: dict = Depends(require_admin)):
    """persona 工具候选集 = 当前暴露集（供管理页勾选）。"""
    return registry.names()


@router.get("/personas")
def list_personas(user: dict = Depends(require_admin)):
    return personas.list_personas()


@router.post("/personas")
def create_persona(body: PersonaBody, request: Request, user: dict = Depends(require_admin)):
    try:
        p = personas.create_persona(body.name, body.system_prompt, body.tool_allowlist,
                                    user=user["username"], ip=client_ip(request))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "persona": p}


@router.put("/personas/{pid}")
def update_persona(pid: int, body: PersonaBody, request: Request, user: dict = Depends(require_admin)):
    try:
        p = personas.update_persona(pid, name=body.name, system_prompt=body.system_prompt,
                                    tool_allowlist=body.tool_allowlist,
                                    user=user["username"], ip=client_ip(request))
    except KeyError:
        raise HTTPException(status_code=404, detail="角色不存在")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "persona": p}


@router.delete("/personas/{pid}")
def delete_persona(pid: int, request: Request, user: dict = Depends(require_admin)):
    try:
        personas.delete_persona(pid, user=user["username"], ip=client_ip(request))
    except KeyError:
        raise HTTPException(status_code=404, detail="角色不存在")
    return {"ok": True, "deleted": pid}


@router.put("/conversations/{cid}/persona")
def set_conversation_persona(cid: int, body: PersonaAssignBody, request: Request,
                             user: dict = Depends(require_admin)):
    try:
        personas.assign_persona(cid, body.persona_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="对话或角色不存在")
    return {"ok": True, "conversation_id": cid, "persona_id": body.persona_id}


@router.post("/conversations/{cid}/proactive")
def inject_proactive(cid: int, body: ProactiveBody, request: Request,
                     user: dict = Depends(require_admin)):
    """把一条已完成文字生成的主动事件写进对话流（P3.0 S4）。

    为什么要落 `ai_messages` 而不是让前端自己塞一条假消息：
    刷新页面后这条消息必须还在，且必须能区分它不是"回答"——所以
    `origin='proactive'` + `event_id` 入库，前端只负责加一个「主动」标签。

    幂等：同一个 `event_id` 重复调用只返回已有那条（`duplicate=True`），
    不会在对话里堆出第二条；调用成功后顺手 ack 事件，避免轮询再次投递。
    """
    _get_conversation(cid)
    from app.modules.assistant import events as assistant_events

    uid = int((user or {}).get("id") or 0)
    event = assistant_events.get(uid, int(body.event_id))
    if event is None:
        raise HTTPException(status_code=404, detail="事件不存在")

    conn = db.conn()
    existing = conn.execute(
        "SELECT id, content FROM ai_messages WHERE conversation_id = ? AND event_id = ?"
        " AND origin = 'proactive' ORDER BY id LIMIT 1", (int(cid), int(body.event_id))).fetchone()
    if existing is not None:
        assistant_events.ack(uid, int(body.event_id))
        return {"ok": True, "duplicate": True,
                "message": {"id": int(existing["id"]), "role": "assistant",
                            "content": existing["content"], "origin": "proactive",
                            "event_id": int(body.event_id)}}

    text = (event.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="该事件还没有可显示的文字")

    # 同文去重：主动事件按 event_id 幂等，但同一段提醒文本可能被调度器
    # 反复生成、每次带新的 event_id。90 分钟内已发过同样内容就不再堆一条，
    # 否则对话流里会出现连续 5 条一模一样的「主动」消息。
    recent = conn.execute(
        "SELECT id, content FROM ai_messages WHERE conversation_id = ? AND origin = 'proactive'"
        " AND content = ? AND created_at >= datetime('now','localtime','-90 minutes')"
        " ORDER BY id DESC LIMIT 1", (int(cid), text[:MAX_CONTENT])).fetchone()
    if recent is not None:
        assistant_events.ack(uid, int(body.event_id))
        return {"ok": True, "duplicate": True,
                "message": {"id": int(recent["id"]), "role": "assistant",
                            "content": recent["content"], "origin": "proactive",
                            "event_id": int(body.event_id)}}
    cur = conn.execute(
        "INSERT INTO ai_messages (conversation_id, role, content, origin, event_id)"
        " VALUES (?, 'assistant', ?, 'proactive', ?)",
        (int(cid), text[:MAX_CONTENT], int(body.event_id)))
    conn.execute("UPDATE ai_conversations SET updated_at=datetime('now','localtime') WHERE id=?",
                 (int(cid),))
    conn.commit()
    assistant_events.ack(uid, int(body.event_id))
    audit_log("ai-chat-proactive", f"conv={cid} event={body.event_id}",
              client_ip(request), user=user["username"])
    return {"ok": True, "duplicate": False,
            "message": {"id": int(cur.lastrowid), "role": "assistant", "content": text,
                        "origin": "proactive", "event_id": int(body.event_id)},
            "event": event}


@router.get("/conversations/{cid}/messages")
def list_messages(cid: int, user: dict = Depends(require_admin)):
    """历史消息。助手消息会带上该轮的工具调用轨迹（刷新后也能看到"做了什么"）。

    归属规则：一次运行 = 用户消息 + 若干工具调用 + 一条助手消息，
    因此把"上一条助手消息之后、这一条助手消息之前"的工具调用归给当前这条。
    """
    _get_conversation(cid)
    conn = db.conn()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, role, content, created_at, origin, event_id FROM ai_messages"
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
    conn = db.conn()
    regen = int(body.regenerate_message_id or 0)
    turn_user = 0
    if regen:
        target, turn_user = _resolve_regenerate(conn, body.conversation_id, regen)
        # 删掉这条助手消息及其之后的一切（含可能的半截回复），历史截止到用户那一轮
        conn.execute("DELETE FROM ai_messages WHERE conversation_id = ? AND id >= ?",
                     (body.conversation_id, target))
        conn.commit()
        content = ""
        audit_log("ai-chat-regenerate", f"conv={body.conversation_id} message={target}",
                  ip, user=user["username"])
    else:
        content = (body.content or "").strip()
        if not content:
            raise HTTPException(status_code=400, detail="消息不能为空")
    if not regen:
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

    # P3.0：只注入用户**确认过**的记忆（active），reply_style 影响措辞；
    # 读取失败一律按"无记忆 + 默认风格"降级，绝不因为个性化把聊天打挂。
    try:
        from app.modules.assistant import memory as assistant_memory
        from app.modules.assistant import settings_store as assistant_settings
        memos = assistant_memory.prompt_items(int(user["id"]))
        style = str(assistant_settings.get(int(user["id"])).get("reply_style") or "concise")
    except Exception:                                    # noqa: BLE001
        memos, style = [], "concise"

    conversation_id = body.conversation_id

    # Agent 模式：注入工具 schema 与工具调用循环；关闭后退化为纯文本聊天。
    # 先定 agent_on 再组系统提示：纯文本模式没有工具执行循环，
    # 若仍把工具名写进提示词，模型会以为自己能查库/写入并声称已执行。
    agent_on = settings.AGENT_ENABLED and bool(registry.names())
    tool_names = registry.names() if agent_on else []
    # S3 增量6：会话绑定 persona 时，工具子集取 persona ∩ 暴露集（空 allowlist=全部），
    # 角色系统提示 prepend 为独立 system 消息；persona 读取失败按无角色降级，绝不打挂聊天。
    persona = None
    prow = conn.execute("SELECT persona_id FROM ai_conversations WHERE id = ?",
                       (body.conversation_id,)).fetchone()
    if prow and prow["persona_id"]:
        try:
            persona = personas.get_persona(int(prow["persona_id"]))
        except KeyError:
            persona = None
    if agent_on and persona:
        tool_names = personas.effective_tools(persona)
    upstream_messages = context.build_messages(list(reversed(history)), tool_names,
                                               memories=memos, reply_style=style)
    if persona and (persona["system_prompt"] or "").strip():
        upstream_messages = [{"role": "system", "content": persona["system_prompt"].strip()}] \
                            + upstream_messages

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
                if turn_user:
                    # 重新生成的自愈：这一轮之后只允许存在 1 条助手消息。
                    # 连点/并发时两个流都会走到这里，后到的先把先到的删掉再写，
                    # 最终状态永远是"该轮 1 条回复"。
                    c.execute("DELETE FROM ai_messages WHERE conversation_id = ? AND id > ?",
                              (conversation_id, turn_user))
                c.execute(
                    "INSERT INTO ai_messages (conversation_id, role, content, origin)"
                    " VALUES (?,?,?, 'assistant')",
                    (conversation_id, "assistant", text[:MAX_CONTENT * 2]))
                c.execute("UPDATE ai_conversations SET updated_at=datetime('now','localtime') WHERE id=?",
                          (conversation_id,))
                c.commit()
            audit_log("ai-chat", f"conv={conversation_id} chars={len(text)}",
                      ip, user=user["username"])
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
