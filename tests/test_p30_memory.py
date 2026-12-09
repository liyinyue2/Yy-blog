"""P3.0 S5 · 记忆（模型提候选 + 用户确认）与个性化设置（自建临时库）。

覆盖（对应 S5 验收 9 条）：
1. 无记忆意图关键词 → **零模型调用**（不是"调了但没用"，是一次都不发）；
2. 有候选 → 落 `pending`，且 `pending` **不进提示词**；
3. 确认 → `active`，下次组提示词时出现；
4. 忽略 → `rejected`，不再出现，也不进待确认列表；
5. 超过 8 条按"新的优先"截断，且总长 ≤400 字；
6. 含 `sk-` / `Bearer ` / `password=` 的内容一律拒绝（手工写入 400，模型候选静默丢弃）；
7. 跨用户不可见（GET 空）、不可改（PUT/DELETE 404）；
8. `reply_style` 三档系统提示文本可见地不同（贴片段）；
9. 10 项设置 PUT/GET 往返一致；`proactive_enabled=0` 时 `emit` 不产生任何事件。

上游一律打桩（替换 `analyst.analyze`），不联网。

用法：.venv/Scripts/python.exe tests/test_p30_memory.py
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-memory-"))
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
            print("拒绝执行：该用例会写 assistant_memories / assistant_events，必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            sys.exit(2)


_guard_real_database()

from fastapi import HTTPException                                          # noqa: E402

from app.core.database import db                                           # noqa: E402
from app.modules.ai import analyst, context as ai_context                   # noqa: E402
from app.modules.assistant import events as asst_events                     # noqa: E402
from app.modules.assistant import memory as asst_memory                     # noqa: E402
from app.modules.assistant import router as asst_router                     # noqa: E402
from app.modules.assistant import settings_store                            # noqa: E402
from app.scripts.migrate_v2 import run as migrate                           # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
USER_B = {"id": 2, "username": "tester", "role": "admin"}
TOOLS = ["list_todos", "get_weekly_report"]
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


def count_mem(where="1=1", params=()) -> int:
    return db.conn().execute(
        f"SELECT COUNT(*) AS n FROM assistant_memories WHERE {where}", params).fetchone()["n"]


def count_events() -> int:
    return db.conn().execute("SELECT COUNT(*) AS n FROM assistant_events").fetchone()["n"]


def prompt_of(style="concise") -> str:
    return ai_context.build_system_prompt(TOOLS, asst_memory.prompt_items(1), style)


def main() -> int:
    db.init()
    migrate(quiet=True)
    conn = db.conn()
    for uid, name in ((1, "admin"), (2, "tester")):
        conn.execute("INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
                     " VALUES (?,?,?, 'admin', datetime('now','localtime'))", (uid, name, "x"))
    conn.commit()

    calls = {"n": 0}
    original = analyst.analyze
    payload_json = ('{"items":[{"kind":"nickname","content":"以后叫我阿远"},'
                    '{"kind":"plan_pref","content":"偏好晚上做需要专注的事"}]}')

    def fake_analyze(kind, payload, prompt_hint="", fallback="", timeout=0, system=""):
        calls["n"] += 1
        return {"text": payload_json, "source": "model", "model": "stub",
                "duration_ms": 12, "error": ""}

    # ---------- ① 无关键词 → 零模型调用 ----------
    analyst.analyze = fake_analyze
    idle = asst_memory.extract_candidates(1, "今天天气不错，随便聊聊")
    check("① 无记忆意图关键词 → 一次模型调用都不发",
          calls["n"] == 0 and idle["model_calls"] == 0 and idle["items"] == [],
          f"calls={calls['n']} result={idle}")
    check("①b 无关键词时也不落库", count_mem() == 0, f"rows={count_mem()}")

    # ---------- ② 有候选 → pending，且不进提示词 ----------
    calls["n"] = 0
    got = asst_memory.extract_candidates(1, "记住：以后叫我阿远，我偏好晚上做需要专注的事")
    pending = [i for i in got["items"] if i["status"] == "pending"]
    check("② 命中关键词才调模型（计数 ==1）且候选落 pending",
          calls["n"] == 1 and len(pending) == 2 and got["model_calls"] == 1,
          f"calls={calls['n']} items={[(i['kind'], i['status']) for i in got['items']]}")
    prompt_before = prompt_of()
    check("②b pending 候选**不进**提示词",
          "阿远" not in prompt_before and "晚上做需要专注的事" not in prompt_before)

    # ---------- ③ 确认 → active → 进提示词 ----------
    nick = next(i for i in pending if i["kind"] == "nickname")
    confirmed = asst_router.confirm_memory(int(nick["id"]), USER)
    prompt_after = prompt_of()
    check("③ 确认后 status=active 且出现在提示词里",
          confirmed["memory"]["status"] == "active" and "阿远" in prompt_after,
          confirmed["memory"]["status"])
    print("      提示词记忆片段：",
          [ln for ln in prompt_after.split("\n") if "阿远" in ln])

    # ---------- ④ 忽略 → rejected → 不出现 ----------
    pref = next(i for i in pending if i["kind"] == "plan_pref")
    rejected = asst_router.reject_memory(int(pref["id"]), USER)
    check("④ 忽略后 status=rejected 且不再进提示词",
          rejected["memory"]["status"] == "rejected"
          and "晚上做需要专注的事" not in prompt_of())
    listed_pending = asst_router.list_memories(status="pending", kind="", user=USER)["items"]
    check("④b rejected 不再出现在待确认列表", all(i["id"] != pref["id"] for i in listed_pending),
          str([i["id"] for i in listed_pending]))

    # ---------- ⑤ 超 8 条按"新的优先"截断，总长 ≤400 ----------
    conn.execute("DELETE FROM assistant_memories")
    conn.commit()
    for i in range(12):
        asst_memory.create(1, "note", f"第{i:02d}条记忆内容", status="active", source="user")
    items = asst_memory.prompt_items(1)
    total_chars = sum(len(i["content"]) for i in items)
    check("⑤ 只注入最多 8 条且总长 ≤400 字",
          len(items) <= ai_context.MAX_MEMORY_ITEMS and total_chars <= ai_context.MAX_MEMORY_CHARS,
          f"items={len(items)} chars={total_chars}")
    check("⑤b 截断规则=新的优先（含最后写入的那条）",
          any("第11条" in i["content"] for i in items), str([i["content"] for i in items][:3]))

    # ---------- ⑥ 敏感内容拦截 ----------
    code = 0
    try:
        asst_router.create_memory(asst_router.MemoryBody(kind="note", content="我的 key 是 sk-live-abcdef123456"),
                                  USER)
    except HTTPException as exc:
        code = exc.status_code
    check("⑥ 手工写入含 sk- 的内容 → 400", code == 400, f"code={code}")
    for bad in ("Bearer abcdefghijk123456", "password=123456", "api_key=xyz"):
        code = 0
        try:
            asst_router.create_memory(asst_router.MemoryBody(kind="note", content=bad), USER)
        except HTTPException as exc:
            code = exc.status_code
        check(f"⑥b 拦截：{bad.split('=')[0].split(' ')[0]}", code == 400, f"code={code}")

    payload_json2 = ('{"items":[{"kind":"note","content":"sk-live-SECRET-999999"},'
                     '{"kind":"note","content":"我用 FastAPI 做后端"}]}')
    analyst.analyze = lambda *a, **k: {"text": payload_json2, "source": "model",
                                       "model": "stub", "duration_ms": 5, "error": ""}
    picked = asst_memory.extract_candidates(1, "记住我用 FastAPI")
    check("⑥c 模型候选里的密钥被静默丢弃、其余保留",
          len(picked["items"]) == 1 and "sk-" not in picked["items"][0]["content"],
          f"items={[i['content'] for i in picked['items']]}")
    analyst.analyze = fake_analyze

    # ---------- ⑦ 跨用户隔离 ----------
    mine = asst_router.list_memories(status="", kind="", user=USER)["items"]
    theirs = asst_router.list_memories(status="", kind="", user=USER_B)["items"]
    mid = int(mine[0]["id"])
    code_put = code_del = 0
    try:
        asst_router.update_memory(mid, asst_router.MemoryEditBody(content="改他的"), USER_B)
    except HTTPException as exc:
        code_put = exc.status_code
    try:
        asst_router.delete_memory(mid, USER_B)
    except HTTPException as exc:
        code_del = exc.status_code
    check("⑦ B 的列表为空（GET 看不到 A 的记忆）", theirs == [], str(theirs[:2]))
    check("⑦b 跨用户 PUT / DELETE → 404", code_put == 404 and code_del == 404,
          f"{code_put}/{code_del}")

    # ---------- ⑧ reply_style 三档文本不同 ----------
    prompts = {s: prompt_of(s) for s in ("concise", "friendly", "playful")}
    check("⑧ reply_style 三档生成的系统提示互不相同",
          len({prompts["concise"], prompts["friendly"], prompts["playful"]}) == 3)
    for style, text in prompts.items():
        frag = next((ln for ln in text.split("\n") if ln.startswith("回复风格")), "(缺失)")
        print(f"      {style:9s} → {frag}")
    check("⑧b 未知风格回落 concise",
          "简洁克制" in ai_context.build_system_prompt(TOOLS, [], "bogus"))

    # ---------- ⑨ 10 项设置往返 + 总开关拦截 ----------
    body = asst_router.SettingsBody(
        proactive_enabled=1, greeting_enabled=0, task_reminders=0,
        project_risk_reminders=1, completion_feedback=0, frequency="chatty",
        dnd_start="22:15", dnd_end="06:45", show_bubble=0, reply_style="playful")
    saved = asst_router.put_settings(body, USER)["settings"]
    fetched = asst_router.get_settings(USER)["settings"]
    check("⑨ 10 项设置 PUT/GET 往返一致", saved == fetched and fetched["frequency"] == "chatty"
          and fetched["dnd_start"] == "22:15" and fetched["reply_style"] == "playful"
          and fetched["greeting_enabled"] == 0 and fetched["show_bubble"] == 0, str(fetched))

    settings_store.save(1, {"proactive_enabled": 0})
    before = count_events()
    r = asst_events.emit(1, "daily_brief", scope="page:space-dashboard", window="day:off",
                         payload={"open_todos": 3, "due_today": 1})
    after = count_events()
    check("⑨b proactive_enabled=0 → emit 不产生事件（连行都不建）",
          before == after and r["created"] is False
          and r["skipped"] == "preference:proactive_enabled",
          f"{before}→{after} skipped={r['skipped']}")
    # 注意：上面 PUT 里把 task_reminders 也关了（daily_brief 归它管），要一并打开
    settings_store.save(1, {"proactive_enabled": 1, "task_reminders": 1})
    ok = asst_events.emit(1, "daily_brief", scope="page:space-dashboard", window="day:on",
                          payload={"open_todos": 3, "due_today": 1})
    check("⑨c 重新打开总开关后恢复正常产生事件", ok["created"] is True and count_events() > after,
          f"rows={count_events()}")

    analyst.analyze = original
    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
