"""P3.0 S2 · 页面上下文与收件箱接口（自建临时库，不碰真实数据）。

覆盖（对应验收 11、12 与 S2 完成标准）：
1. 6 个 allowlist route 全部可解析，素材非空、事实块 ≤400 字；
2. 未知 route → 400 且**不写库**；
3. 实体不存在（project / note id）→ 404，而不是 500；
4. 前端只传 id、不传数字：payload 里的数字来自服务端，
   与 `GET /api/workspace/todos?done=0` 的 total 完全一致；
5. 问候：带 session_id 才产生，同一 session 只一次；不带则一条都不产生；
6. settings：无行返回默认值且不落库；PUT 落库；非法值 400；两个用户互不可见；
7. inbox / ack / dismiss 的用户隔离（跨用户 404）。

用法：.venv/Scripts/python.exe tests/test_p30_context.py
"""
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-context-"))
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
            print("拒绝执行：该用例会在 assistant_* 表写入事件，必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            sys.exit(2)


_guard_real_database()

from fastapi import HTTPException                                          # noqa: E402

from app.core.database import db                                           # noqa: E402
from app.modules.assistant import compose                                   # noqa: E402
from app.modules.assistant import context, events, router as asst_router    # noqa: E402
from app.modules.plans import service as plan_service                      # noqa: E402
from app.modules.workspace import router as workspace_router                # noqa: E402
from app.modules.workspace import service as workspace_service              # noqa: E402
from app.scripts.migrate_v2 import run as migrate                           # noqa: E402

USER_A = {"id": 1, "username": "admin", "role": "admin"}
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


def count_events(where: str = "1=1", params=()) -> int:
    return db.conn().execute(
        f"SELECT COUNT(*) AS n FROM assistant_events WHERE {where}", params).fetchone()["n"]


def status_of(fn, *args, **kwargs) -> int:
    """直接调路由函数：返回 200 表示正常返回，否则返回 HTTPException 状态码。"""
    try:
        fn(*args, **kwargs)
        return 200
    except HTTPException as exc:
        return int(exc.status_code)


def seed():
    conn = db.conn()
    for uid, name in ((1, "admin"), (2, "tester")):
        conn.execute("INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
                     " VALUES (?,?,?, 'admin', datetime('now','localtime'))", (uid, name, "x"))
    conn.execute("INSERT OR IGNORE INTO projects (slug, name, summary, description, status,"
                 " progress, visibility, created_at)"
                 " VALUES ('p30-ctx','上下文项目','','','building',40,'private',"
                 " datetime('now','localtime'))")
    pid = int(conn.execute("SELECT id FROM projects WHERE slug='p30-ctx'").fetchone()["id"])
    conn.execute("INSERT INTO workspace.notes (title, content, created_at, updated_at)"
                 " VALUES ('索引为什么快','B+ 树……', datetime('now','localtime'),"
                 " datetime('now','localtime'))")
    conn.commit()
    # 项目上下文需要"有阶段"才算计划项目（plan_detail 的契约：无阶段返回 None）
    plan_service.create_phases(pid, [{"name": "阶段一", "days": "1-30",
                                      "objective": "把地基搭好", "deliverable": ""}])
    return pid


def main() -> int:
    db.init()
    migrate(quiet=True)
    pid = seed()

    due = (date.today() + timedelta(days=1)).isoformat()
    for i in range(3):
        workspace_service.create_todo(f"上下文待办{i}", due, 1, False, 0, user=USER_A, ip="-")
    workspace_service.create_todo("没有截止日的待办", "", 0, False, 0, user=USER_A, ip="-")

    # ---------- 验收 11：首页 → daily_brief，数字与服务端一致 ----------
    result = asst_router.report_context(
        asst_router.ContextBody(route="space-dashboard"), None, USER_A)
    event = result.get("event") or {}
    api_total = workspace_router.list_todos(limit=20, offset=0, done=0, project_id=-1,
                                           user=USER_A)["total"]
    check("⑪ 首页 context → kind=daily_brief", event.get("kind") == "daily_brief",
          str(event.get("kind")))
    check("⑪b payload.open_todos 与 GET /workspace/todos?done=0 的 total 一致",
          int(event.get("payload", {}).get("open_todos", -1)) == int(api_total),
          f"payload={event.get('payload', {}).get('open_todos')} api={api_total}")
    check("⑪c payload 只含服务端算出的数字（due_today/overdue 均来自库）",
          set(event.get("payload", {})) >= {"open_todos", "due_today", "overdue",
                                            "top_alert", "alert_count"},
          str(sorted(event.get("payload", {}))))
    check("⑪d 同一 day 窗口重复进入 → 不重复生成（skipped=duplicate）",
          asst_router.report_context(asst_router.ContextBody(route="space-dashboard"),
                                     None, USER_A).get("skipped") == "duplicate")

    # ---------- 六个 route 全部可解析 ----------
    routes = ["space-dashboard", "space-todos", "space-notes", "space-pomodoro",
              "space-ai-chat"]
    for route in routes:
        built = context.build(route, 0)
        check(f"context.build({route}) 素材非空且事实块 ≤400 字",
              built is not None and bool(built["payload"])
              and len(built["facts"]) <= context.MAX_FACT_CHARS,
              f"facts_len={len(built['facts']) if built else 0}")
    check("context.build(space-projects) 带实体 id 可解析",
          (context.build("space-projects", pid) or {}).get("kind") == "project_insight")
    check("allowlist 覆盖 6 类事件种类",
          {spec["kind"] for spec in context.ROUTES.values()} == {
              "daily_brief", "todo_insight", "project_insight", "note_insight",
              "focus_insight", "chat_injected"},
          str(sorted({spec["kind"] for spec in context.ROUTES.values()})))

    # ---------- 验收 12：未知 route → 400 且不写库 ----------
    before = count_events()
    code = status_of(asst_router.report_context,
                     asst_router.ContextBody(route="space-bogus"), None, USER_A)
    after = count_events()
    check("⑫ 未知 route → 400", code == 400, f"code={code}")
    check("⑫b 未知 route 不写库", before == after, f"{before} → {after}")

    # ---------- 修复 2：项目"列表页"（无实体）不等于 404 ----------
    st, body = 200, None
    try:
        body = asst_router.report_context(
            asst_router.ContextBody(route="space-projects", entity_id=0), None, USER_A)
    except HTTPException as exc:                       # noqa: BLE001
        st = int(exc.status_code)
    ev = (body or {}).get("event") or {}
    check("项目列表页（entity_id=0）→ 200 且给出项目概览，不是 404",
          st == 200 and ev.get("kind") == "project_insight"
          and ev.get("scope") == "page:space-projects"
          and "project_count" in (ev.get("payload") or {}),
          f"http={st} kind={ev.get('kind')} scope={ev.get('scope')}")
    overview = context.build("space-projects", 0)
    check("概览 payload 只含服务端算出的计数",
          overview is not None and {"project_count", "active_count", "risk_count"} <= set(overview["payload"]),
          str(overview and overview.get("payload")))
    rule = compose.rule_text("project_insight", overview["payload"])
    check("概览的规则文案不假装是某个项目、且引用真实计数",
          "这个项目" not in rule and str(overview["payload"]["project_count"]) in rule, rule)

    # ---------- 实体不存在 → 404 ----------
    code = status_of(asst_router.report_context,
                     asst_router.ContextBody(route="space-projects", entity_id=999999),
                     None, USER_A)
    check("实体不存在（project）→ 404 而非 500", code == 404, f"code={code}")
    code = status_of(asst_router.report_context,
                     asst_router.ContextBody(route="space-notes", entity_id=999999),
                     None, USER_A)
    check("实体不存在（note）→ 404", code == 404, f"code={code}")

    # ---------- 前端不传数字：只传 id ----------
    fake_body = asst_router.ContextBody(route="space-projects", entity_id=pid)
    check("ContextBody 只接受 route/entity_id/session_id（无数字字段）",
          set(fake_body.model_dump()) == {"route", "entity_id", "session_id"},
          str(sorted(fake_body.model_dump())))
    built = context.build("space-projects", pid)
    check("项目素材里的进度取自 plan_detail（不采信前端）",
          built["payload"]["project_id"] == pid and "rate" in built["payload"],
          str(built["payload"]))

    # ---------- 问候：必须带 session_id ----------
    baseline = count_events("kind = 'greeting'")
    asst_router.report_context(asst_router.ContextBody(route="space-todos"), None, USER_B)
    greeting_now = count_events("kind = 'greeting'")
    check("无 session_id → 不产生问候（宁可不问候）", greeting_now == baseline,
          f"n={greeting_now}")
    first = asst_router.report_context(
        asst_router.ContextBody(route="space-todos", session_id="sess-1"), None, USER_B)
    check("带 session_id → 产生 1 条问候", (first.get("greeting") or {}).get("kind")
          == "greeting", str((first.get("greeting") or {}).get("kind")))
    asst_router.report_context(
        asst_router.ContextBody(route="space-todos", session_id="sess-1"), None, USER_B)
    b_greetings = count_events("user_id = 2 AND kind = 'greeting'")
    check("同一 session 再来一次 → 问候不重复", b_greetings == 1, f"n={b_greetings}")

    # ---------- settings ----------
    fresh = asst_router.get_settings(USER_A)["settings"]
    rows_after_get = db.conn().execute(
        "SELECT COUNT(*) AS n FROM assistant_settings").fetchone()["n"]
    check("settings 无行时返回默认值（proactive=1 / normal / 23:00-07:00 / bubble=1）",
          fresh["proactive_enabled"] == 1 and fresh["frequency"] == "normal"
          and (fresh["dnd_start"], fresh["dnd_end"]) == ("23:00", "07:00")
          and fresh["show_bubble"] == 1, str(fresh))
    check("settings GET 不落库", rows_after_get == 0, f"rows={rows_after_get}")
    saved = asst_router.put_settings(
        asst_router.SettingsBody(frequency="quiet", dnd_start="22:30"), USER_A)["settings"]
    check("settings PUT 部分更新生效", saved["frequency"] == "quiet"
          and saved["dnd_start"] == "22:30" and saved["dnd_end"] == "07:00", str(saved))
    check("settings PUT 后落库", db.conn().execute(
        "SELECT COUNT(*) AS n FROM assistant_settings").fetchone()["n"] == 1)
    code = status_of(asst_router.put_settings, asst_router.SettingsBody(frequency="loud"),
                     USER_A)
    check("非法 frequency → 400", code == 400, f"code={code}")
    code = status_of(asst_router.put_settings, asst_router.SettingsBody(dnd_start="25:99"),
                     USER_A)
    check("非法免打扰时间 → 400", code == 400, f"code={code}")
    other = asst_router.get_settings(USER_B)["settings"]
    check("settings 按用户隔离（B 不受 A 的 quiet 影响）",
          other["frequency"] == "normal", other["frequency"])

    # ---------- inbox / ack / dismiss 隔离 ----------
    mine = events.inbox(1)["items"]
    check("inbox 返回列表（最多 5 条）", isinstance(mine, list) and len(mine) <= 5)
    if mine:
        eid = int(mine[0]["id"])
        check("跨用户 ack → 404", status_of(asst_router.ack_event, eid, USER_B) == 404)
        check("跨用户 dismiss → 404", status_of(asst_router.dismiss_event, eid, USER_B) == 404)
        check("本人 ack 成功", asst_router.ack_event(eid, USER_A)["ok"] is True)

    # ---------- 没有任何带计划的项目时：200 + skipped='no_entity' ----------
    db.conn().execute("DELETE FROM workspace.plan_phases")
    db.conn().commit()
    built = context.build("space-projects", 0)
    check("一个带计划的项目都没有时 → skipped='no_entity'（不是 None/404）",
          built is not None and built.get("skipped") == "no_entity", str(built))
    before_rows = count_events()
    body = asst_router.report_context(
        asst_router.ContextBody(route="space-projects", entity_id=0), None, USER_A)
    check("no_entity 走 200 且不写库",
          body.get("event") is None and body.get("skipped") == "no_entity"
          and count_events() == before_rows,
          f"skipped={body.get('skipped')} rows {before_rows}→{count_events()}")

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
