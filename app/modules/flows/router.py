"""AI 工作流编排接口：流程 CRUD + 手动运行 + 运行历史 + 定时调度。

校验策略同 calendar（2026-12-10 定）：pydantic 只管格式，语义校验在 handler
raise HTTPException(422)——service 抛 ValueError 一律转 422、KeyError 转 404。
静态路径（/runs、/schedules）必须注册在 /{flow_id} 之前。
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import require_admin
from app.modules.flows import service

router = APIRouter(prefix="/api/space/ai/flows", tags=["flows"])


class FlowBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    steps: list[dict] = Field(default_factory=list)
    stop_on_error: bool = True


class ScheduleBody(BaseModel):
    interval_minutes: int = Field(ge=1, le=43200)
    enabled: bool = True


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyError:
        raise HTTPException(status_code=404, detail="不存在") from None


@router.get("")
def list_flows(user: dict = Depends(require_admin)) -> dict:
    return {"ok": True, "items": service.list_flows()}


@router.post("")
def create_flow(body: FlowBody, user: dict = Depends(require_admin)) -> dict:
    flow = _guard(service.create_flow, body.name, body.steps, body.stop_on_error)
    return {"ok": True, "item": flow}


@router.get("/runs")
def list_runs(flow_id: int | None = Query(default=None), limit: int = Query(default=20, ge=1, le=100),
              user: dict = Depends(require_admin)) -> dict:
    return {"ok": True, "items": service.list_runs(flow_id, limit)}


@router.get("/schedules")
def list_schedules(user: dict = Depends(require_admin)) -> dict:
    return {"ok": True, "items": service.list_schedules()}


@router.put("/schedules/{flow_id}")
def set_schedule(flow_id: int, body: ScheduleBody, user: dict = Depends(require_admin)) -> dict:
    item = _guard(service.set_schedule, flow_id, body.interval_minutes, body.enabled)
    if item is None:
        raise HTTPException(status_code=404, detail="不存在")
    return {"ok": True, "item": item}


@router.delete("/schedules/{flow_id}")
def delete_schedule(flow_id: int, user: dict = Depends(require_admin)) -> dict:
    return {"ok": True, "deleted": service.delete_schedule(flow_id)}


@router.get("/{flow_id}")
def get_flow(flow_id: int, user: dict = Depends(require_admin)) -> dict:
    flow = service.get_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="不存在")
    return {"ok": True, "item": flow}


@router.put("/{flow_id}")
def update_flow(flow_id: int, body: FlowBody, user: dict = Depends(require_admin)) -> dict:
    flow = _guard(service.update_flow, flow_id, body.name, body.steps, body.stop_on_error)
    return {"ok": True, "item": flow}


@router.delete("/{flow_id}")
def delete_flow(flow_id: int, user: dict = Depends(require_admin)) -> dict:
    return {"ok": True, "deleted": service.delete_flow(flow_id)}


@router.post("/{flow_id}/run")
def run_flow(flow_id: int, user: dict = Depends(require_admin)) -> dict:
    try:
        run = service.run_flow(flow_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="不存在") from None
    return {"ok": True, "item": run}
