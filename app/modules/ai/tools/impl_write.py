"""P1 写入工具。

这些工具**不会在对话流中直接执行**：引擎识别到 readonly=False 时，
只会生成一条待确认动作（ai_tool_calls.status=pending），
等用户点击确认后由 actions.confirm() 真正落库。

首期能力：create_project / create_todo / create_project_with_todos。
既有的 update_todo / create_note / log_pomodoro 继续保留，避免删功能。
"""
from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.database import db
from app.modules.ai.tools.registry import ToolSpec, registry
from app.modules.plans import service as plan_service
from app.modules.projects import service as project_service
from app.modules.space import service as space_service
from app.modules.workspace import service as workspace_service


def _due_or_empty(v: str) -> str:
    v = (v or "").strip()
    if not v:
        return ""
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("截止日期必须是 YYYY-MM-DD 或留空") from exc
    return v


# ---------- 参数模型 ----------

class CreateTodoArgs(BaseModel):
    content: str = Field(default="", max_length=200, description="待办标题")
    title: str = Field(default="", max_length=200, description="待办标题（与 content 等价，填一个即可）")
    due: str = Field(default="", max_length=10, description="截止日期，格式 YYYY-MM-DD，可留空")
    priority: int = Field(default=0, ge=0, le=2, description="优先级：0 普通 / 1 重要 / 2 紧急")
    project_id: int = Field(default=0, ge=0, description="归属项目 ID（先用 list_projects 查），0 表示不归属")

    @field_validator("due")
    @classmethod
    def _due(cls, v: str) -> str:
        return _due_or_empty(v)

    @model_validator(mode="after")
    def _title(self):
        text = (self.content or self.title or "").strip()
        if not text:
            raise ValueError("待办标题不能为空")
        self.content = text[:200]
        return self


class CreateProjectArgs(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="项目名称")
    summary: str = Field(default="", max_length=500, description="一句话简介")
    status: str = Field(default="idea", description="状态：idea / building / maintained / archived")
    visibility: str = Field(default="private", description="可见性：private（推荐）或 public")

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        v = (v or "idea").strip()
        if v not in project_service.STATUSES:
            raise ValueError("status 只能是 idea / building / maintained / archived")
        return v

    @field_validator("visibility")
    @classmethod
    def _vis(cls, v: str) -> str:
        v = (v or "private").strip()
        if v not in project_service.VISIBILITIES:
            raise ValueError("visibility 只能是 public 或 private")
        return v


class TodoDraft(BaseModel):
    content: str = Field(default="", max_length=200, description="待办标题")
    title: str = Field(default="", max_length=200, description="待办标题（与 content 等价）")
    due: str = Field(default="", max_length=10, description="截止日期 YYYY-MM-DD，可留空")
    priority: int = Field(default=0, ge=0, le=2, description="优先级 0-2")

    @field_validator("due")
    @classmethod
    def _due(cls, v: str) -> str:
        return _due_or_empty(v)

    @model_validator(mode="after")
    def _title(self):
        text = (self.content or self.title or "").strip()
        if not text:
            raise ValueError("待办标题不能为空")
        self.content = text[:200]
        return self


class CreateProjectWithTodosArgs(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="项目名称")
    summary: str = Field(default="", max_length=500, description="项目简介")
    status: str = Field(default="idea", description="项目状态 idea/building/maintained/archived")
    todos: list[TodoDraft] = Field(min_length=1, max_length=10, description="初始待办列表")

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        v = (v or "idea").strip()
        if v not in project_service.STATUSES:
            raise ValueError("status 只能是 idea / building / maintained / archived")
        return v


class PlanTask(BaseModel):
    """计划中的单个任务。"""
    title: str = Field(min_length=1, max_length=200, description="任务标题")
    due: str = Field(default="", max_length=10, description="截止日期 YYYY-MM-DD，需合法")
    priority: int = Field(default=0, ge=0, le=2, description="优先级 0 普通 / 1 重要 / 2 紧急")

    @field_validator("due")
    @classmethod
    def _due(cls, v: str) -> str:
        return _due_or_empty(v)


class PlanPhase(BaseModel):
    """计划中的一个阶段。"""
    name: str = Field(min_length=1, max_length=80, description="阶段名称")
    days: str = Field(default="", max_length=40, description="阶段时间范围，如「第 1-10 天」")
    objective: str = Field(default="", max_length=200, description="本阶段学习目标")
    deliverable: str = Field(default="", max_length=200, description="本阶段成果")
    tasks: list[PlanTask] = Field(min_length=1, max_length=20, description="本阶段的具体任务")


class CreateLearningPlanArgs(BaseModel):
    """结构化学习/工作计划：项目 + 分阶段任务。

    用于「为期 N 天的学习计划」这类需求，生成真正的分阶段计划，
    而不是几条笼统待办。主题必须严格围绕用户明确提出的方向。
    """
    plan_name: str = Field(min_length=1, max_length=120, description="计划名称（也用作项目名）")
    goal: str = Field(default="", max_length=300, description="学习总目标，一句话概括")
    total_days: int = Field(default=30, ge=1, le=365, description="计划总周期（天）")
    phases: list[PlanPhase] = Field(min_length=1, max_length=12, description="阶段列表")


class UpdateTodoArgs(BaseModel):
    id: int = Field(ge=1, description="待办 ID（先用 list_todos 查出来）")
    content: str | None = Field(default=None, max_length=200, description="新的内容，不改就留空")
    done: bool | None = Field(default=None, description="是否完成")
    due: str | None = Field(default=None, max_length=10, description="新的截止日期 YYYY-MM-DD，清空传空字符串")
    priority: int | None = Field(default=None, ge=0, le=2, description="新的优先级 0-2")
    project_id: int | None = Field(default=None, ge=0, description="改归属项目，0 表示移出项目")

    @field_validator("due")
    @classmethod
    def _due(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _due_or_empty(v)


class CreateNoteArgs(BaseModel):
    title: str = Field(default="", max_length=200, description="笔记标题")
    content: str = Field(min_length=1, max_length=20000, description="笔记正文，支持简单 HTML 标签")


class LogPomodoroArgs(BaseModel):
    label: str = Field(default="", max_length=120, description="这次专注在做什么（可留空）")
    minutes: int = Field(default=25, ge=1, le=180, description="专注时长（分钟）")
    todo_id: int = Field(default=0, ge=0, description="关联的待办 ID（可选，先用 list_todos 查）")
    project_id: int = Field(default=0, ge=0, description="关联的项目 ID（可选，可留空）")


# ---------- 处理器 ----------

def _create_todo(args: CreateTodoArgs) -> dict:
    new_id = workspace_service.create_todo(
        args.content, args.due, args.priority, False, args.project_id, source="agent")
    return {"ok": True, "id": new_id, "content": args.content.strip()[:200],
            "due": args.due or "未设置", "priority": args.priority,
            "project_id": args.project_id}


def _create_project(args: CreateProjectArgs) -> dict:
    return project_service.create_project(
        name=args.name, summary=args.summary, status=args.status,
        visibility=args.visibility, uniquify_slug=True, source="agent")


def _create_project_with_todos(args: CreateProjectWithTodosArgs) -> dict:
    """同一连接内创建项目再挂待办；失败则回滚，避免半成品。"""
    conn = db.conn()
    conn.execute("BEGIN")
    try:
        proj = project_service.create_project(
            name=args.name, summary=args.summary, status=args.status,
            visibility="private", uniquify_slug=True, source="agent", commit=False)
        created = []
        for item in args.todos:
            tid = workspace_service.create_todo(
                item.content, item.due, item.priority, False, proj["id"],
                source="agent", commit=False)
            created.append({
                "id": tid, "content": item.content, "due": item.due or "未设置",
                "priority": item.priority, "project_id": proj["id"],
            })
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"ok": True, "project": proj, "todos": created,
            "created_count": 1 + len(created)}


def _create_learning_plan(args: CreateLearningPlanArgs) -> dict:
    """创建一个项目 + 阶段实体 + 分阶段任务，同一连接内提交，失败回滚。

    阶段写入 workspace.plan_phases（与 todos 同库），任务通过 phase_id 真实关联；
    「阶段名｜任务标题」前缀保留作为历史兼容与可读兜底，但不再是唯一关联手段。
    """
    conn = db.conn()
    conn.execute("BEGIN")
    try:
        proj = project_service.create_project(
            name=args.plan_name,
            summary=(args.goal or args.plan_name)[:500],
            status="building", visibility="private",
            uniquify_slug=True, source="agent", commit=False)
        phase_ids = plan_service.create_phases(
            proj["id"],
            [p.model_dump() for p in args.phases],
            anchor=date.today(), commit=False)
        task_ids: list[int] = []
        phase_task_ids: list[list[int]] = []
        for pi, phase in enumerate(args.phases):
            group: list[int] = []
            for t in phase.tasks:
                title = f"{phase.name}｜{t.title}"
                tid = workspace_service.create_todo(
                    title, t.due, t.priority, False, proj["id"],
                    source="agent", commit=False)
                conn.execute("UPDATE workspace.todos SET phase_id = ? WHERE id = ?",
                             (phase_ids[pi], tid))
                task_ids.append(tid)
                group.append(tid)
            phase_task_ids.append(group)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    phases_out = [{
        "phase_id": phase_ids[i], "name": p.name, "days": p.days or "",
        "task_count": len(p.tasks), "task_ids": phase_task_ids[i],
    } for i, p in enumerate(args.phases)]
    return {
        "ok": True,
        "project": {"id": proj["id"], "name": proj["name"], "slug": proj["slug"]},
        "plan_name": args.plan_name,
        "goal": args.goal,
        "total_days": args.total_days,
        "phase_count": len(args.phases),
        "task_count": len(task_ids),
        "task_ids": task_ids,
        "phases": phases_out,
    }


def _update_todo(args: UpdateTodoArgs) -> dict:
    current = workspace_service.get_todo(args.id)
    if current is None:
        raise ValueError(f"待办 {args.id} 不存在")
    content = current["content"] if args.content is None else args.content
    done = bool(current["done"]) if args.done is None else args.done
    due = current["due"] if args.due is None else args.due
    priority = current["priority"] if args.priority is None else args.priority
    project_id = int(current.get("project_id") or 0) if args.project_id is None else args.project_id
    if not workspace_service.update_todo(
            args.id, content, done, due, priority, project_id, source="agent"):
        raise ValueError(f"待办 {args.id} 不存在")
    return {"ok": True, "id": args.id, "content": content[:200], "done": done,
            "due": due or "未设置", "priority": priority, "project_id": project_id}


def _create_note(args: CreateNoteArgs) -> dict:
    new_id = workspace_service.create_note(args.title, args.content, source="agent")
    return {"ok": True, "id": new_id, "title": args.title or "(无标题)"}


def _log_pomodoro(args: LogPomodoroArgs) -> dict:
    new_id = space_service.create_pomodoro(
        args.label, args.minutes, True, args.todo_id, args.project_id, source="agent")
    return {"ok": True, "id": new_id, "label": args.label or "(未命名)",
            "minutes": args.minutes, "todo_id": args.todo_id, "project_id": args.project_id}


WRITE_SPECS = [
    ToolSpec(
        name="create_project",
        description="创建一个个人项目。属于写入操作，只会生成待确认提案，用户确认后才会真正创建。",
        args_model=CreateProjectArgs, handler=_create_project, readonly=False,
    ),
    ToolSpec(
        name="create_todo",
        description="新建一条待办事项。属于写入操作，需要用户确认后才会真正创建。",
        args_model=CreateTodoArgs, handler=_create_todo, readonly=False,
    ),
    ToolSpec(
        name="create_project_with_todos",
        description="创建项目并同时生成若干关联待办。适合「建一个学习项目并安排初始任务」这类完整场景。"
                    "属于写入操作，用户确认后才会落库；待办会自动挂到新建项目的真实 ID 上。",
        args_model=CreateProjectWithTodosArgs, handler=_create_project_with_todos, readonly=False,
    ),
    ToolSpec(
        name="create_learning_plan",
        description="创建一个结构化的分阶段学习/工作计划（如「30 天网络运维学习计划」）：生成一个项目，"
                    "并为其创建分阶段任务待办。每个阶段包含名称、时间范围、学习目标、阶段成果和具体任务；"
                    "每个任务需给出合法的截止日期(YYYY-MM-DD)。"
                    "必须严格围绕用户明确提出的学习方向，绝不添加无关主题（例如网络运维计划不得加入英语学习）。"
                    "属于写入操作，用户确认后才会落库。",
        args_model=CreateLearningPlanArgs, handler=_create_learning_plan, readonly=False,
    ),
    ToolSpec(
        name="update_todo",
        description="修改已有待办（内容/完成状态/截止日期/优先级）。只改传入的字段。需要用户确认。",
        args_model=UpdateTodoArgs, handler=_update_todo, readonly=False,
    ),
    ToolSpec(
        name="create_note",
        description="新建一条私人笔记。需要用户确认后才能写入。",
        args_model=CreateNoteArgs, handler=_create_note, readonly=False,
    ),
    ToolSpec(
        name="log_pomodoro",
        description="记录一次已完成的番茄钟专注。需要用户确认。",
        args_model=LogPomodoroArgs, handler=_log_pomodoro, readonly=False,
    ),
]


def register_write_tools() -> None:
    """仅在 AGENT_ALLOW_WRITE 开启时调用；按名称幂等，不重复注册。"""
    for spec in WRITE_SPECS:
        if registry.get(spec.name) is None:
            registry.register(spec)
