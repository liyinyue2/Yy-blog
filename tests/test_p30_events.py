"""P3.0 S1 · 主动陪伴事件地基（自建临时库，不碰真实数据）。

覆盖（对应验收 1–10、13、14）：
1. 同键连插 3 次 → 表里 1 行（部分唯一索引）；
2. 关连接重开后再插同键 → 仍 1 行（去重在库里，不在内存 → 重启不复活）；
3. dismiss 后同键再触发 → 不复活（行仍占着键）；
4. 免打扰跨日环形判定的 5 个边界（22:59 / 23:00 / 00:30 / 06:59 / 07:00）；
5. 连发 7 次只生成 6 次（触达每小时上限）；
6. `claim()` 并发两次只有一次返回 True；
7. 两个 user_id 的 inbox / 额度 / 偏好互不可见；
8. 迁移跑两遍无异常且不重复建表；
9. 重要待办 0→1 产生 1 条 `task_done`，反复勾选仍 1 条；
10. 周报 generate → 1 条 `weekly_ready`；`alerts.scan()` 新增 high 告警 →
    1 条 `project_risk` 且 `source_ref` 指向 alert id；
13. 无模型配置时 `text_source='rule'`、文字非空；
14. `emit()` 内部抛错时主业务不受影响（四处播报点全部 try/except）。

用法：.venv/Scripts/python.exe tests/test_p30_events.py
"""
import os
import sys
import tempfile
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-events-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"
# 本文件测的是"闸门与事件"，不是模型：把上游凭据清掉，保证全部走规则文案，
# 既不联网也不会因为本机 .env 里的配置而变慢/变红。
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
            print("拒绝执行：该用例会写入 assistant_* 表并清空事件，必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            print("  处理：不要指定 DATABASE_DIR（本脚本会自动隔离到临时目录）。")
            sys.exit(2)


_guard_real_database()

from app.core.database import db                                          # noqa: E402
from app.modules.assistant import compose, events, settings_store         # noqa: E402
from app.modules.plans import alerts as plan_alerts                       # noqa: E402
from app.modules.plans import service as plan_service                     # noqa: E402
from app.modules.reports import service as reports                        # noqa: E402
from app.modules.space import router as space_router                      # noqa: E402
from app.modules.workspace import router as workspace_router              # noqa: E402
from app.modules.workspace import service as workspace_service            # noqa: E402
from app.scripts.migrate_v2 import run as migrate                         # noqa: E402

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


# ---------- 辅助 ----------

def count_events(where: str = "1=1", params=()) -> int:
    return db.conn().execute(
        f"SELECT COUNT(*) AS n FROM assistant_events WHERE {where}", params).fetchone()["n"]


def row_of(key: str):
    return db.conn().execute(
        "SELECT * FROM assistant_events WHERE dedup_key = ?", (key,)).fetchone()


def backdate(seconds: int = 120) -> None:
    """把已就绪事件的 ready_at 往前挪，模拟"时间过去了"。

    额度闸门以 ready_at 为基准统计；不这样处理的话，第二次 emit 会被
    "全局最小间隔 90s"挡住，测不到每小时上限。**不是改代码常量**，
    真实时间流逝的效果一样。
    """
    conn = db.conn()
    conn.execute("UPDATE assistant_events SET ready_at = datetime('now','localtime', ?)"
                 " WHERE ready_at <> ''", (f"-{int(seconds)} seconds",))
    conn.commit()


class FakeRequest:
    """最小 Request 替身：路由函数只用到 client.host 与 headers。"""

    class _Client:
        host = "127.0.0.1"

    client = _Client()
    headers = {}


def seed():
    conn = db.conn()
    for uid, name in ((1, "admin"), (2, "tester")):
        conn.execute("INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
                     " VALUES (?,?,?, 'admin', datetime('now','localtime'))",
                     (uid, name, "x"))
    conn.commit()


def main() -> int:
    db.init()
    migrate(quiet=True)
    before = {t: db.conn().execute(
        f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
        for t in ("assistant_events", "assistant_settings", "assistant_memories")}
    migrate(quiet=True)                       # 验收 8：第二遍必须无异常
    after = {t: db.conn().execute(
        f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
        for t in before}
    check("⑧ 迁移连跑两遍无异常且不重复建表", before == after, f"{before} → {after}")
    cols = {r[1] for r in db.conn().execute("PRAGMA table_info(ai_messages)")}
    check("⑧b ai_messages 已加 origin / event_id 两列（未动 role）",
          {"origin", "event_id"} <= cols, str(sorted(cols)))
    seed()

    # ---------- ① 同键 3 次 → 1 行 ----------
    payload = {"open_todos": 5, "due_today": 2, "overdue": 1, "top_alert": ""}
    results = [events.emit(1, "daily_brief", scope="page:space-dashboard",
                           window="day:2026-12-01", payload=payload) for _ in range(3)]
    key = events.dedup_key(1, "daily_brief", "page:space-dashboard", "day:2026-12-01")
    check("① 同 dedup_key 连插 3 次 → 表里 1 行", count_events("dedup_key = ?", (key,)) == 1,
          f"rows={count_events('dedup_key = ?', (key,))}")
    check("①b 后两次被识别为 duplicate",
          results[0]["created"] is True and results[1]["skipped"] == "duplicate"
          and results[2]["skipped"] == "duplicate",
          str([r["skipped"] for r in results]))

    # ---------- ② 关连接重开（模拟重启）→ 仍 1 行 ----------
    db.close_thread()
    again = events.emit(1, "daily_brief", scope="page:space-dashboard",
                        window="day:2026-12-01", payload=payload)
    check("② 关连接重开后同键再插 → 仍 1 行（落库去重，非内存）",
          again["created"] is False and count_events("dedup_key = ?", (key,)) == 1,
          f"created={again['created']} rows={count_events('dedup_key = ?', (key,))}")

    # ---------- ③ dismiss 后不复活 ----------
    first = row_of(key)
    dismissed = events.dismiss(1, int(first["id"]))
    backdate(600)
    revived = events.emit(1, "daily_brief", scope="page:space-dashboard",
                          window="day:2026-12-01", payload=payload)
    row_after = row_of(key)
    check("③ dismiss 后同键再触发 → 不复活",
          dismissed is not None and revived["created"] is False
          and row_after["status"] == "dismissed",
          f"status={row_after['status']} skipped={revived['skipped']}")

    # ---------- ④ 免打扰 5 个边界 ----------
    cases = [((22, 59), False), ((23, 0), True), ((0, 30), True), ((6, 59), True),
             ((7, 0), False)]
    for (hour, minute), expect in cases:
        got = events.in_dnd(dtime(hour, minute), "23:00", "07:00")
        check(f"④ DND 边界 {hour:02d}:{minute:02d} → {'静音' if expect else '放行'}",
              got is expect, f"got={got}")
    check("④b 起止相同视为关闭（不是全天静音）",
          events.in_dnd(dtime(12, 0), "00:00", "00:00") is False)
    nxt = events.next_dnd_end(datetime(2026, 12, 1, 23, 30), "23:00", "07:00")
    check("④c 23:30 命中 DND → not_before 推到次日 07:00",
          nxt == datetime(2026, 12, 2, 7, 0), str(nxt))

    # DND 期间的事件不丢，只是推迟
    settings_store.save(1, {"dnd_start": "00:00", "dnd_end": "23:59"})
    dnd = events.emit(1, "todo_insight", scope="page:space-todos",
                      window="day:dnd", payload={"open_todos": 1})
    dnd_row = None
    if dnd.get("event"):
        dnd_row = db.conn().execute("SELECT * FROM assistant_events WHERE id = ?",
                                    (dnd["event"]["id"],)).fetchone()
    check("④d 免打扰内不生成文字但事件保留（not_before 推到 DND 结束）",
          dnd["skipped"] == "dnd" and dnd_row is not None
          and dnd_row["status"] == "new" and dnd_row["not_before"] != ""
          and dnd_row["trace"] == "dnd",
          f"skipped={dnd['skipped']} not_before={dnd_row['not_before'] if dnd_row else None}"
          f" trace={dnd_row['trace'] if dnd_row else None}")
    settings_store.save(1, {"dnd_start": "23:00", "dnd_end": "07:00"})

    # 免打扰结束后由"轮询"解冻（promote：没有定时器，节拍来自 GET /inbox）
    conn = db.conn()
    conn.execute("UPDATE assistant_events SET not_before = datetime('now','localtime','-1 minute')"
                 " WHERE user_id = 1 AND kind = 'todo_insight' AND window = 'day:dnd'")
    conn.commit()
    promoted = events.promote(1, 1)
    thawed = conn.execute("SELECT status, text FROM assistant_events"
                          " WHERE user_id = 1 AND kind='todo_insight' AND window='day:dnd'"
                          ).fetchone()
    check("④e 免打扰结束后 promote() 补生成（轮询是唯一节拍，无定时器）",
          promoted >= 1 and thawed["status"] == "ready" and bool(thawed["text"]),
          f"promoted={promoted} status={thawed['status'] if thawed else None}")

    # ---------- ⑤ 连发 7 次只生成 6 次 ----------
    conn = db.conn()
    conn.execute("DELETE FROM assistant_events WHERE user_id = 1")
    conn.commit()
    made = 0
    for i in range(7):
        r = events.emit(1, "todo_insight", scope=f"page:space-todos:{i}",
                        window=f"day:{i}", payload={"open_todos": i})
        if r["skipped"] == "":
            made += 1
        backdate(120)
    ready = count_events("user_id = 1 AND status = 'ready'")
    check("⑤ 连发 7 次只生成 6 次（每小时上限 6）", made == 6 and ready == 6,
          f"made={made} ready={ready}")

    # ---------- ⑥ claim 并发两次只有一次成功 ----------
    # 造一条停在 new 的事件：直接入库（不经过 emit —— 偏好闸门现在前置，
    # 关掉偏好会连行都不建，见下面 ⑮）。
    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO assistant_events (user_id, kind, scope, window, dedup_key,"
        " status, created_at) VALUES (1,'daily_brief','page:claim','day:claim','k-claim',"
        " 'new', datetime('now','localtime'))")
    conn.commit()
    eid = int(cur.lastrowid)
    first_claim = events.claim(eid)
    second_claim = events.claim(eid)
    check("⑥ claim() 并发两次只有一次 True",
          first_claim is True and second_claim is False,
          f"{first_claim}/{second_claim}")
    check("⑥b 认领后状态是 claiming（等待生成，不会被别人再抢）",
          conn.execute("SELECT status FROM assistant_events WHERE id = ?",
                       (eid,)).fetchone()["status"] == "claiming")

    # ---------- ⑦ 两个 user_id 互不可见 ----------
    events.emit(2, "greeting", payload={"open_todos": 0, "due_today": 0},
                session_id="sess-b")
    inbox_a = events.inbox(1)
    inbox_b = events.inbox(2)
    check("⑦ 用户 B 的 inbox 不含用户 A 的事件",
          all(item["kind"] == "greeting" for item in inbox_b["items"])
          and len(inbox_b["items"]) == 1,
          f"B={[i['kind'] for i in inbox_b['items']]}")
    check("⑦b 用户 A 的 inbox 不含用户 B 的事件",
          all(item["id"] not in [i["id"] for i in inbox_b["items"]]
              for item in inbox_a["items"]))
    check("⑦c 偏好按用户隔离（B 改不影响 A）",
          settings_store.save(2, {"frequency": "quiet"})["frequency"] == "quiet"
          and settings_store.get(1)["frequency"] == "normal")
    other = db.conn().execute("SELECT id FROM assistant_events WHERE user_id = 2 LIMIT 1"
                              ).fetchone()["id"]
    check("⑦d 跨用户 ack/dismiss 返回 None（→ 404）",
          events.ack(1, int(other)) is None and events.dismiss(1, int(other)) is None)

    # ---------- ⑨ 重要待办 0→1 产生 1 条 task_done ----------
    db.conn().execute("DELETE FROM assistant_events WHERE user_id = 1")
    db.conn().commit()
    due = (date.today() + timedelta(days=3)).isoformat()
    tid = workspace_service.create_todo("写 P3.0 事件地基", due, 1, False, 0,
                                       user=USER_A, ip="-")
    workspace_service.update_todo(tid, "写 P3.0 事件地基", True, due, 1, 0,
                                  user=USER_A, ip="-")
    once = count_events("user_id = 1 AND kind = 'task_done'")
    for done in (False, True, False, True):
        workspace_service.update_todo(tid, "写 P3.0 事件地基", done, due, 1, 0,
                                      user=USER_A, ip="-")
    twice = count_events("user_id = 1 AND kind = 'task_done'")
    check("⑨ priority=1 待办 0→1 → 1 条 task_done", once == 1, f"once={once}")
    check("⑨b 反复勾选/取消/再勾选 → 仍 1 条", twice == 1, f"after={twice}")
    done_row = db.conn().execute(
        "SELECT * FROM assistant_events WHERE kind='task_done' LIMIT 1").fetchone()
    check("⑨c task_done 的 scope/窗口按待办恒定",
          done_row["scope"] == f"todo:{tid}" and done_row["window"] == f"event:{tid}",
          f"{done_row['scope']}/{done_row['window']}")

    # ---------- ⑩ 周报 + 项目风险 ----------
    reports.generate()
    weekly = count_events("user_id = 1 AND kind = 'weekly_ready'")
    reports.generate()
    weekly2 = count_events("user_id = 1 AND kind = 'weekly_ready'")
    check("⑩ 周报 generate → 1 条 weekly_ready", weekly == 1, f"n={weekly}")
    check("⑩b 同一周重复 generate → 仍 1 条（窗口 = ISO 周）", weekly2 == 1, f"n={weekly2}")

    conn = db.conn()
    conn.execute("INSERT INTO projects (slug, name, summary, description, status,"
                 " progress, visibility, created_at)"
                 " VALUES ('p30-risk','P3.0 风险项目','','','building',0,'private',?)",
                 (datetime.now().isoformat(timespec="seconds"),))
    pid = int(conn.execute("SELECT id FROM projects WHERE slug='p30-risk'"
                           ).fetchone()["id"])
    plan_service.create_phases(pid, [{"name": "阶段一", "days": "1-30",
                                      "objective": "", "deliverable": ""}])
    for i in range(3):                     # 3 项逾期 → task_overdue 判为 high
        conn.execute("INSERT INTO workspace.todos (content, done, due, priority,"
                     " project_id, created_at)"
                     " VALUES (?,0,?,2,?,datetime('now','localtime'))",
                     (f"逾期任务{i}", (date.today() - timedelta(days=5 + i)).isoformat(), pid))
    conn.commit()
    scan = plan_alerts.scan(pid)
    risk = db.conn().execute(
        "SELECT * FROM assistant_events WHERE kind='project_risk'").fetchall()
    alert_ids = [r["id"] for r in db.conn().execute(
        "SELECT id FROM workspace.plan_alerts WHERE project_id=?", (pid,))]
    check("⑩c scan() 新增 high 告警 → 1 条 project_risk", scan["created"] >= 1
          and len(risk) == 1, f"created={scan['created']} events={len(risk)}")
    check("⑩d project_risk 的 source_ref 指向 alert id",
          len(risk) == 1 and int(risk[0]["source_ref"]) in alert_ids,
          f"ref={risk[0]['source_ref'] if risk else None} alerts={alert_ids}")
    scan2 = plan_alerts.scan(pid)
    check("⑩e 再扫一次不新增（alert 与事件都幂等）",
          count_events("kind='project_risk'") == 1, f"created={scan2['created']}")

    # ---------- ⑬ 无模型配置 → rule 文案 ----------
    rule_rows = db.conn().execute(
        "SELECT text, text_source, model_calls FROM assistant_events"
        " WHERE status='ready'").fetchall()
    check("⑬ 无模型配置时 text_source='rule' 且文字非空",
          all(r["text_source"] == "rule" and r["text"].strip() for r in rule_rows),
          f"n={len(rule_rows)}")
    check("⑬b 规则路径不产生模型调用（model_calls=0）",
          all(int(r["model_calls"]) == 0 for r in rule_rows))

    # ---------- ⑭ emit 抛错不影响主业务 ----------
    original = events.emit

    def boom(*_args, **_kwargs):
        raise RuntimeError("模拟播报失败")

    events.emit = boom
    ok_business = True
    detail = ""
    try:
        conn = db.conn()
        conn.execute("DELETE FROM assistant_events")
        conn.commit()
        tid2 = workspace_service.create_todo("播报爆炸用例", due, 1, False, 0,
                                            user=USER_A, ip="-")
        workspace_router.toggle_todo(
            tid2, workspace_router.TodoBody(content="播报爆炸用例", done=True,
                                            due=due, priority=1, project_id=0),
            request=FakeRequest(), user=USER_A)
        space_router.create_pomodoro(
            space_router.PomodoroBody(label="爆炸", minutes=25, completed=True),
            request=FakeRequest(), user=USER_A)
        reports.generate()
        plan_alerts.scan(pid)
    except Exception as exc:                            # noqa: BLE001
        ok_business = False
        detail = f"{type(exc).__name__}: {exc}"
    finally:
        events.emit = original
    check("⑭ emit 内部抛错 → 待办/番茄钟/周报/扫描 主业务仍正常返回",
          ok_business, detail)
    check("⑭b 播报失败时事件表确实没写入（不影响业务正确性）",
          count_events("kind IN ('task_done','focus_done')") == 0)

    # ---------- ⑮ 偏好闸门前移：关掉开关就根本不入库（QA 追加缺陷 1） ----------
    conn = db.conn()
    conn.execute("DELETE FROM assistant_events WHERE user_id = 1")
    conn.commit()
    settings_store.save(1, {"completion_feedback": 0})
    tid3 = workspace_service.create_todo("闸门顺序用例", due, 1, False, 0,
                                        user=USER_A, ip="-")
    before_rows = count_events()
    workspace_service.update_todo(tid3, "闸门顺序用例", True, due, 1, 0,
                                  user=USER_A, ip="-")
    after_rows = count_events()
    check("⑮ completion_feedback=0 时完成 priority=1 待办 → assistant_events 行数不变",
          before_rows == after_rows == 0, f"{before_rows} → {after_rows}")

    tkey = events.dedup_key(1, "task_done", f"todo:{tid3}", f"event:{tid3}")
    single = events.emit(1, "task_done", scope=f"todo:{tid3}", window=f"event:{tid3}",
                         payload={"todo_id": tid3, "content": "闸门顺序用例", "priority": 1,
                                  "done_today": 1})
    check("⑮b 被偏好拦下时 skipped 指出具体开关（可诊断）",
          single["skipped"] == "preference:completion_feedback" and single["created"] is False,
          str(single["skipped"]))
    check("⑮c 偏好拦下时不写库、不占 dedup_key", row_of(tkey) is None)

    settings_store.save(1, {"completion_feedback": 1})
    workspace_service.update_todo(tid3, "闸门顺序用例", False, due, 1, 0, user=USER_A, ip="-")
    workspace_service.update_todo(tid3, "闸门顺序用例", True, due, 1, 0, user=USER_A, ip="-")
    row3 = row_of(tkey)
    task_done_rows = count_events("kind = 'task_done'")
    check("⑮d 恢复开关后完成同一待办 → 恰好 1 行（键未被陈旧数据占用）",
          task_done_rows == 1 and row3 is not None, f"task_done rows={task_done_rows}")
    check("⑮e 该行的 dedup_key 正是 todo:{tid}:event:{tid}",
          row3 is not None and row3["dedup_key"] == tkey, tkey)

    # ---------- ⑯ 额度挡下时仍入库（不生成文字，等 promote） ----------
    backdate(600)          # 先让 q1 通过"全局最小间隔"，q2 才会被额度挡下
    q1 = events.emit(1, "focus_insight", scope="page:q1", window="day:q1",
                     payload={"days": 7, "minutes": 10, "sessions": 1, "today_minutes": 10})
    q2 = events.emit(1, "focus_insight", scope="page:q2", window="day:q2",
                     payload={"days": 7, "minutes": 10, "sessions": 1, "today_minutes": 10})
    q2row = row_of(events.dedup_key(1, "focus_insight", "page:q2", "day:q2"))
    check("⑯ 额度挡下 → 行仍入库（status=new、text 空）且 skipped=min_interval",
          q1["skipped"] == "" and q2["skipped"] == "min_interval"
          and q2row["status"] == "new" and q2row["text"] == "",
          f"q1={q1['skipped']!r} q2={q2['skipped']!r} status={q2row['status']}")
    check("⑯b 额度原因落 trace（可诊断）", "min_interval" in (q2row["trace"] or ""),
          q2row["trace"])

    # ---------- ⑰ ack 幂等（QA 追加缺陷 3） ----------
    aid = int(q1["event"]["id"])
    first_ack = events.ack(1, aid)
    second_ack = events.ack(1, aid)
    check("⑰ ack 连调两次都成功（第二次幂等，不再 404）",
          first_ack is not None and second_ack is not None
          and first_ack["status"] == "seen" and second_ack["status"] == "seen",
          f"{first_ack and first_ack['status']}/{second_ack and second_ack['status']}")
    check("⑰b 不存在的 id → None（路由层 404）", events.ack(1, 999999) is None)
    check("⑰c 跨用户 ack → None（路由层 404）", events.ack(2, aid) is None)
    check("⑰d dismiss 对已 seen 仍成功（行为不变）", events.dismiss(1, aid) is not None)

    # ---------- 收件箱形状 ----------
    settings_store.save(2, {"frequency": "normal"})   # ⑦c 里把 B 设成 quiet，这里恢复
    backdate(600)          # 让用户 2 通过"全局最小间隔"闸门
    tip = events.emit(2, "todo_insight", scope="page:space-todos", window="day:inbox",
                      payload={"open_todos": 2, "due_today": 1, "overdue": 0})
    check("收件箱只返回 ready 且未 seen，字段齐全",
          tip["skipped"] == "" and set(tip["event"]) >= {
              "id", "kind", "priority", "text", "text_source", "payload", "action"},
          str(sorted(tip["event"])) if tip.get("event") else "None")
    items = events.inbox(2)["items"]
    acked = events.ack(2, int(items[0]["id"])) if items else None
    check("ack 后不再出现在 inbox（seen 过滤）",
          acked is not None and events.inbox(2)["items"] == [],
          f"items={len(items)}")

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
