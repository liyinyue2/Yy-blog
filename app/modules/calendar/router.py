"""日程接口：管理端 CRUD + 月视图展开列表。

校验策略（2026-12-10 定）：格式交给 pydantic 原生约束（pattern/min_length，
其 errors() 可 JSON 序列化）；语义校验（日期真实存在、时间范围、规则枚举）
在 handler 里 raise HTTPException(422)——**不用 field_validator 抛 ValueError**：
app 的全局 RequestValidationError 处理器直接 json.dumps(exc.errors())，
自定义 ValueError 会进 ctx 导致 500（TypeError: not JSON serializable）。
"""
import re
from datetime import date as _date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import require_admin
from app.modules.calendar import service

router = APIRouter(tags=["calendar"])

DATE_RE = r"^\d{4}-\d{2}-\d{2}$"
TIME_RE = r"^\d{2}:\d{2}$"


class EventBody(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    day: str = Field(pattern=DATE_RE)
    start_time: str = Field(default="")
    end_time: str = Field(default="")
    place: str = Field(default="", max_length=60)
    note: str = Field(default="", max_length=500)
    repeat_rule: str = Field(default="none")
    repeat_until: str = Field(default="")


def _ensure_valid(body: EventBody) -> None:
    for field, value in (("day", body.day), ("repeat_until", body.repeat_until)):
        if value:
            if not re.fullmatch(DATE_RE, value):
                raise HTTPException(status_code=422, detail=f"{field} 格式非法")
            try:
                _date.fromisoformat(value)
            except ValueError:
                raise HTTPException(status_code=422, detail=f"{field} 非法日期")
    for field, value in (("start_time", body.start_time), ("end_time", body.end_time)):
        if value and (not re.fullmatch(TIME_RE, value) or int(value[:2]) > 23 or int(value[3:]) > 59):
            raise HTTPException(status_code=422, detail=f"{field} 时间非法")
    if body.repeat_rule not in service.REPEAT_RULES:
        raise HTTPException(status_code=422, detail="repeat_rule 非法")


@router.get("/api/calendar/events")
def list_events(month: str = Query(pattern=r"^\d{4}-\d{2}$"),
                user: dict = Depends(require_admin)) -> dict:
    if not (1 <= int(month.split("-")[1]) <= 12):
        raise HTTPException(status_code=422, detail="月份非法")
    return {"ok": True, "month": month, "items": service.list_month(month)}


@router.post("/api/calendar/events")
def create_event(body: EventBody, user: dict = Depends(require_admin)) -> dict:
    _ensure_valid(body)
    ev = service.create_event(body.model_dump(), user["username"], "")
    return {"ok": True, "event": ev}


@router.put("/api/calendar/events/{event_id}")
def update_event(event_id: int, body: EventBody,
                 user: dict = Depends(require_admin)) -> dict:
    _ensure_valid(body)
    ev = service.update_event(event_id, body.model_dump())
    if ev is None:
        raise HTTPException(status_code=404, detail="事件不存在")
    return {"ok": True, "event": ev}


@router.delete("/api/calendar/events/{event_id}")
def delete_event(event_id: int, user: dict = Depends(require_admin)) -> dict:
    if not service.delete_event(event_id):
        raise HTTPException(status_code=404, detail="事件不存在")
    return {"ok": True}
