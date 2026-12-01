"""Agent B 交付区：周报复盘与知识关联类工具（2 个只读工具）。

本文件由「交互与知识 Agent」独占，其他 Agent 不要修改。
工具名在本阶段锁定，不得改名（`.env` 的 allowlist 已按这两个名字预留，
改名后模型看不见工具）：

  get_weekly_report        只读：按周统计任务完成、专注时长、计划表现并给改进建议
  find_related_knowledge   只读：按关键词/项目关联笔记、项目、待办，返回关联依据

设计纪律：
- 数字全部由 `app.modules.reports.service` / `app.modules.knowledge.service` 现算，
  工具层只做裁剪与重命名，**不在这里写 SQL、也不让模型产生数字**；
- 返回精简（单次 < 2000 字符），列表用 `paging.envelope` 的信封；
- 两个工具都是只读：不生成周报快照（生成走 `POST /api/space/reports/weekly/generate`）。
共享文件（migrate_v2.py / tools/__init__.py / main.py / .env）由主控维护，不要改动。
"""
from pydantic import BaseModel, Field

from app.modules.ai.tools.paging import envelope, next_page_hint
from app.modules.ai.tools.registry import ToolSpec, registry
from app.modules.knowledge import service as knowledge_service
from app.modules.reports import service as report_service

EXCERPT_LIMIT = 80
ADVICE_LIMIT = 3


class WeeklyReportArgs(BaseModel):
    week: str = Field(default="", max_length=10,
                      description="该周任意一天，格式 YYYY-MM-DD；留空表示本周（周一到周日）")


class RelatedKnowledgeArgs(BaseModel):
    q: str = Field(default="", max_length=80,
                   description="要找的关键词/主题，例如「番茄钟」「SQLite 索引」")
    project_id: int = Field(default=-1, ge=-1,
                            description="按某个项目的目标推荐相关笔记时传项目 ID；-1 表示按关键词")
    limit: int = Field(default=6, ge=1, le=20, description="本页返回条数上限（1-20）")
    offset: int = Field(default=0, ge=0, description="分页偏移；查下一页时传上一页的 next_offset")


# ---------- 处理器 ----------

def _get_weekly_report(args: WeeklyReportArgs) -> dict:
    data = report_service.weekly(args.week)
    p = data["payload"]
    tasks, focus = p["tasks"], p["focus"]
    return {
        "week_start": data["week_start"],
        "week_end": data["week_end"],
        "generated": data["generated"],          # false = 无快照，本次现算
        "as_of": tasks["as_of"],
        "tasks": {
            "created": tasks["created"], "created_done": tasks["created_done"],
            "due": tasks["due"], "due_done": tasks["due_done"],
            "due_open": tasks["due_open"], "due_overdue": tasks["due_overdue"],
            "completion_rate": tasks["completion_rate"],
            "overdue_open": tasks["overdue_open"],
            "done_total": tasks["done_total"], "total": tasks["total"],
        },
        "focus": {
            "sessions": focus["sessions"], "minutes": focus["minutes"],
            "avg_minutes": focus["avg_minutes"], "active_days": focus["active_days"],
            "by_project": focus["by_project"][:4],
        },
        "plans": [{k: pl[k] for k in ("project_id", "name", "state", "total", "done",
                                      "overdue", "rate", "current_phase")}
                  for pl in p["plans"][:4]],
        "advice": [a["text"] for a in p["advice"][:ADVICE_LIMIT]],
        "summary": data["summary"],
        "caveats": p["caveats"],
    }


def _find_related_knowledge(args: RelatedKnowledgeArgs) -> dict:
    if args.project_id > 0:
        data = knowledge_service.recommend_for_project(args.project_id, args.limit, args.offset)
        scope = f"项目#{args.project_id}「{data['project']['name']}」"
    else:
        data = knowledge_service.related_notes(args.q, args.limit, args.offset)
        scope = f"关键词「{args.q}」" if args.q.strip() else "关键词（空）"
    items = [{"id": n["id"], "title": n["title"],
              "excerpt": (n["excerpt"] or "")[:EXCERPT_LIMIT],
              "weight": n["weight"], "reason": n["reason"]} for n in data["items"]]
    page = envelope(items, data["total"], data["limit"], data["offset"])
    page["scope"] = scope
    page["note"] = ("weight 由关键词命中数（标题权重更高）/ 标签共现数 / 同项目共现累加而来，"
                    "reason 给出关联依据；未命中任何线索时 items 为空，属正常结果。")
    hint = next_page_hint(page)
    if hint:
        page["hint"] = hint
    return page


# ---------- 注册 ----------

def register_report_tools() -> None:
    """注册周报与知识关联工具（幂等）。"""
    if registry.get("get_weekly_report") is None:
        registry.register(ToolSpec(
            name="get_weekly_report",
            description="生成/读取某一周的个人复盘数据：任务新增与到期完成情况、逾期数、"
                        "番茄钟专注时长（按天/按项目）、带阶段计划的表现、规则驱动的改进建议。"
                        "所有数字由数据库现算，你只需解读，不要自己编造或换算数字。"
                        "用户问'我上周做得怎么样''总结一下这周的效率'时用它。",
            args_model=WeeklyReportArgs,
            handler=_get_weekly_report,
        ))
    if registry.get("find_related_knowledge") is None:
        registry.register(ToolSpec(
            name="find_related_knowledge",
            description="在个人笔记里找与某主题相关的记录，或按某个项目的目标推荐相关笔记。"
                        "返回每条笔记的 weight（关联强度）与 reason（为什么关联：命中关键词/共享标签/"
                        "同项目）。回答'我以前记过关于 X 的笔记吗''这个项目有哪些资料'时用它，"
                        "不要凭记忆编造笔记内容。",
            args_model=RelatedKnowledgeArgs,
            handler=_find_related_knowledge,
        ))
