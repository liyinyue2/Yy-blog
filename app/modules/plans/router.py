"""计划详情 API：阶段、进度与建议（全部 require_admin，只读）。

进度一律由 plans.service 从 todos.done / due 现算，
接口不接受也不返回任何"模型生成的百分比"。
"""
from fastapi import APIRouter, Depends, HTTPException

from app.core.security import require_admin
from app.modules.plans import service as plan_service

router = APIRouter(prefix="/api/space/plans", tags=["plans"])


@router.get("")
def list_plans(user: dict = Depends(require_admin)):
    return {"items": plan_service.list_plan_projects()}


@router.get("/{project_id}")
def plan_detail(project_id: int, user: dict = Depends(require_admin)):
    detail = plan_service.plan_detail(project_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="该项目没有分阶段计划")
    return detail


@router.get("/{project_id}/progress")
def plan_progress(project_id: int, user: dict = Depends(require_admin)):
    data = plan_service.progress_only(project_id)
    if data is None:
        raise HTTPException(status_code=404, detail="该项目没有分阶段计划")
    return data


@router.get("/{project_id}/phases/{phase_id}/tasks")
def phase_tasks(project_id: int, phase_id: int, done: int = -1,
                user: dict = Depends(require_admin)):
    """某阶段的任务清单；done=-1 全部 / 0 未完成 / 1 已完成。"""
    detail = plan_service.plan_detail(project_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="该项目没有分阶段计划")
    phase = next((p for p in detail["phases"] if p["phase_id"] == phase_id), None)
    if phase is None:
        raise HTTPException(status_code=404, detail="阶段不存在或不属于该项目")
    tasks = phase["tasks"]
    if done in (0, 1):
        tasks = [t for t in tasks if int(t["done"]) == done]
    return {"phase_id": phase_id, "name": phase["name"], "total": len(tasks),
            "items": tasks}
