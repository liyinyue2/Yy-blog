"""计划类只读工具（P2.4）：详情 / 进度 / 阶段任务。

三个工具都只读，数据全部来自 workspace.plan_phases 与 workspace.todos，
不存在任何"模型自行估算"的百分比入口。
"""
from pydantic import BaseModel, Field

from app.modules.ai.tools.paging import envelope, next_page_hint
from app.modules.ai.tools.registry import ToolSpec, registry
from app.modules.plans import service as plan_service

TASKS_PER_PHASE_CAP = 5    # 详情页只给概览，完整明细走 get_phase_tasks 分页


class GetPlanDetailsArgs(BaseModel):
    project_id: int = Field(default=0, ge=0,
                            description="计划项目 ID；传 0 时按 name 匹配，两者都空则返回计划清单")
    name: str = Field(default="", max_length=80,
                      description="计划名称关键词（项目名包含即可），project_id 优先")


class GetPlanProgressArgs(BaseModel):
    project_id: int = Field(default=0, ge=0,
                            description="计划项目 ID；传 0 时按 name 匹配")
    name: str = Field(default="", max_length=80, description="计划名称关键词")


class GetPhaseTasksArgs(BaseModel):
    project_id: int = Field(default=0, ge=0, description="计划项目 ID，传 0 用 name 匹配")
    name: str = Field(default="", max_length=80, description="计划名称关键词")
    phase_id: int = Field(default=0, ge=0, description="阶段 ID；传 0 时用 phase_name 匹配")
    phase_name: str = Field(default="", max_length=80, description="阶段名称关键词")
    done: int = Field(default=-1, ge=-1, le=1, description="筛选：-1 全部 / 0 未完成 / 1 已完成")
    limit: int = Field(default=30, ge=1, le=50, description="本页返回条数上限")
    offset: int = Field(default=0, ge=0, description="分页偏移，下一页传 next_offset")


def _resolve(project_id: int, name: str) -> int:
    """把 project_id / 名称 归一成一个计划项目 ID；找不到时给出候选清单。"""
    if project_id:
        if not plan_service.has_plan(project_id):
            raise ValueError(f"项目 {project_id} 没有分阶段计划")
        return int(project_id)
    plans = plan_service.list_plan_projects()
    if not plans:
        raise ValueError("当前没有任何分阶段计划")
    if not name.strip():
        options = "；".join(f"#{p['id']} {p['name']}" for p in plans[:8])
        raise ValueError(f"请提供 project_id 或 name。现有计划：{options}")
    key = name.strip().lower()
    hits = [p for p in plans if key in (p["name"] or "").lower()]
    if not hits:
        options = "；".join(f"#{p['id']} {p['name']}" for p in plans[:8])
        raise ValueError(f"没有名称包含「{name}」的计划。现有计划：{options}")
    if len(hits) > 1:
        options = "；".join(f"#{p['id']} {p['name']}" for p in hits)
        raise ValueError(f"「{name}」匹配到多个计划，请指定 project_id：{options}")
    return int(hits[0]["id"])


def _get_plan_details(args: GetPlanDetailsArgs) -> dict:
    pid = _resolve(args.project_id, args.name)
    detail = plan_service.plan_detail(pid)
    if detail is None:
        raise ValueError(f"项目 {pid} 没有阶段数据")
    phases = []
    for ph in detail["phases"]:
        tasks = ph["tasks"]
        # 只给概览字段：content 与 title 重复（title 已剥离阶段前缀），省下的预算留给更多任务
        trimmed = [{"id": t["id"], "title": t["title"], "done": t["done"],
                    "due": t["due"], "priority": t["priority"], "overdue": t["overdue"]}
                   for t in tasks[:TASKS_PER_PHASE_CAP]]
        item = {k: ph[k] for k in ("phase_id", "name", "objective", "deliverable",
                                   "start_date", "end_date", "status",
                                   "total", "done", "todo", "overdue", "rate")}
        item["tasks"] = trimmed
        if len(tasks) > len(trimmed):
            item["tasks_note"] = (f"该阶段共 {len(tasks)} 条任务，此处只列前 {len(trimmed)} 条；"
                                  f"完整清单用 get_phase_tasks(phase_id={ph['phase_id']})")
        phases.append(item)
    return {
        "project": {k: detail["project"][k] for k in ("id", "name", "summary", "status")},
        "plan": detail["plan"],
        "progress": detail["progress"],
        "phases": phases,
        "current_phase": detail["current_phase"],
        "next_phase": detail["next_phase"],
        "unassigned": detail["unassigned"],
    }


def _get_plan_progress(args: GetPlanProgressArgs) -> dict:
    pid = _resolve(args.project_id, args.name)
    data = plan_service.progress_only(pid)
    if data is None:
        raise ValueError(f"项目 {pid} 没有阶段数据")
    return data


def _get_phase_tasks(args: GetPhaseTasksArgs) -> dict:
    pid = _resolve(args.project_id, args.name)
    detail = plan_service.plan_detail(pid)
    if detail is None:
        raise ValueError(f"项目 {pid} 没有阶段数据")
    phase = None
    if args.phase_id:
        phase = next((p for p in detail["phases"] if p["phase_id"] == args.phase_id), None)
        if phase is None:
            raise ValueError(f"阶段 {args.phase_id} 不属于项目 {pid}")
    elif args.phase_name.strip():
        key = args.phase_name.strip().lower()
        phase = next((p for p in detail["phases"] if key in p["name"].lower()), None)
        if phase is None:
            names = "；".join(f"#{p['phase_id']} {p['name']}" for p in detail["phases"])
            raise ValueError(f"没有名称包含「{args.phase_name}」的阶段。现有阶段：{names}")
    else:
        cur = detail["current_phase"]
        if cur is None:
            raise ValueError("计划已全部完成，请指定 phase_id 查询具体阶段")
        phase = next(p for p in detail["phases"] if p["phase_id"] == cur["phase_id"])

    tasks = phase["tasks"]
    if args.done in (0, 1):
        tasks = [t for t in tasks if int(t["done"]) == args.done]
    page = envelope(tasks[args.offset:args.offset + args.limit], len(tasks),
                    args.limit, args.offset)
    page["phase"] = {"phase_id": phase["phase_id"], "name": phase["name"],
                     "status": phase["status"], "start_date": phase["start_date"],
                     "end_date": phase["end_date"], "rate": phase["rate"]}
    hint = next_page_hint(page)
    if hint:
        page["hint"] = hint
    return page


def register_plan_tools() -> None:
    if "get_plan_details" in registry.names():
        return
    registry.register(ToolSpec(
        name="get_plan_details",
        description="查看分阶段计划的完整结构：阶段目标/成果/时间范围、每阶段任务、"
                    "当前阶段与下一阶段。回答'我的计划是什么样''下一阶段要做什么'时用。",
        args_model=GetPlanDetailsArgs,
        handler=_get_plan_details,
    ))
    registry.register(ToolSpec(
        name="get_plan_progress",
        description="按真实待办完成状态计算计划进度：总任务/已完成/未完成/逾期、整体完成率、"
                    "各阶段完成率、当前与下一阶段，并附调整建议。"
                    "回答'完成了多少''哪些逾期''进度是否落后'时必须用它，不得自行估算百分比。",
        args_model=GetPlanProgressArgs,
        handler=_get_plan_progress,
    ))
    registry.register(ToolSpec(
        name="get_phase_tasks",
        description="查询某个阶段的任务清单（可按完成状态筛选并分页）。"
                    "不传 phase_id 时默认返回当前阶段。",
        args_model=GetPhaseTasksArgs,
        handler=_get_phase_tasks,
    ))
