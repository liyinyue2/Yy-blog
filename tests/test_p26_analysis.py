"""P2.6 AI 分析能力回归（隔离库 C:/tmp/p26c，进程内运行，不打外网）。

覆盖两条路径与三处约束：

一、模型可用：周报 `analysis.source="model"`、文本落进 `payload_json.analysis`、
    快照落库、`latest()` 带 `analysis_source`；
二、模型不可用：无配置 / 超时 / HTTP 500 / 空输出 一律 `source="rule"`、
    文本非空、错误可读，绝不抛异常；
三、数字来源：payload 的统计值必须与直查 SQL 一致，模型文本里编造的数字
    不得影响任何统计字段（模型只写解读）；
四、成本控制：GET 不触发模型（调用计数为 0）、建议接口命中缓存不重复调用、
    数据变化后指纹失效重算、TTL 过期重算、refresh 强制重算；
五、工具契约：`get_plan_risks` 的 `include_advice` 默认 false，开启后附加建议
    且 items 不变。

用法：.venv/Scripts/python.exe tests/test_p26_analysis.py
"""
import os
import sys
import urllib.error
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

DB_DIR = os.environ.get("P26_DB_DIR", "C:/tmp/p26c")
os.environ["DATABASE_DIR"] = DB_DIR
os.environ.setdefault("AGENT_TOOL_ALLOWLIST", "")
Path(DB_DIR).mkdir(parents=True, exist_ok=True)
for _p in Path(DB_DIR).glob("*.db*"):
    _p.unlink()

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                       # noqa: E402
from app.modules.ai import analyst                                     # noqa: E402
from app.modules.ai.tools import registry                              # noqa: E402
from app.modules.ai.tools.executor import execute_tool                 # noqa: E402
from app.modules.ai.tools.impl_plan_ops import PlanRisksArgs           # noqa: E402
from app.modules.plans import advice as advice_mod                     # noqa: E402
from app.modules.plans import analysis                                 # noqa: E402
from app.modules.plans import service as plan_service                  # noqa: E402
from app.modules.projects import service as project_service            # noqa: E402
from app.modules.reports import service as reports                     # noqa: E402
from app.modules.workspace import service as workspace_service         # noqa: E402
from app.scripts.migrate_v2 import run as migrate                      # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
TODAY = date.today()
passed = 0
failed = 0

POSTS: list[list[dict]] = []          # 每次模型调用的 messages，用于计数
ORIG_CFG = analyst._cfg
ORIG_POST = analyst._post
FAKE_TEXT = ("「本周表现分析」完成率只有 33%，写的任务比做的多，属于典型的高估产能。\n"
             "「下周行动建议」把下周到期任务压到 3 项以内；每晚留 30 分钟专门清逾期。"
             "（注意：此处 999% 是模型编造的数字，不应出现在任何统计字段里）")


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def cfg_ok():
    return SimpleNamespace(base_url="http://mock.local/v1", model="mock-model-1",
                           api_key="test-key", timeout=20, source="env", has_key=True)


def cfg_none():
    return None


def install(return_text=None, exc=None, cfg=cfg_ok):
    """替换配置与网络层，记录调用次数。"""
    POSTS.clear()
    analyst._cfg = cfg

    def _fake(cfg_, messages, timeout=0):
        POSTS.append(messages)
        if exc is not None:
            raise exc
        return return_text if return_text is not None else FAKE_TEXT

    analyst._post = _fake


def restore():
    analyst._cfg = ORIG_CFG
    analyst._post = ORIG_POST


def build_plan(name="P2.6 分析测试计划", overdue_days=5, stall_days=10):
    """两阶段计划：适应期已超期且任务全逾期，提升期正常 —— 必然产出多条 gap。"""
    conn = db.conn()
    conn.execute("BEGIN")
    pid = project_service.create_project(
        name=name, summary="x", status="building", visibility="private",
        uniquify_slug=True, source="test", commit=False)["id"]
    phases = [
        {"name": "适应期", "objective": "打基础", "deliverable": "完成 3 次",
         "start_date": (TODAY - timedelta(days=stall_days + 10)).isoformat(),
         "end_date": (TODAY - timedelta(days=stall_days)).isoformat(), "sort_order": 0},
        {"name": "提升期", "objective": "加量", "deliverable": "完成 2 次",
         "start_date": (TODAY - timedelta(days=5)).isoformat(),
         "end_date": (TODAY + timedelta(days=10)).isoformat(), "sort_order": 1},
    ]
    plan_service.create_phases(pid, phases, commit=False)
    phs = plan_service.list_phases(pid)
    for i in range(3):
        tid = workspace_service.create_todo(
            f"适应期｜任务{i + 1}", (TODAY - timedelta(days=overdue_days)).isoformat(),
            1, False, pid, source="test", commit=False)
        plan_service.link_todo(tid, phs[0]["id"])
    conn.commit()
    return pid


def raw_due_count(week_start, week_end):
    return db.conn().execute(
        "SELECT COUNT(*) AS n FROM workspace.todos"
        " WHERE due <> '' AND due BETWEEN ? AND ?", (week_start, week_end)).fetchone()["n"]


def _tool(name, raw_args):
    """execute_tool 返回 {ok, result(JSON 字符串), ...}，这里解出业务结果。"""
    import json as _j
    out = execute_tool(name, raw_args, USER)
    data = _j.loads(out["result"])
    if not out["ok"]:
        raise AssertionError(f"工具执行失败：{data}")
    return data


def main():
    migrate(quiet=True)
    db.init()
    conn = db.conn()

    print("\n【零】造数：1 个两阶段计划 + 3 条本周任务")
    pid = build_plan()
    week_start, week_end = reports.week_range(TODAY.isoformat())
    workspace_service.create_todo("本周已完成项", TODAY.isoformat(), 0, True, 0,
                                 source="test")          # due=今天, done
    workspace_service.create_todo("本周未完成项", TODAY.isoformat(), 1, False, 0,
                                 source="test")          # due=今天, 未完成
    workspace_service.create_todo("本周逾期项", (TODAY - timedelta(days=2)).isoformat(),
                                 2, False, 0, source="test")
    gaps = analysis.analyze_gaps(pid)
    check("① 造数可产出差异", gaps is not None and len(gaps["gaps"]) >= 2,
          str(gaps and [g["kind"] for g in gaps["gaps"]]))

    # ---------------- 一、模型可用路径 ----------------
    print("\n【一】模型可用：周报 AI 分析")
    install()
    gen = reports.generate(TODAY.isoformat())
    a = gen["analysis"]
    check("② generate 的 analysis.source = model", a["source"] == "model", a["source"])
    check("③ 分析正文取自模型输出", a["text"] == FAKE_TEXT, a["text"][:40])
    check("④ 记录模型名", a["model"] == "mock-model-1", a["model"])
    check("⑤ 记录生成时间", bool(a["generated_at"]), a["generated_at"])
    check("⑥ 模型失败字段为空串", a["error"] == "", a["error"])
    check("⑦ 只调用一次模型（不重试）", len(POSTS) == 1, str(len(POSTS)))

    row = conn.execute("SELECT payload_json, summary FROM weekly_reports"
                       " WHERE week_start = ? AND week_end = ?",
                       (week_start, week_end)).fetchone()
    import json as _json
    stored = _json.loads(row["payload_json"])
    check("⑧ analysis 落进 payload_json（无新表新列）",
          (stored.get("analysis") or {}).get("text") == FAKE_TEXT)
    check("⑨ summary 列仍是规则摘要（含数字）",
          row["summary"] == reports.build_rule_summary(
              week_start, week_end, stored["tasks"], stored["focus"],
              stored["advice"]) and row["summary"] != FAKE_TEXT)

    # ---------------- 三、数字来源一致性 ----------------
    print("\n【二】数字来源：模型文本不得影响统计字段")
    live = reports.compute(week_start, week_end)
    check("⑩ payload.tasks 与直查 SQL 一致",
          stored["tasks"]["due"] == raw_due_count(week_start, week_end),
          f"{stored['tasks']['due']} vs {raw_due_count(week_start, week_end)}")
    check("⑪ 模型路径与现算路径的统计字段完全相同",
          stored["tasks"] == live["tasks"] and stored["focus"] == live["focus"])
    check("⑫ 模型编造的 999 只出现在文本里",
          "999" in a["text"] and "999" not in row["summary"]
          and "999" not in str(stored["tasks"]))
    latest = reports.latest()
    check("⑬ latest() 暴露 analysis 与 analysis_source",
          latest["analysis_source"] == "model" and latest["analysis"]["text"] == FAKE_TEXT)

    # ---------------- 四、GET 不触发模型 ----------------
    print("\n【三】GET 路径不调用模型")
    install()
    same = reports.weekly(TODAY.isoformat())
    check("⑭ 命中快照的 GET 不调用模型", len(POSTS) == 0, str(len(POSTS)))
    check("⑮ 快照 GET 返回 model 来源",
          same["analysis_source"] == "model" and same["generated"] is True)
    old = reports.weekly("2019-01-07")
    check("⑯ 无快照的 GET 也不调用模型", len(POSTS) == 0, str(len(POSTS)))
    check("⑰ 无快照时来源标注 rule 且带提示",
          old["analysis_source"] == "rule"
          and old["analysis"]["error"] == reports.NO_SNAPSHOT
          and old["analysis"]["text"] == old["summary"])
    check("⑱ 无快照时不写库",
          conn.execute("SELECT COUNT(*) AS n FROM weekly_reports WHERE week_start='2019-01-07'"
                       ).fetchone()["n"] == 0)

    # ---------------- 五、降级 ----------------
    print("\n【四】降级：四种失败形态都回退规则")
    install(cfg=cfg_none)
    no_cfg = analyst.analyze("weekly", {"tasks": {}, "focus": {}}, fallback="规则兜底A")
    check("⑲ 无配置 → source=rule", no_cfg["source"] == "rule")
    check("⑳ 无配置 → 使用调用方给的回退文本",
          no_cfg["text"] == "规则兜底A" and no_cfg["model"] == "", str(no_cfg))
    check("㉑ 无配置 → 错误可读", "未配置" in no_cfg["error"], no_cfg["error"])

    install(exc=TimeoutError("timed out"))
    timed = analyst.analyze("weekly", {"tasks": {}}, fallback="规则兜底B")
    check("㉒ 超时 → source=rule 且标注超时",
          timed["source"] == "rule" and "超时" in timed["error"], timed["error"])
    check("㉓ 超时 → duration_ms 有值（记录等待成本）", timed["duration_ms"] >= 0)

    install(exc=urllib.error.HTTPError("http://mock.local/v1/chat/completions", 500,
                                       "boom", {}, None))
    http_err = analyst.analyze("advice", {"gaps": []}, fallback="规则兜底C")
    check("㉔ HTTP 500 → 回退且带状态码",
          http_err["source"] == "rule" and "500" in http_err["error"], http_err["error"])

    install(return_text="   ")
    empty = analyst.analyze("weekly", {"tasks": {}}, fallback="规则兜底D")
    check("㉕ 空输出 → 回退", empty["source"] == "rule" and "空内容" in empty["error"],
          empty["error"])

    install(cfg=cfg_none)
    gen2 = reports.generate(TODAY.isoformat())
    check("㉖ 无模型时 generate 仍返回 200 语义与规则文本",
          gen2["generated"] is True and gen2["analysis_source"] == "rule"
          and gen2["analysis"]["text"] == gen2["summary"])
    latest2 = reports.latest()
    check("㉗ 无模型时 latest() 来源为 rule", latest2["analysis_source"] == "rule")
    check("㉘ build_summary 旧名仍可用（向后兼容）",
          reports.build_summary is reports.build_rule_summary)

    # ---------------- 六、建议接口与缓存 ----------------
    print("\n【五】计划建议：缓存、指纹、依据")
    advice_mod.clear()
    install()
    first = advice_mod.build(pid)
    check("㉙ 建议走模型路径", first["source"] == "model" and first["advice"] == FAKE_TEXT,
          first["source"])
    check("㉚ 首次未命中缓存", first["cached"] is False)
    check("㉛ 建议只调用一次模型", len(POSTS) == 1, str(len(POSTS)))
    fields = {b["field"] for b in first["based_on"]}
    need = {"project_id", "progress.total", "progress.done", "progress.todo",
            "progress.overdue", "progress.rate", "expected_rate", "lag_points",
            "gap_count", "gaps.kind", "gaps.levels", "overdue_task_ids", "plan.total_days"}
    check("㉜ based_on 覆盖全部依据字段", need <= fields, str(sorted(need - fields)))
    data_now = analysis.analyze_gaps(pid)
    rate_item = next(b for b in first["based_on"] if b["field"] == "progress.rate")
    check("㉝ based_on 的取值与差异分析一致",
          rate_item["value"] == data_now["progress"]["rate"], str(rate_item))
    check("㉞ based_on 的 gap.kind 与真实差异一致",
          next(b for b in first["based_on"] if b["field"] == "gaps.kind")["value"]
          == [g["kind"] for g in data_now["gaps"]])

    POSTS.clear()
    second = advice_mod.build(pid)
    check("㉟ 同指纹二次调用命中缓存", second["cached"] is True and len(POSTS) == 0,
          f"cached={second['cached']} posts={len(POSTS)}")
    check("㊱ 缓存命中不改写结论", second["advice"] == first["advice"])

    POSTS.clear()
    forced = advice_mod.build(pid, use_cache=False)
    check("㊲ refresh 绕过缓存重新调用", forced["cached"] is False and len(POSTS) == 1)

    POSTS.clear()
    target = conn.execute("SELECT id FROM workspace.todos WHERE project_id = ? LIMIT 1",
                          (pid,)).fetchone()["id"]
    conn.execute("UPDATE workspace.todos SET done = 1, completed_at = datetime('now')"
                 " WHERE id = ?", (target,))
    conn.commit()
    changed = advice_mod.build(pid)
    check("㊳ 数据变化使指纹失效并重算",
          changed["cached"] is False and len(POSTS) == 1, str(len(POSTS)))
    check("㊴ 重算后依据里的完成数已更新",
          next(b for b in changed["based_on"] if b["field"] == "progress.done")["value"]
          == analysis.analyze_gaps(pid)["progress"]["done"])

    POSTS.clear()
    # 模拟 TTL 过期：把已缓存条目的过期时间戳归零（CACHE_TTL 在写入时已固化）
    fp_before, _, stored_before = advice_mod._CACHE[pid]
    advice_mod._CACHE[pid] = (fp_before, 0.0, stored_before)
    expired = advice_mod.build(pid)
    check("㊵ TTL 过期后重算", expired["cached"] is False and len(POSTS) == 1,
          f"cached={expired['cached']} posts={len(POSTS)}")

    install(cfg=cfg_none)
    advice_mod.clear()
    rule_adv = advice_mod.build(pid)
    check("㊶ 无模型时建议回退规则文案",
          rule_adv["source"] == "rule" and rule_adv["advice"].strip() != "",
          rule_adv["source"])
    check("㊷ 规则文案逐条引用差异标题",
          all(g["title"] in rule_adv["advice"] for g in analysis.analyze_gaps(pid)["gaps"][:3]),
          rule_adv["advice"][:60])
    check("㊸ 无分阶段计划的项目返回 None", advice_mod.build(999999) is None)

    # ---------------- 七、工具契约 ----------------
    print("\n【六】get_plan_risks 的 include_advice")
    install()
    advice_mod.clear()
    check("㊹ include_advice 默认 false", PlanRisksArgs().include_advice is False)
    plain = _tool("get_plan_risks", {"project_id": pid})
    check("㊺ 默认不附带建议", "advice" not in plain and plain["total"] > 0,
          str(list(plain.keys())))
    check("㊻ 默认不触发模型调用", len(POSTS) == 0, str(len(POSTS)))
    with_adv = _tool("get_plan_risks", {"project_id": pid, "include_advice": True})
    check("㊼ 开启后附带建议", "advice" in with_adv
          and with_adv["advice"]["source"] in ("model", "rule"),
          str(with_adv.get("advice")))
    check("㊽ 开启建议不改变风险条目",
          with_adv["total"] == plain["total"] and with_adv["items"] == plain["items"])
    check("㊾ 建议正文受长度上限约束",
          len(with_adv["advice"]["text"]) <= advice_mod.TOOL_TEXT_CAP + 1,
          str(len(with_adv["advice"]["text"])))

    restore()

    print(f"\n{'=' * 56}\n通过 {passed} 项，失败 {failed} 项\n{'=' * 56}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
