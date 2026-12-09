"""P3.0 S4 · 重新生成与主动消息注入（自建临时库，不碰真实数据）。

覆盖：
1. 重新生成删掉旧助手消息、**不新增 user 消息**，该轮仍只有 1 条助手消息；
2. 连点 3 次（带同一个旧 id）仍只有 1 条该轮助手消息，消息总数不变；
3. 目标不是助手消息 → 400；`origin='proactive'` → 400（不给重生成入口）；
4. 目标不存在 → 退化为"最后一条助手消息"，不 404；
5. 普通 chat 行为不变（user + assistant + 首条自动标题）；
6. 更早轮次的待确认动作不被重生成误删（确认卡流程不受影响）；
7. `POST /conversations/{cid}/proactive` 幂等（同 event_id 只落 1 条）且 origin='proactive'，
   并把事件 ack 掉；跨用户 event_id → 404。

上游一律打桩（`_upstream_stream`），不联网；`AGENT_ENABLED` 临时关掉走纯文本通道。

用法：.venv/Scripts/python.exe tests/test_p30_chat_regenerate.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-regen-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"
# chat() 的前置检查要求"有 base_url 与 model"；给一对占位值，上游本身已被打桩
os.environ["AI_BASE_URL"] = "http://stub.invalid/v1"
os.environ["AI_MODEL"] = "stub-model"

sys.path.insert(0, str(REPO))

from app.core.config import settings                                       # noqa: E402


# ---------- 硬闸门：真实库一律拒绝执行 ----------
_REAL_DATA = (REPO / "data").resolve()


def _resolve_variants(p: Path) -> list:
    out = []
    for base in (Path.cwd(), REPO):
        cand = (p if p.is_absolute() else base / p).resolve()
        if cand not in out:
            out.append(cand)
    return out


def _guard_real_database() -> None:
    for cand in _resolve_variants(Path(settings.DATABASE_DIR)):
        if cand == _REAL_DATA or _REAL_DATA in cand.parents:
            print("拒绝执行：该用例会写 ai_messages，必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            sys.exit(2)


_guard_real_database()

from fastapi import HTTPException                                          # noqa: E402

from app.core.database import db                                           # noqa: E402
from app.modules.ai import actions as action_store                         # noqa: E402
from app.modules.ai import router as ai_router                             # noqa: E402
from app.modules.assistant import events as assistant_events               # noqa: E402
from app.scripts.migrate_v2 import run as migrate                          # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
USER_B = {"id": 2, "username": "tester", "role": "admin"}
passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


class FakeRequest:
    class _Client:
        host = "127.0.0.1"

    client = _Client()
    headers = {}


def drain(resp) -> list:
    """消费 StreamingResponse（同步生成器）——不发给真实客户端，只为跑完 finally。"""
    out = []
    it = resp.body_iterator
    if hasattr(it, "__aiter__"):
        async def run():
            async for chunk in it:
                out.append(chunk)

        asyncio.run(run())
    else:
        for chunk in it:
            out.append(chunk)
    return out


def messages_of(cid: int) -> list:
    return [dict(r) for r in db.conn().execute(
        "SELECT id, role, content, origin, event_id FROM ai_messages"
        " WHERE conversation_id = ? ORDER BY id", (cid,)).fetchall()]


def chat(cid: int, content: str = "", regenerate: int = 0):
    body = ai_router.ChatBody(conversation_id=cid, content=content,
                              regenerate_message_id=regenerate)
    return ai_router.chat(body, FakeRequest(), USER)


def new_conversation(title: str = "重生成用例") -> int:
    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO ai_conversations (title, created_at, updated_at)"
        " VALUES (?, datetime('now','localtime'), datetime('now','localtime'))", (title,))
    conn.commit()
    return int(cur.lastrowid)


def main() -> int:
    db.init()
    migrate(quiet=True)
    conn = db.conn()
    for uid, name in ((1, "admin"), (2, "tester")):
        conn.execute("INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
                     " VALUES (?,?,?, 'admin', datetime('now','localtime'))", (uid, name, "x"))
    conn.commit()

    # 打桩：不走 agent、不走真实上游
    settings.AGENT_ENABLED = False
    counter = {"n": 0}
    captured: dict = {}
    original = ai_router._upstream_stream

    def fake_stream(_messages):
        counter["n"] += 1
        captured["messages"] = _messages
        yield {"delta": f"第 {counter['n']} 次回复"}

    ai_router._upstream_stream = fake_stream

    try:
        # ---------- ⑤ 普通 chat 行为不变 ----------
        cid = new_conversation("新的对话")
        drain(chat(cid, "第一次提问"))
        rows = messages_of(cid)
        title = conn.execute("SELECT title FROM ai_conversations WHERE id=?", (cid,)).fetchone()["title"]
        check("⑤ 普通 chat：user + assistant 各 1 条",
              [r["role"] for r in rows] == ["user", "assistant"], str([r["role"] for r in rows]))
        check("⑤b 首条消息自动作为会话标题", title == "第一次提问", title)
        prompt = (captured.get("messages") or [{}])[0].get("content") or ""
        check("⑤c AGENT_ENABLED=0 时系统提示不宣称有工具",
              "只读工具：（无）" in prompt and "当前未开放写入工具" in prompt, prompt[:160])

        # 第二轮（用于后面的"更早轮次"检查）
        drain(chat(cid, "第二次提问"))
        rows = messages_of(cid)
        first_turn_action = action_store.create_pending(
            cid, "call_early", "create_todo", {"content": "早期动作"}, USER)
        check("准备：更早轮次存在一条待确认动作",
              first_turn_action["status"] == "pending", str(first_turn_action))

        user2 = [r for r in rows if r["role"] == "user"][1]
        assistant2 = [r for r in rows if r["role"] == "assistant"][1]
        before_ids = [r["id"] for r in rows]
        before_users = len([r for r in rows if r["role"] == "user"])

        # ---------- ① 重新生成：删旧、不加新 user ----------
        drain(chat(cid, regenerate=assistant2["id"]))
        rows = messages_of(cid)
        after_users = len([r for r in rows if r["role"] == "user"])
        tail = [r for r in rows if r["id"] > user2["id"]]
        check("① 重新生成后 user 消息条数不变（不新增用户消息）",
              after_users == before_users, f"{before_users} → {after_users}")
        check("①b 该轮只有 1 条助手消息", len(tail) == 1, str([r['role'] for r in tail]))
        check("①c 旧助手消息已被删除", all(r["id"] != assistant2["id"] for r in rows),
              str([r["id"] for r in rows]))
        check("①d 消息总数不变（1 换 1）", len(rows) == len(before_ids),
              f"{len(before_ids)} → {len(rows)}")
        print(f"      重生成前 id={before_ids} → 之后 id={[r['id'] for r in rows]}")

        # ---------- ② 连点 3 次（都带最初那个旧 id） ----------
        for _ in range(3):
            drain(chat(cid, regenerate=assistant2["id"]))
        rows = messages_of(cid)
        tail = [r for r in rows if r["id"] > user2["id"]]
        check("② 连点 3 次后该轮仍只有 1 条助手消息", len(tail) == 1,
              str([(r['id'], r['role']) for r in tail]))
        check("②b 连点 3 次后消息总数不变", len(rows) == len(before_ids),
              f"{len(before_ids)} → {len(rows)}")
        print(f"      连点后 id=[{', '.join(str(r['id']) for r in rows)}]")

        # ---------- ②c 重新生成更早轮次：必须拒绝，不能截断后续对话 ----------
        older = next(r for r in rows if r["role"] == "assistant")
        before_older_ids = [r["id"] for r in rows]
        code = 0
        try:
            chat(cid, regenerate=older["id"])
        except HTTPException as exc:
            code = exc.status_code
        check("②c 重新生成更早轮次 → 400 且后续消息不丢失",
              code == 400 and [r["id"] for r in messages_of(cid)] == before_older_ids,
              f"code={code}")

        # ---------- ⑥ 更早轮次的待确认动作没被删 ----------
        still = conn.execute("SELECT id, status FROM ai_tool_calls WHERE id=?",
                             (first_turn_action["id"],)).fetchone()
        check("⑥ 更早轮次的待确认动作未被重生成误删（确认卡流程不受影响）",
              still is not None and still["status"] == "pending",
              str(dict(still)) if still else "行已被删除")

        # ---------- ④ 目标不存在 → 退化为最后一条助手消息，不 404 ----------
        drain(chat(cid, regenerate=999999))
        rows = messages_of(cid)
        last = rows[-1]
        check("④ 目标 id 不存在 → 退化为最后一条助手消息（不 404）",
              last["role"] == "assistant" and last["origin"] != "proactive",
              f"last={last['role']}/{last['origin']}")

        # ---------- ③ 目标不是助手消息 / 主动消息 ----------
        code = 0
        user_row = [r for r in rows if r["role"] == "user"][-1]
        try:
            chat(cid, regenerate=user_row["id"])
        except HTTPException as exc:
            code = exc.status_code
        check("③ regenerate 指向 user 消息 → 400", code == 400, f"code={code}")

        # 造一条主动消息，确认它不可重生成
        ev = assistant_events.emit(1, "todo_insight", scope="page:space-todos",
                                   window="day:regen",
                                   payload={"open_todos": 1, "due_today": 1, "overdue": 0})
        event_id = int(ev["event"]["id"])
        injected = ai_router.inject_proactive(
            cid, ai_router.ProactiveBody(event_id=event_id), FakeRequest(), USER)
        code = 0
        try:
            chat(cid, regenerate=int(injected["message"]["id"]))
        except HTTPException as exc:
            code = exc.status_code
        check("③b origin='proactive' 不支持重新生成 → 400", code == 400, f"code={code}")

        # ---------- ⑦ 主动消息注入幂等 ----------
        again = ai_router.inject_proactive(
            cid, ai_router.ProactiveBody(event_id=event_id), FakeRequest(), USER)
        proactive_rows = [r for r in messages_of(cid) if r["origin"] == "proactive"]
        check("⑦ 同一 event_id 重复注入 → duplicate，只落 1 条",
              again["duplicate"] is True and len(proactive_rows) == 1,
              f"duplicate={again['duplicate']} rows={len(proactive_rows)}")
        check("⑦b 落库 origin='proactive' 且 event_id 正确",
              proactive_rows and proactive_rows[0]["event_id"] == event_id
              and proactive_rows[0]["role"] == "assistant",
              str(proactive_rows))
        acked = conn.execute("SELECT status FROM assistant_events WHERE id=?",
                             (event_id,)).fetchone()
        check("⑦c 注入后事件被 ack（status=seen）", acked["status"] == "seen",
              acked["status"])
        listing = ai_router.list_messages(cid, USER)
        proactive_out = [m for m in listing if m.get("origin") == "proactive"]
        check("⑦d 历史消息接口带回 origin/event_id（前端才能打「主动」标签）",
              len(proactive_out) == 1 and proactive_out[0]["event_id"] == event_id,
              str(proactive_out)[:120])

        # ---------- 跨用户 ----------
        code = 0
        try:
            ai_router.inject_proactive(cid, ai_router.ProactiveBody(event_id=event_id),
                                       FakeRequest(), USER_B)
        except HTTPException as exc:
            code = exc.status_code
        check("⑦e 别人的 event_id 注入 → 404（跨用户不可见）", code == 404, f"code={code}")
        check("⑦f 跨用户失败后没有多出消息",
              len([r for r in messages_of(cid) if r["origin"] == "proactive"]) == 1)
    finally:
        ai_router._upstream_stream = original

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
