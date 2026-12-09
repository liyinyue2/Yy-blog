"""P3.0 S3 · 通道契约（后端收件箱 + 前端状态机/轮询源码契约）。

前端没有单测框架，也不允许加依赖，所以这里做两件事：

1. **后端契约**：直接对 `assistant/events.py` 与 `router.py` 断言收件箱的
   字段、状态过滤、条数上限、after 游标、ack 语义、以及六个端点都挂了
   `require_admin`（未鉴权必然 401 的结构性证据）；
2. **前端源码契约**：把「8 态、优先级、谁能自动回落、请求会话独占、45s 轮询、
   退避上限、visibilitychange、会话标识、show_bubble 只 ack 不弹、allowlist
   与后端一致」这些**规则**从 JS 源码里读出来校验 —— 规则写错时立刻红，
   不必等人工点界面。

用法：.venv/Scripts/python.exe tests/test_p30_inbox_contract.py
"""
import inspect
import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-inbox-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"
for _key in ("AI_BASE_URL", "AI_API_KEY", "AI_MODEL"):
    os.environ.pop(_key, None)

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
            print("拒绝执行：该用例会写 assistant_events，必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            sys.exit(2)


_guard_real_database()

from fastapi import HTTPException                                          # noqa: E402
from fastapi import params as fastapi_params                                # noqa: E402

from app.core.database import db                                            # noqa: E402
from app.modules.assistant import context as asst_context                   # noqa: E402
from app.modules.assistant import events as asst_events                     # noqa: E402
from app.modules.assistant import router as asst_router                     # noqa: E402
from app.scripts.migrate_v2 import run as migrate                           # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
passed = 0
failed = 0

SRC = REPO / "frontend" / "src"
FILES = {
    "status": SRC / "assistant" / "status.js",
    "machine": SRC / "assistant" / "state-machine.js",
    "events": SRC / "assistant" / "events.js",
    "context": SRC / "assistant" / "context.js",
    "session": SRC / "assistant" / "session.js",
    "dock": SRC / "assistant" / "AssistantDock.vue",
    "panel": SRC / "assistant" / "AiAssistantPanel.vue",
    "bubble": SRC / "assistant" / "AssistantBubble.vue",
    "orb": SRC / "assistant" / "AssistantOrb.vue",
    "quick": SRC / "assistant" / "quickActions.js",
    "client": SRC / "api" / "client.js",
    "chat": SRC / "space" / "SpaceAiChat.vue",
    "settings": SRC / "assistant" / "AssistantSettings.vue",
    "memory_ui": SRC / "assistant" / "AssistantMemory.vue",
}


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def src(key: str) -> str:
    return FILES[key].read_text(encoding="utf-8", errors="replace")


def main() -> int:
    db.init()
    migrate(quiet=True)
    conn = db.conn()
    conn.execute("INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
                 " VALUES (1,'admin','x','admin', datetime('now','localtime'))")
    conn.commit()

    # ================= 后端契约 =================
    payload = {"open_todos": 2, "due_today": 1, "overdue": 0}
    made = []
    for i in range(7):
        r = asst_events.emit(1, "todo_insight", scope=f"page:space-todos:{i}",
                             window=f"day:{i}", payload=payload)
        if r["skipped"] == "":
            made.append(int(r["event"]["id"]))
        # 把已就绪事件的时间往前挪，模拟"时间过去了"：
        # 否则第 2 条起会被"全局最小间隔 90s"挡住，测不到 5 条上限
        conn.execute("UPDATE assistant_events SET ready_at = datetime('now','localtime','-120 seconds')"
                     " WHERE ready_at <> ''")
        conn.commit()
    items = asst_events.inbox(1)["items"]
    check("后端：inbox 最多返回 5 条", len(items) == 5, f"n={len(items)} made={len(made)}")
    check("后端：item 字段齐全（id/kind/priority/text/text_source/payload/action/created_at）",
          set(items[0]) >= {"id", "kind", "priority", "text", "text_source", "payload",
                            "action", "created_at"}, str(sorted(items[0])))
    check("后端：只返回 status='ready'（new/claiming 不外泄）",
          all(i["status"] == "ready" for i in items))
    check("后端：按 id 升序", [i["id"] for i in items] == sorted(i["id"] for i in items))

    last = items[-1]["id"]
    asst_events.ack(1, last)
    after_items = asst_events.inbox(1, after=last)["items"]
    check("后端：after 游标推进（after=最后一条 id → 不再返回它）",
          all(i["id"] != last for i in after_items), str([i['id'] for i in after_items]))
    acked = conn.execute("SELECT status, seen_at FROM assistant_events WHERE id=?",
                         (last,)).fetchone()
    check("后端：ack 后 status='seen' 且写了 seen_at",
          acked["status"] == "seen" and acked["seen_at"] != "", str(dict(acked)))

    # ack 幂等（路由层语义）：连调两次都 200，不存在/跨用户才是 404
    def ack_code(event_id, user):
        try:
            asst_router.ack_event(event_id, user)
            return 200
        except HTTPException as exc:
            return int(exc.status_code)

    check("后端：ack 连调两次都是 200（幂等，两个标签页轮询不打架）",
          ack_code(last, USER) == 200 and ack_code(last, USER) == 200,
          f"{ack_code(last, USER)}/{ack_code(last, USER)}")
    check("后端：ack 不存在的 id → 404", ack_code(999999, USER) == 404)
    check("后端：跨用户 ack → 404", ack_code(last, {"id": 2, "username": "t2", "role": "admin"}) == 404)

    # status='new' 的事件不进 inbox（偏好关闭导致没生成文字）
    # 关掉总开关：promote() 不会去"补生成"它，这样断言只依赖状态过滤本身
    conn.execute("INSERT OR REPLACE INTO assistant_settings (user_id, proactive_enabled)"
                 " VALUES (1, 0)")
    conn.execute("INSERT INTO assistant_events (user_id, kind, scope, window, dedup_key,"
                 " status, created_at) VALUES (1,'daily_brief','page:x','day:x','k-new',"
                 " 'new', datetime('now','localtime'))")
    conn.commit()
    new_id = conn.execute("SELECT id FROM assistant_events WHERE dedup_key='k-new'"
                          ).fetchone()["id"]
    check("后端：status='new' 的事件不出现在 inbox",
          all(i["id"] != new_id for i in asst_events.inbox(1)["items"]))
    conn.execute("UPDATE assistant_settings SET proactive_enabled = 1 WHERE user_id = 1")
    conn.commit()

    # 六个端点都挂 require_admin（未鉴权 → 401 的结构性证据）
    eps = [asst_router.report_context, asst_router.get_inbox, asst_router.ack_event,
           asst_router.dismiss_event, asst_router.get_settings, asst_router.put_settings]
    guarded = []
    for fn in eps:
        dep = inspect.signature(fn).parameters["user"].default
        guarded.append(isinstance(dep, fastapi_params.Depends))
    check("后端：6 个端点全部 require_admin（user: Depends）", all(guarded), str(guarded))

    # ================= 前端：8 态与优先级 =================
    machine = src("machine")
    states = re.findall(r"'([a-z]+)'", re.search(r"export const STATES = \[(.*?)\]", machine, re.S).group(1))
    check("前端：8 态枚举完整",
          states == ["idle", "listening", "thinking", "responding", "success", "error",
                     "greeting", "notification"], str(states))
    prio_block = re.search(r"PRIORITY = \{(.*?)\}", machine, re.S).group(1)
    prio = dict(re.findall(r"(\w+):\s*(\d+)", prio_block))
    check("前端：优先级 error > responding > thinking > listening > notification > greeting > success > idle",
          int(prio["error"]) > int(prio["responding"]) > int(prio["thinking"]) >
          int(prio["listening"]) > int(prio["notification"]) > int(prio["greeting"]) >
          int(prio["success"]) > int(prio["idle"]), str(prio))
    auto = re.search(r"AUTO_RESET_MS = \{(.*?)\}", machine, re.S).group(1)
    check("前端：只有 success/error 有自动回落（greeting/notification 没有）",
          "success" in auto and "error" in auto
          and "greeting" not in auto and "notification" not in auto, auto.strip())

    status_src = src("status")
    pulse = re.search(r"pulse\(\) \{(.*?)\n  \},", status_src, re.S).group(1)
    check("前端：pulse() 内部映射到 responding（保留旧名不动 10 处调用）",
          "set('responding')" in pulse, pulse.strip()[:120])
    check("前端：status.js 只有一个 setTimeout（就是自动回落，没有伪造思考的定时器）",
          status_src.count("setTimeout(") == 1, str(status_src.count("setTimeout(")))
    check("前端：自动回落前复核当前状态（不越权改写）",
          "canResetToIdle" in status_src)
    check("前端：请求会话标记存在（beginRequest/endRequest/isRequestSession）",
          all(k in status_src for k in ("beginRequest", "endRequest", "isRequestSession")))
    check("前端：greeting/notification 在请求会话期间不得抢状态",
          re.search(r"greeting\(\) \{\s*if \(state\.requestSession\) return false", status_src)
          is not None)
    # 会话开始/结束必须能 force 抢占：success 的优先级最低，不 force 就永远
    # 显示不出"完成"，球会卡在 responding（这条是用真实模块跑 8 态序列时抓出来的）
    forced = {name: re.search(r"set\('%s',\s*\{\s*force:\s*true" % name, status_src) is not None
              for name in ("listening", "success", "error", "idle")}
    check("前端：会话开始/收尾状态带 force（listening/success/error/idle）",
          all(forced.values()), str(forced))

    # ================= 前端：轮询 =================
    ev = src("events")
    check("前端：轮询基础间隔 45s", "POLL_MS = 45000" in ev)
    check("前端：退避上限 5 分钟", "MAX_BACKOFF_MS = 300000" in ev)
    check("前端：失败退避按 2 的幂翻倍且封顶",
          "POLL_MS * 2 ** store.failures" in ev and "Math.min(" in ev)
    check("前端：visibilitychange 暂停/恢复", "visibilitychange" in ev and "document.hidden" in ev)
    check("前端：stop() 清定时器并移除监听（卸载不残留）",
          re.search(r"export function stop\(\) \{(.*?)\n\}", ev, re.S)
          and "clearTimer()" in re.search(r"export function stop\(\) \{(.*?)\n\}", ev, re.S).group(1)
          and "removeEventListener('visibilitychange'" in ev)
    check("前端：请求会话期间只入队不展示（flush 里有 isRequestSession 短路）",
          re.search(r"if \(assistant\.isRequestSession\(\)\) return", ev) is not None)
    check("前端：show_bubble=0 时只 ack 不弹",
          re.search(r"if \(!store\.showBubble\) \{(.*?)while \(store\.queue\.length\) ack",
                    ev, re.S) is not None)
    check("前端：after 游标按 id 推进", "if (it && it.id > store.after) store.after = it.id" in ev)
    check("前端：AI 中心内事件不丢弃（转 pendingInject）",
          "pendingInject.push" in ev and "export function takePending" in ev)
    check("前端：不在前端造事件（没有任何 setInterval 造事件）", "setInterval" not in ev)

    # ================= 前端：会话标识 =================
    session_src = src("session")
    check("前端：会话标识键名 assistant-session-id",
          "SESSION_KEY = 'assistant-session-id'" in session_src)
    check("前端：用 crypto.randomUUID 生成", "crypto.randomUUID" in session_src)
    client = src("client")
    check("前端：登录成功处确保会话 id 存在",
          "ensureSession()" in client and "setTokens" in client)
    check("前端：登出清除会话 id", "clearSession()" in client and "clearTokens" in client)

    # ================= 前端：allowlist 一致 =================
    ctx_src = src("context")
    block = re.search(r"export const ROUTES = \{(.*?)\n\}", ctx_src, re.S).group(1)
    front_routes = set(re.findall(r"'([a-z-]+)':", block))
    backend_routes = set(asst_context.ROUTES)
    check("前端：route 清单是后端 allowlist 的子集（避免前端能上报、后端 400）",
          front_routes <= backend_routes, str(sorted(front_routes - backend_routes)))
    check("前端：未知 route 不发请求（unsupported_route 提前返回）",
          ctx_src.index("unsupported_route") < ctx_src.index("api('/api/assistant/context'"))
    check("前端：同一 route+实体一次会话只上报一次", "reported.has(key)" in ctx_src)
    check("前端：偏好拦截/no_entity 不永久标记已上报",
          "skipped.startsWith('preference:')" in ctx_src
          and "skipped === 'no_entity'" in ctx_src)

    # ================= 前端：气泡与清理 =================
    dock = src("dock")
    check("前端：Dock 卸载时停止轮询", "stopEvents()" in dock)
    check("前端：Dock 注册 router.afterEach 并在卸载时注销",
          "router.afterEach" in dock and "stopRouterHook()" in dock)
    check("前端：气泡挂在 Dock 层（不在页面里）", "AssistantBubble" in dock)
    bubble = src("bubble")
    check("前端：气泡带 role=status aria-live（可被读屏播报）",
          'role="status"' in bubble and 'aria-live="polite"' in bubble)
    check("前端：气泡卸下时清掉自动隐藏定时器", "onBeforeUnmount" in bubble and "clearTimeout" in bubble)
    orb = src("orb")
    preset = re.search(r"const STATUS_PRESET = \{(.*?)\n\}", orb, re.S).group(1)
    names = set(re.findall(r"^\s*(\w+):\s*\{", preset, re.M))
    check("前端：能量球 8 态预设齐全且有 speaking 别名",
          {"idle", "listening", "thinking", "responding", "success", "error",
           "greeting", "notification"} <= names and "STATUS_PRESET.speaking = STATUS_PRESET.responding" in orb,
          str(sorted(names)))

    # ================= 前端：快捷操作与重生成 =================
    quick = src("quick")
    keys = re.findall(r"key: '([a-z]+)'", quick)
    check("前端：6 条快捷操作", len(keys) == 6, str(keys))
    browser = (REPO / "tests" / "browser_check.py").read_text(encoding="utf-8")
    check("前端：browser_check 的 .sug 断言已同步为 6", "page.locator(\".sug\").count() == 6" in browser)
    chat = src("chat")
    check("前端：重生成走同一 send 管线（regenerate_message_id）",
          "regenerate_message_id: regen" in chat)
    check("前端：主动消息没有重新生成按钮",
          "m.origin !== 'proactive'" in chat and 'class="regen-link"' in chat)
    check("前端：只有最后一条回复可重新生成（避免截断后续对话）",
          "isLastMessage(m)" in chat and "class=\"regen-link\"" in chat)
    check("前端：主动消息有「主动」标记", 'class="origin-tag"' in chat and ">主动<" in chat.replace(" ", ""))
    check("前端：发消息时进入/退出请求会话",
          "assistant.beginRequest()" in chat and "assistant.endRequest()" in chat)

    # ================= 前端：S5 设置面板 / 记忆 / 不再提醒 =================
    settings_ui = src("settings")
    fields = ["proactive_enabled", "greeting_enabled", "task_reminders",
              "project_risk_reminders", "completion_feedback", "frequency",
              "dnd_start", "dnd_end", "show_bubble", "reply_style"]
    check("前端：设置面板覆盖 10 项",
          all(f in settings_ui for f in fields), str([f for f in fields if f not in settings_ui]))
    check("前端：有改动才亮保存（dirty 判定 + 未保存提示）",
          "const dirty = computed" in settings_ui
          and ':disabled="!dirty || saving"' in settings_ui
          and "有未保存的修改" in settings_ui)
    check("前端：免打扰用 time 选择器并提示\"起止相同=关闭\"",
          'type="time"' in settings_ui and "起止相同" in settings_ui)
    check("前端：设置入口收进 Dock 面板（AiAssistantPanel）",
          "AiAssistantPanel" in dock and "AssistantSettings" in src("panel"))
    mem_ui = src("memory_ui")
    check("前端：记忆面板有 确认/忽略/编辑/删除 四个动作",
          all(k in mem_ui for k in ("'confirm'", "'reject'", "saveEdit", "DELETE")))
    check("前端：气泡有「这类不再提醒」次级操作",
          "这类不再提醒" in bubble and "muteKind" in bubble)
    ev2 = src("events")
    check("前端：muteKind 按 kind 映射到设置开关",
          "KIND_SWITCH" in ev2 and "completion_feedback" in ev2
          and "project_risk_reminders" in ev2 and "task_reminders" in ev2)
    check("前端：关掉总开关就停轮询并 ack 掉已入队未展示的",
          "export function applySettings" in ev2
          and "while (store.queue.length) ack(store.queue.shift().id)" in ev2
          and "store.running = false" in ev2)
    check("前端：重新开启总开关会恢复轮询（无需刷新）",
          "else if (!store.running && isAuthed())" in ev2
          and "bindVisibility()" in ev2 and "schedule(0)" in ev2)
    check("前端：对话流有记忆候选卡（独立于写操作确认状态机）",
          'class="mem-card"' in chat and "confirmMemory" in chat
          and "memories/candidates" in chat)

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
