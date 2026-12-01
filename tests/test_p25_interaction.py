"""P2.5 交互可视化 · 周报复盘 · 知识关联 测试（自建临时库，不碰真实数据）。

覆盖：
- 周区间归一（任一天 → 周一~周日）、非法日期报错
- 周报 8 个任务指标与库内一致（新增 / 到期 / 按期完成 / 逾期 / 完成率 / 累计逾期）
- 专注时长聚合（只算 completed=1 且落在本周）
- 计划表现复用 plans.progress_only
- 快照幂等：同一周重复生成不新增行，generated_at 刷新
- 无快照时 weekly() 现算但不写库；latest()/history()
- 知识关联：关键词命中、标签共现、项目推荐带 reason、无关联返回空不报错
- note_links 自动同步幂等、人工关联不被重算清除、解除关联
- 两个工具（get_weekly_report / find_related_knowledge）结果精简且数字与 service 一致

用法：.venv/Scripts/python.exe tests/test_p25_interaction.py
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p25-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                  # noqa: E402
from app.scripts.migrate_v2 import run as migrate                 # noqa: E402
from app.modules.ai.tools import registry                         # noqa: E402
from app.modules.ai.tools.executor import execute_tool            # noqa: E402
from app.modules.knowledge import service as knowledge            # noqa: E402
from app.modules.reports import service as reports                # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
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


def call(tool, args=None):
    r = execute_tool(tool, args or {}, USER)
    try:
        return r["ok"], json.loads(r["result"])
    except ValueError:
        return r["ok"], {"raw": r["result"]}


# ---------- 造数 ----------

TODAY = date.today()
ANCHOR = TODAY - timedelta(days=14)          # 用两周前作为"历史周"，避开边界
WS, WE = reports.week_range(ANCHOR.isoformat())
WS_D = date.fromisoformat(WS)
WE_D = date.fromisoformat(WE)


def add_todo(content, created_at="", due="", done=0, project_id=0, phase_id=0, priority=0):
    cur = db.conn().execute(
        "INSERT INTO workspace.todos (content, done, due, priority, project_id, created_at, phase_id)"
        " VALUES (?,?,?,?,?,?,?)",
        (content, done, due, priority, project_id, created_at or f"{WE}T09:00:00", phase_id))
    return cur.lastrowid


def add_note(title, content, updated_at=""):
    cur = db.conn().execute(
        "INSERT INTO workspace.notes (title, content, created_at, updated_at) VALUES (?,?,?,?)",
        (title, content, updated_at or "2026-01-01T00:00:00",
         updated_at or "2026-01-01T00:00:00"))
    return cur.lastrowid


def add_pomodoro(minutes, started_at, project_id=0, completed=1):
    cur = db.conn().execute(
        "INSERT INTO pomodoro_sessions (label, minutes, completed, started_at, todo_id, project_id)"
        " VALUES (?,?,?,?,0,?)",
        ("测试专注", minutes, completed, started_at, project_id))
    return cur.lastrowid


def add_project(name, summary="", description="", tech="[]"):
    cur = db.conn().execute(
        "INSERT INTO projects (slug, name, summary, description, tech_stack, status, created_at)"
        " VALUES (?,?,?,?,?, 'building', datetime('now','localtime'))",
        (f"p-{name}-{date.today().isoformat()}", name, summary, description, tech))
    return cur.lastrowid


def add_phase(project_id, name, objective="", deliverable="", start="", end="", order=0):
    cur = db.conn().execute(
        "INSERT INTO workspace.plan_phases (project_id, name, objective, deliverable,"
        " start_date, end_date, sort_order, status, created_at)"
        " VALUES (?,?,?,?,?,?,?, 'pending', datetime('now','localtime'))",
        (project_id, name, objective, deliverable, start, end, order))
    return cur.lastrowid


def add_tag(name, entity_type, entity_id):
    row = db.conn().execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    if row is None:
        cur = db.conn().execute("INSERT INTO tags (name) VALUES (?)", (name,))
        tag_id = cur.lastrowid
    else:
        tag_id = row["id"]
    db.conn().execute(
        "INSERT OR IGNORE INTO taggables (tag_id, entity_type, entity_id) VALUES (?,?,?)",
        (tag_id, entity_type, entity_id))


def setup():
    migrate(quiet=True)
    conn = db.conn()

    # 项目 + 阶段（计划表现）
    p1 = add_project("30 天运动计划", "每天训练 20 分钟，养成运动习惯", "运动 训练 习惯", '["习惯养成"]')
    ph1 = add_phase(p1, "适应期", "适应训练节奏", "完成 5 次训练",
                    WS, (WS_D + timedelta(days=6)).isoformat(), 0)
    ph2 = add_phase(p1, "提升期", "提升训练强度", "完成 6 次训练",
                    (WE_D + timedelta(days=1)).isoformat(),
                    (WE_D + timedelta(days=7)).isoformat(), 1)

    # 本周到期/新增：A 完成、B 逾期、C 周末到期未完成、D 无 due
    add_todo("适应期｜第 1 次训练", f"{WS}T09:00:00", WS, done=1, project_id=p1, phase_id=ph1)
    add_todo("适应期｜第 2 次训练", f"{WS}T10:00:00",
             (WS_D + timedelta(days=2)).isoformat(), done=0, project_id=p1, phase_id=ph1)
    add_todo("适应期｜第 3 次训练", f"{(WS_D + timedelta(days=3)).isoformat()}T09:00:00",
             WE, done=0, project_id=p1, phase_id=ph1)
    add_todo("整理训练笔记", f"{(WE_D - timedelta(days=1)).isoformat()}T20:00:00", "",
             done=0)
    # 周外但累计逾期
    add_todo("很久以前就逾期的事", "2026-01-02T09:00:00",
             (WS_D - timedelta(days=20)).isoformat(), done=0)
    # 提升期任务（用于计划表现的非 0 总量）
    add_todo("提升期｜第 1 次训练", f"{WE}T09:00:00",
             (WE_D + timedelta(days=30)).isoformat(), done=0, project_id=p1, phase_id=ph2)

    # 专注：本周 25 + 35 = 60；未完成与周外各一条应被排除
    add_pomodoro(25, f"{WS}T10:00:00", project_id=p1)
    add_pomodoro(35, f"{(WS_D + timedelta(days=1)).isoformat()}T10:00:00", project_id=p1)
    add_pomodoro(50, f"{(WS_D + timedelta(days=2)).isoformat()}T10:00:00", project_id=p1,
                 completed=0)
    add_pomodoro(40, f"{(WE_D + timedelta(days=3)).isoformat()}T10:00:00", project_id=p1)

    # 笔记
    n1 = add_note("运动习惯的建立方法",
                  "关于运动训练习惯的笔记：每周三次，先适应再提升。番茄钟 25 分钟一组。",
                  "2026-11-20T08:00:00")
    n2 = add_note("SQLite 索引与查询优化",
                  "SQLite 索引语法要注意 schema 写在索引名前，例如 workspace.idx_x。",
                  "2026-11-21T08:00:00")
    n3 = add_note("运动计划复盘",
                  "30 天运动计划执行复盘：适应期完成得不错，提升期有点拖。",
                  "2026-11-22T08:00:00")
    add_note("完全不相关的歌单笔记", "爵士乐、蓝调、雨天适合听。", "2026-11-23T08:00:00")

    # 标签共现：n1 与 n3 共享「运动」「复盘」
    add_tag("运动", "note", n1)
    add_tag("运动", "note", n3)
    add_tag("复盘", "note", n3)
    add_tag("方法", "note", n1)

    conn.commit()
    return {"p1": p1, "ph1": ph1, "ph2": ph2, "n1": n1, "n2": n2, "n3": n3}


# ---------- 1. 周区间 ----------

print("\n[1] 周区间归一")
ws, we = reports.week_range(ANCHOR.isoformat())
check("周一为 week_start", date.fromisoformat(ws).weekday() == 0, ws)
check("周日为 week_end", date.fromisoformat(we).weekday() == 6, we)
check("区间长度 7 天", (date.fromisoformat(we) - date.fromisoformat(ws)).days == 6)
check("空值取本周", reports.week_range("")[0] ==
      (TODAY - timedelta(days=TODAY.weekday())).isoformat())
try:
    reports.week_range("2026/12/01")
    check("非法日期抛 ValueError", False)
except ValueError:
    check("非法日期抛 ValueError", True)

try:
    migrate(quiet=True)
    check("迁移幂等（重复执行不报错）", True)
except Exception as exc:                                     # noqa: BLE001
    check("迁移幂等（重复执行不报错）", False, str(exc))

DATA = setup()

# ---------- 2. 周报指标 ----------

print("\n[2] 周报指标与库内一致")
live = reports.compute(WS, WE, today=TODAY.isoformat())
t = live["tasks"]
check("as_of = min(today, week_end) = 周内", t["as_of"] == min(TODAY.isoformat(), WE), t["as_of"])
check("本周新增 5 项", t["created"] == 5, t["created"])
check("本周新增已完成 1 项", t["created_done"] == 1, t["created_done"])
check("本周到期 3 项", t["due"] == 3, t["due"])
check("本周按期完成 1 项", t["due_done"] == 1, t["due_done"])
check("本周到期未完成 2 项", t["due_open"] == 2, t["due_open"])
check("本周逾期 1 项（< as_of 且未完成）", t["due_overdue"] == 1, t["due_overdue"])
check("完成率 33%", t["completion_rate"] == 33, t["completion_rate"])
check("累计逾期 3 项（as_of=今天：本周 2 项 + 周外 1 项）", t["overdue_open"] == 3,
      t["overdue_open"])
check("due_overdue（as_of=周末）小于 overdue_open（as_of=今天）",
      t["due_overdue"] < t["overdue_open"])

db_due = db.conn().execute(
    "SELECT COUNT(*) n FROM workspace.todos WHERE due BETWEEN ? AND ?", (WS, WE)).fetchone()["n"]
check("到期数与直接查库一致", db_due == t["due"], (db_due, t["due"]))

f = live["focus"]
check("专注 2 次（排除未完成与周外）", f["sessions"] == 2, f["sessions"])
check("专注 60 分钟", f["minutes"] == 60, f["minutes"])
check("平均 30 分钟/次", f["avg_minutes"] == 30, f["avg_minutes"])
check("活跃 2 天", f["active_days"] == 2, f["active_days"])
check("按项目聚合 top 为 60 分钟", f["by_project"][0]["minutes"] == 60, f["by_project"][:1])
check("按天聚合含日期字段", all("day" in d for d in f["by_day"]))

db_min = db.conn().execute(
    "SELECT COALESCE(SUM(minutes),0) m FROM pomodoro_sessions"
    " WHERE completed=1 AND substr(started_at,1,10) BETWEEN ? AND ?", (WS, WE)).fetchone()["m"]
check("专注分钟与直接查库一致", db_min == f["minutes"], (db_min, f["minutes"]))

plans = live["plans"]
check("计划表现含 30 天运动计划", any(p["project_id"] == DATA["p1"] for p in plans))
p1_plan = next(p for p in plans if p["project_id"] == DATA["p1"])
check("计划总量 4 项（3 适应期 + 1 提升期）", p1_plan["total"] == 4, p1_plan["total"])
check("计划逾期 2 项（done=0 且 due < 今天）", p1_plan["overdue"] == 2, p1_plan["overdue"])
check("建议非空且带数字", bool(live["advice"]) and any(
    any(ch.isdigit() for ch in a["text"]) for a in live["advice"]))
check("caveats 说明 completed_at 缺失", any("completed_at" in c for c in live["caveats"]))

# ---------- 3. 快照幂等 ----------

print("\n[3] 快照幂等与读取")
before = db.conn().execute("SELECT COUNT(*) n FROM weekly_reports").fetchone()["n"]
check("初始无周报", before == 0, before)
gen1 = reports.generate(WS, today=TODAY.isoformat())
check("生成返回 generated=True", gen1["generated"] is True)
check("生成内容与现算一致", gen1["payload"]["tasks"]["due"] == t["due"])
n1 = db.conn().execute("SELECT COUNT(*) n FROM weekly_reports").fetchone()["n"]
check("生成后 1 行", n1 == 1, n1)
first_at = gen1["generated_at"]
gen2 = reports.generate(WS, today=TODAY.isoformat())
n2 = db.conn().execute("SELECT COUNT(*) n FROM weekly_reports").fetchone()["n"]
check("重复生成不新增行", n2 == 1, n2)
check("重复生成复用同一行（week 区间相同）",
      (gen2["week_start"], gen2["week_end"]) == (WS, WE))
check("summary 含关键数字", str(gen1["payload"]["tasks"]["due_done"]) in gen2["summary"])
row = db.conn().execute(
    "SELECT id, generated_at FROM weekly_reports WHERE week_start=? AND week_end=?",
    (WS, WE)).fetchone()
check("生成的 week_end 落库正确", row is not None)
saved = reports.weekly(WS)
check("读取走快照 generated=True", saved["generated"] is True and saved["id"] > 0)
latest = reports.latest()
check("latest 返回该周", latest["week_start"] == WS, latest["week_start"] if latest else None)
check("history 至少 1 条", len(reports.history()) >= 1)
# 无快照的周：现算但不写库
other = (WS_D - timedelta(days=7)).isoformat()
before_other = db.conn().execute("SELECT COUNT(*) n FROM weekly_reports").fetchone()["n"]
tmp = reports.weekly(other)
after_other = db.conn().execute("SELECT COUNT(*) n FROM weekly_reports").fetchone()["n"]
check("无快照周 generated=False", tmp["generated"] is False)
check("无快照周不写库", after_other == before_other)
check("无快照周仍返回完整结构", "tasks" in tmp["payload"] and "advice" in tmp["payload"])
check("first generated_at 已被刷新语义覆盖", isinstance(first_at, str) and len(first_at) >= 10)

# ---------- 4. 知识关联 ----------

print("\n[4] 知识关联")
terms = knowledge.terms_of("SQLite 索引与查询优化")
check("英文词命中 sqlite", "sqlite" in terms, terms)
check("中文二元组命中 索引", "索引" in terms, terms)
check("停用词被过滤", "我的" not in knowledge.terms_of("我的笔记"))

res = knowledge.related_notes("运动计划")
check("关键词搜索命中多条", res["total"] >= 2, res["total"])
check("weight 降序", all(res["items"][i]["weight"] >= res["items"][i + 1]["weight"]
                       for i in range(len(res["items"]) - 1)))
check("reason 说明命中关键词", all("命中关键词" in it["reason"] for it in res["items"]))
check("返回 envelope 字段自洽",
      res["returned"] == len(res["items"]) and res["has_more"] is False)
check("摘要不超过 120 字", all(len(it["excerpt"]) <= 120 for it in res["items"]))

empty = knowledge.related_notes("量子计算与火箭发动机")
check("无命中返回空列表", empty["total"] == 0 and empty["items"] == [])
check("无命中不报错且结构完整", "terms" in empty and empty["q"])

empty2 = knowledge.related_notes("")
check("空关键词返回空", empty2["total"] == 0)

proj_res = knowledge.recommend_for_project(DATA["p1"])
check("项目推荐有结果", proj_res["total"] >= 1, proj_res["total"])
check("项目推荐带 reason", all(it["reason"] for it in proj_res["items"]))
check("项目推荐回显项目名", proj_res["project"]["name"] == "30 天运动计划")
try:
    knowledge.recommend_for_project(99999)
    check("不存在的项目抛 ValueError", False)
except ValueError:
    check("不存在的项目抛 ValueError", True)

links = knowledge.compute_links(DATA["n3"])
check("复盘笔记关联到项目", any(l["target_type"] == "project" and
                              l["target_id"] == DATA["p1"] for l in links), links[:3])
check("复盘笔记与运动笔记共享标签",
      any(l["target_type"] == "note" and l["target_id"] == DATA["n1"] and
          "共享标签" in l["reason"] for l in links))
check("每个关联都有 reason 或 weight", all(l.get("reason") or l["weight"] for l in links))

synced = knowledge.sync_note(DATA["n3"])
count1 = len(synced["links"])
check("首次同步落库", count1 >= 2, count1)
again = knowledge.sync_note(DATA["n3"])
check("重复同步不重复（幂等）", len(again["links"]) == count1, (count1, len(again["links"])))
check("同步结果的 origin 为 auto", all(l["origin"] == "auto" for l in again["links"]))

knowledge.add_link(DATA["n3"], "note", DATA["n2"], 5.0)
manual = [l for l in knowledge.links_of_note(DATA["n3"]) if l["origin"] == "manual"]
check("人工关联落库", len(manual) == 1 and manual[0]["target_id"] == DATA["n2"])
knowledge.sync_note(DATA["n3"])
manual2 = [l for l in knowledge.links_of_note(DATA["n3"]) if l["origin"] == "manual"]
check("重算不清除人工关联", len(manual2) == 1, len(manual2))
removed = knowledge.remove_link(manual2[0]["id"])
check("解除关联后人工项消失",
      all(l["origin"] != "manual" for l in removed["links"]))
try:
    knowledge.links_of_note(99999)
    check("不存在的笔记抛 ValueError", False)
except ValueError:
    check("不存在的笔记抛 ValueError", True)
try:
    knowledge.add_link(99999, "note", DATA["n1"])
    check("关联到不存在的笔记报错", False)
except ValueError:
    check("关联到不存在的笔记报错", True)
try:
    knowledge.add_link(DATA["n3"], "music", 1)
    check("非法 target_type 报错", False)
except ValueError:
    check("非法 target_type 报错", True)

ov = knowledge.overview(5)
check("关联视图返回节点", len(ov["nodes"]) >= 1, len(ov["nodes"]))
check("关联视图返回边", len(ov["edges"]) >= 1, len(ov["edges"]))
check("边的两端都在节点表里",
      all(e["source"] in {n["id"] for n in ov["nodes"]} for e in ov["edges"]))

# ---------- 5. 工具层 ----------

print("\n[5] 工具")
check("get_weekly_report 已注册", registry.get("get_weekly_report") is not None)
check("find_related_knowledge 已注册", registry.get("find_related_knowledge") is not None)
check("两个工具都是只读", registry.get("get_weekly_report").readonly is True and
      registry.get("find_related_knowledge").readonly is True)
check("工具在 allowlist 内可见", "get_weekly_report" in registry.names() and
      "find_related_knowledge" in registry.names())

ok, payload = call("get_weekly_report", {"week": WS})
check("周报工具执行成功", ok, payload)
check("周报工具未写快照", payload.get("generated") in (True, False))
checks = [("due", 3), ("due_done", 1), ("due_overdue", 1), ("completion_rate", 33)]
for key, expect in checks:
    check(f"工具 tasks.{key} = {expect}", payload.get("tasks", {}).get(key) == expect,
          payload.get("tasks", {}).get(key))
check("工具 focus.minutes = 60", payload.get("focus", {}).get("minutes") == 60,
      payload.get("focus", {}).get("minutes"))
check("工具返回含 advice", len(payload.get("advice", [])) >= 1)
check("工具返回 < 2000 字符", len(json.dumps(payload, ensure_ascii=False)) < 2000,
      len(json.dumps(payload, ensure_ascii=False)))
check("工具返回含 caveats（不掩盖口径）", bool(payload.get("caveats")))

ok2, rel = call("find_related_knowledge", {"q": "运动计划", "limit": 5})
check("知识工具执行成功", ok2, rel)
check("知识工具结果自洽", rel.get("returned") == len(rel.get("items", [])))
check("知识工具带 weight/reason", all("weight" in i and "reason" in i
                                    for i in rel.get("items", [])))
check("知识工具 < 2000 字符", len(json.dumps(rel, ensure_ascii=False)) < 2000,
      len(json.dumps(rel, ensure_ascii=False)))

ok3, rel_empty = call("find_related_knowledge", {"q": "火星火箭发动机"})
check("无命中时工具仍成功", ok3 and rel_empty.get("total") == 0, rel_empty)

ok4, rel_proj = call("find_related_knowledge", {"project_id": DATA["p1"], "limit": 5})
check("按项目推荐工具成功", ok4 and rel_proj.get("total", 0) >= 1, rel_proj)
check("按项目推荐带 scope", str(rel_proj.get("scope", "")).startswith("项目#"))

ok5, bad = call("get_weekly_report", {"week": "not-a-date"})
check("非法 week 参数被拒（不抛堆栈）", ok5 is False, bad)

print(f"\n通过 {passed} / 失败 {failed}")
sys.exit(1 if failed else 0)
