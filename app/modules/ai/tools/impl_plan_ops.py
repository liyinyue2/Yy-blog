"""计划管理与决策类工具（P2.5）：差异分析 / 调整提案 / 风险清单。

三个工具都不直接改业务数据：
- `analyze_plan_gaps`、`get_plan_risks` 只读；
- `propose_plan_adjustment` 标记为写工具（readonly=False），因此会走引擎的确认流，
  确认后才写入 `plan_adjustments` 草稿；真正改 `todos` / `plan_phases` 的是
  前端确认卡上的「应用」按钮所对应的接口，模型无法绕过。

这样设计的原因：让"生成方案"和"应用方案"各有一道确认，模型最多只能提议。
"""
from pydantic import BaseModel, Field

from app.modules.ai.tools.impl_plan import _resolve
from app.modules.ai.tools.registry import ToolSpec, registry
from app.modules.plans import adjust, advice, alerts, analysis

GAP_KEEP = 6          # 工具结果里最多列出的差异条数（完整清单走接口）
TASK_ID_KEEP = 5


class AnalyzeGapsArgs(BaseModel):
    project_id: int = Field(default=0, ge=0,
                            description="计划项目 ID；传 0 时按 name 匹配")
    name: str = Field(default="", max_length=80, description="计划名称关键词，project_id 优先")


class ProposeAdjustmentArgs(BaseModel):
    project_id: int = Field(default=0, ge=0,
                            description="计划项目 ID；传 0 时按 name 匹配")
    name: str = Field(default="", max_length=80, description="计划名称关键词")
    shift_days: int = Field(default=0, ge=0, le=30,
                            description="顺延天数；传 0 表示由系统按偏差自动推算（1-30 天）")


class PlanRisksArgs(BaseModel):
    project_id: int = Field(default=0, ge=0,
                            description="计划项目 ID；传 0 表示全部计划，或配合 name 匹配")
    name: str = Field(default="", max_length=80, description="计划名称关键词")
    limit: int = Field(default=10, ge=1, le=50, description="最多返回多少条风险")
    include_advice: bool = Field(default=False,
                                 description="是否附带 AI 处理建议摘要（需要调用模型，"
                                             "通常 1-3 秒；模型不可用时为规则文案）。"
                                             "默认关闭以节省时间与成本")


def _gap_out(g: dict) -> dict:
    ev = dict(g.get("evidence") or {})
    ids = ev.get("task_ids")
    if isinstance(ids, list):
        ev["task_ids"] = ids[:TASK_ID_KEEP]
    return {"kind": g["kind"], "level": g["level"], "title": g["title"],
            "detail": g["detail"], "evidence": ev}


def _analyze(args: AnalyzeGapsArgs) -> dict:
    pid = _resolve(args.project_id, args.name)
    data = analysis.analyze_gaps(pid)
    if data is None:
        raise ValueError(f"项目 {pid} 没有分阶段计划")
    return {
        "project": {"id": data["project_id"], "name": data["name"]},
        "today": data["today"],
        "progress": data["progress"],
        "expected_rate": data["expected_rate"],
        "lag_points": data["lag_points"],
        "current_phase": (data["current_phase"] or {}).get("name", ""),
        "next_phase": (data["next_phase"] or {}).get("name", ""),
        "gaps": [_gap_out(g) for g in data["gaps"][:GAP_KEEP]],
        "summary": data["summary"],
        "suggested_shift_days": analysis.drift_days(data),
        "note": ("差异由 todos.done / due 与阶段日期现算，不得自行估算百分比；"
                 "需要调整时调用 propose_plan_adjustment，不要直接改日期"),
    }


def _propose(args: ProposeAdjustmentArgs) -> dict:
    pid = _resolve(args.project_id, args.name)
    res = adjust.build_proposal(pid, "reschedule", args.shift_days)
    diff = res["diff"]
    return {
        "ok": True,
        "adjustment_id": res["adjustment_id"],
        "status": res["status"],
        "title": res["title"],
        "reason": res["reason"],
        "summary": diff["summary"],
        "preview": {
            "todos": [{"id": t["id"], "title": t["title"],
                       "due": f"{t['before']['due']} → {t['after']['due']}"}
                      for t in diff["todos"][:GAP_KEEP]],
            "phases": [{"id": p["id"], "name": p["name"],
                        "end_date": f"{p['before']['end_date']} → {p['after']['end_date']}"}
                       for p in diff["phases"][:GAP_KEEP]],
        },
        "requires_confirmation": True,
        "next_step": ("已生成调整方案（草稿，业务数据未变）。请让用户在计划详情页核对前后对比后"
                      "点击「应用」，或调用 apply 接口；不要声称已经修改了截止日期"),
    }


def _risks(args: PlanRisksArgs) -> dict:
    if args.project_id or args.name.strip():
        pid = _resolve(args.project_id, args.name)
        data = analysis.analyze_gaps(pid)
        if data is None:
            raise ValueError(f"项目 {pid} 没有分阶段计划")
        items = [_gap_out(g) for g in data["gaps"]]
        existing = alerts.list_alerts(pid, "open", args.limit)
        out = {
            "project": {"id": pid, "name": data["name"]},
            "total": len(items),
            "items": items[:args.limit],
            "open_alert_counts": existing["open_counts"],
            "note": "风险等级 high/medium/info 由逾期数量、超期天数与落后百分点判定",
        }
        # P2.6：可选附带 AI 处理建议。默认关闭，只有调用方显式要求才花这次调用；
        # 建议文本只解释"怎么处理"，上面 items 里的数字仍是唯一数字来源。
        if args.include_advice:
            brief = advice.tool_brief(pid)
            if brief:
                out["advice"] = brief
                out["note"] += "；advice 为处理建议（source=model 或 rule），数字以 items 为准"
        return out

    existing = alerts.list_alerts(0, "open", args.limit)
    return {"project": None, "total": existing["total"],
            "items": [{"project_id": a["project_id"], "level": a["level"],
                       "kind": a["kind"], "title": a["title"]}
                      for a in existing["items"][:args.limit]],
            "open_alert_counts": existing["open_counts"],
            "note": "未指定项目时读取已落库的提醒；要重新体检请传 project_id"}


def register_plan_ops_tools() -> None:
    """注册计划管理工具（幂等）。"""
    if registry.get("analyze_plan_gaps") is None:
        registry.register(ToolSpec(
            name="analyze_plan_gaps",
            description="分析计划执行情况与实际进度的差异：逾期任务、阶段停滞、"
                        "时间进度落后、下阶段即将开始。回答'计划有什么问题''落后多少'时用，"
                        "差异全部由真实待办现算，不得自行估算。",
            args_model=AnalyzeGapsArgs,
            handler=_analyze,
        ))
    if registry.get("propose_plan_adjustment") is None:
        registry.register(ToolSpec(
            name="propose_plan_adjustment",
            description="根据实际偏差生成计划调整方案（顺延逾期任务与超期阶段），"
                        "返回调整前后对比。只生成草稿，不修改任何真实数据；"
                        "必须由用户在计划详情页确认后才会生效。",
            args_model=ProposeAdjustmentArgs,
            handler=_propose,
            readonly=False,
        ))
    if registry.get("get_plan_risks") is None:
        registry.register(ToolSpec(
            name="get_plan_risks",
            description="查询计划风险清单（逾期/停滞/落后/即将进入下一阶段）及未处理提醒数量。"
                        "回答'有哪些风险''需要我注意什么'时用。"
                        "需要额外的处理建议时把 include_advice 设为 true（会调用模型，稍慢）。",
            args_model=PlanRisksArgs,
            handler=_risks,
        ))
