"""P0 只读工具实现（5 个）。

全部走各模块的 service 层，不在工具里复制 SQL。
返回结构刻意精简：模型只需要判断"有什么/多少/什么状态"，
正文类字段一律截断，避免上下文膨胀。

安全边界：文件类工具只暴露元信息（名称/大小/类型/时间），
**不提供下载地址、不暴露磁盘路径**——模型无权据此读取文件内容。
"""
import sqlite3

from pydantic import BaseModel, Field

from app.modules.ai.tools.paging import envelope, next_page_hint
from app.modules.ai.tools.registry import ToolSpec, registry
from app.modules.cloud import service as cloud_service
from app.modules.projects import service as project_service
from app.modules.space import service as space_service
from app.modules.workspace import service as workspace_service

EXCERPT_LIMIT = 120


def _db_call(label: str, fn, *args, **kwargs):
    """数据库结构落后时给出可操作提示，而不是一句 OperationalError。"""
    try:
        return fn(*args, **kwargs)
    except sqlite3.OperationalError as exc:
        msg = str(exc)
        if "no such column" in msg or "no such table" in msg:
            raise ValueError(
                f"数据库结构与代码不一致（{msg}）。"
                f"请启动应用以执行自愈迁移，或运行 python -m app.scripts.migrate_v2") from exc
        raise ValueError(f"{label}查询失败：{msg}") from exc


# ---------- 参数模型（同时是给模型看的 JSON Schema） ----------

class SearchSpaceArgs(BaseModel):
    q: str = Field(min_length=1, max_length=80, description="搜索关键词，如项目名、笔记标题、文件名")


class ListTodosArgs(BaseModel):
    limit: int = Field(default=20, ge=1, le=50, description="本页返回条数上限（1-50）")
    offset: int = Field(default=0, ge=0, description="分页偏移；查下一页时传上一页的 next_offset")
    after_id: int = Field(default=0, ge=0,
                          description="游标分页：只返回 id 小于该值的记录，传上一页的 next_cursor；"
                                      "与 offset 二选一，游标模式按 id 倒序")
    done: int = Field(default=-1, ge=-1, le=1,
                      description="筛选状态：-1 全部，0 未完成，1 已完成")
    project_id: int = Field(default=-1, ge=-1,
                            description="只看某个项目的待办，传项目 ID；-1 全部，0 只看未归属任何项目的")


class ListProjectsArgs(BaseModel):
    visibility: str = Field(default="", description="可填 public / private，留空返回全部")
    limit: int = Field(default=20, ge=1, le=50, description="本页返回条数上限（1-50）")
    offset: int = Field(default=0, ge=0, description="分页偏移；查下一页时传上一页的 next_offset")
    after_id: int = Field(default=0, ge=0,
                          description="游标分页：只返回 id 小于该值的记录，传上一页的 next_cursor")


class ListPomodoroArgs(BaseModel):
    limit: int = Field(default=20, ge=1, le=50, description="返回最近多少条记录（1-50）")
    offset: int = Field(default=0, ge=0, description="分页偏移；查下一页时传上一页的 next_offset")
    after_id: int = Field(default=0, ge=0,
                          description="游标分页：只返回 id 小于该值的记录，传上一页的 next_cursor")
    project_id: int = Field(default=-1, ge=-1,
                            description="只看某个项目的专注记录，传项目 ID；-1 全部")


class FocusSummaryArgs(BaseModel):
    days: int = Field(default=7, ge=1, le=60, description="统计最近多少天，默认 7 天")


class ListFilesArgs(BaseModel):
    q: str = Field(default="", max_length=80, description="文件名关键词，留空返回最近文件")
    limit: int = Field(default=20, ge=1, le=50, description="本页返回条数上限（1-50）")
    offset: int = Field(default=0, ge=0, description="分页偏移；查下一页时传上一页的 next_offset")
    after_id: int = Field(default=0, ge=0,
                          description="游标分页：只返回 id 小于该值的记录，传上一页的 next_cursor")


# ---------- 处理器 ----------

def _search_space(args: SearchSpaceArgs) -> dict:
    result = _db_call("聚合搜索", space_service.search, args.q)
    groups = []
    for g in result.get("groups", []):
        items = []
        for it in g.get("items", []):
            item = {k: v for k, v in it.items()
                    if k in ("id", "title", "name", "kind", "status", "url", "due", "size", "artist")}
            for long_key in ("excerpt", "content"):
                if it.get(long_key):
                    item[long_key] = str(it[long_key])[:EXCERPT_LIMIT]
            items.append(item)
        groups.append({"type": g.get("type"), "label": g.get("label"),
                       "count": len(items), "items": items})
    out = {"q": result.get("q", ""), "groups": groups,
           "hit": sum(g["count"] for g in groups)}
    degraded = result.get("degraded") or []
    if degraded:
        out["degraded"] = degraded          # 如实告诉模型哪些类别没查到，而不是"就是没有"
    return out


def _list_todos(args: ListTodosArgs) -> dict:
    data = _db_call("待办", workspace_service.list_todos,
                    args.limit, args.offset, args.done, args.project_id, args.after_id)
    items = [{"id": r["id"], "content": (r["content"] or "")[:200],
              "done": bool(r["done"]), "due": r["due"] or "", "priority": r["priority"],
              "project": r.get("project_name") or ""}
             for r in data["items"]]
    # 游标模式下 service 把 offset 换算为已跳过条数，信封的 has_more 才自洽
    page = envelope(items, data["total"], args.limit, data["offset"])
    page["after_id"] = args.after_id
    hint = next_page_hint(page)
    if hint:
        page["hint"] = hint
    return page


def _list_projects(args: ListProjectsArgs) -> dict:
    data = _db_call("项目", project_service.list_projects_page,
                    args.visibility, args.limit, args.offset, args.after_id)
    items = [{"id": r["id"], "slug": r["slug"], "name": r["name"],
              "status": r["status"], "progress": r["progress"],
              "tech": (r.get("tech_stack") or [])[:8],
              "summary": (r["summary"] or "")[:EXCERPT_LIMIT]} for r in data["items"]]
    page = envelope(items, data["total"], args.limit, data["offset"])
    page["after_id"] = args.after_id
    hint = next_page_hint(page)
    if hint:
        page["hint"] = hint
    return page


def _list_pomodoro(args: ListPomodoroArgs) -> dict:
    data = _db_call("番茄钟", space_service.list_pomodoro,
                    args.limit, args.offset, args.project_id, args.after_id)
    items = [{"id": r["id"], "label": (r["label"] or "")[:60], "minutes": r["minutes"],
              "completed": bool(r["completed"]), "started_at": r["started_at"],
              "todo": (r.get("todo_content") or "")[:80],
              "project": r.get("project_name") or ""}
             for r in data["items"]]
    page = envelope(items, data["total"], args.limit, data["offset"])
    page["after_id"] = args.after_id
    page["today_completed"] = data["today"]
    page["returned_minutes"] = sum(i["minutes"] or 0 for i in items)
    hint = next_page_hint(page)
    if hint:
        page["hint"] = hint
    return page


def _focus_summary(args: FocusSummaryArgs) -> dict:
    data = _db_call("专注统计", space_service.focus_summary, args.days)
    by_project = [{"project": p["project_name"] or "(未归属)",
                   "sessions": p["sessions"], "minutes": p["minutes"]}
                  for p in data["by_project"]]
    return {"days": data["days"], "today_minutes": data["today"]["minutes"],
            "today_sessions": data["today"]["sessions"],
            "by_project": by_project, "by_day": data["by_day"][:10]}


def _list_files(args: ListFilesArgs) -> dict:
    data = _db_call("文件", cloud_service.list_files_page,
                    args.limit, args.offset, args.q, -1, args.after_id)
    # 只给元信息：不给下载地址、不给存储路径
    items = [{"id": r["id"], "name": r["original_name"], "size": r["size"],
              "type": r["mime"] or "未知", "starred": bool(r["is_starred"]),
              "created_at": r["created_at"]} for r in data["items"]]
    page = envelope(items, data["total"], args.limit, data["offset"])
    page["after_id"] = args.after_id
    hint = next_page_hint(page)
    if hint:
        page["hint"] = hint
    return page


# ---------- 注册 ----------

def register_readonly_tools() -> None:
    if registry.names():
        return
    registry.register(ToolSpec(
        name="search_space",
        description="在个人空间内做跨库聚合搜索，一次覆盖文章、笔记、项目、网盘文件、音乐、待办。"
                    "当用户问'有没有关于 X 的东西'时优先用它。",
        args_model=SearchSpaceArgs,
        handler=_search_space,
    ))
    registry.register(ToolSpec(
        name="list_todos",
        description="分页查询待办事项列表，可按完成状态与项目筛选。返回 total/returned/has_more/next_offset/next_cursor；用户要完整清单而 has_more 为真时，用 next_cursor 作为 after_id 继续查（并发写入下不会重复）。",
        args_model=ListTodosArgs,
        handler=_list_todos,
    ))
    registry.register(ToolSpec(
        name="list_projects",
        description="分页查询项目列表及其状态与完成进度。返回 total/returned/has_more/next_offset/next_cursor，优先用 next_cursor 作为 after_id 翻页。",
        args_model=ListProjectsArgs,
        handler=_list_projects,
    ))
    registry.register(ToolSpec(
        name="list_pomodoro",
        description="查询番茄钟专注记录与今日完成次数。用于回答'我今天专注了多久''最近的专注记录'。",
        args_model=ListPomodoroArgs,
        handler=_list_pomodoro,
    ))
    registry.register(ToolSpec(
        name="focus_summary",
        description="统计最近若干天的专注时长，并按项目聚合。用于回答'我这周时间花在哪了'"
                    "'哪个项目投入最多'——它把番茄钟记录换算成项目投入。",
        args_model=FocusSummaryArgs,
        handler=_focus_summary,
    ))
    registry.register(ToolSpec(
        name="list_files",
        description="分页查询私人网盘的文件元信息（名称、大小、是否收藏），不能下载文件内容。返回 total/returned/has_more/next_offset/next_cursor。",
        args_model=ListFilesArgs,
        handler=_list_files,
    ))
