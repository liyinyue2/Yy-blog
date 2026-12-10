"""学习记录接口：登录可读可写（S3 增量 4）。

校验纪律沿用 calendar：格式交给 pydantic Field，语义校验在 handler 内
raise HTTPException(422)——不用 field_validator 抛 ValueError（全局
RequestValidationError 处理器 json.dumps(exc.errors()) 会 500）。
"""
import datetime as dt
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.security import require_admin
from app.modules.learning import service

router = APIRouter(tags=["learning"])

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class RecordBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    minutes: int = Field(default=0)
    topic: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=2000)
    record_date: str = Field(default="")


def _validate(body: RecordBody) -> dict:
    if body.minutes < 0 or body.minutes > 1440:
        raise HTTPException(status_code=422, detail="时长应在 0–1440 分钟之间")
    day = body.record_date or dt.date.today().isoformat()
    if not DATE_RE.fullmatch(day):
        raise HTTPException(status_code=422, detail="日期格式应为 YYYY-MM-DD")
    try:
        dt.date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=422, detail="日期不存在")
    return {"title": body.title, "minutes": body.minutes, "topic": body.topic,
            "note": body.note, "record_date": day}


@router.get("/api/learning/records")
def get_records(limit: int = 200, topic: str = "", user: dict = Depends(require_admin)) -> list[dict]:
    return service.list_records(limit=limit, topic=topic)


@router.get("/api/learning/stats")
def get_stats(days: int = 14, user: dict = Depends(require_admin)) -> dict:
    days = max(1, min(days, 90))
    return service.stats(days=days)


@router.post("/api/learning/records")
def create_record(body: RecordBody, user: dict = Depends(require_admin)) -> dict:
    return service.create_record(_validate(body))


@router.put("/api/learning/records/{rid}")
def update_record(rid: int, body: RecordBody, user: dict = Depends(require_admin)) -> dict:
    row = service.update_record(rid, _validate(body))
    if not row:
        raise HTTPException(status_code=404, detail="记录不存在")
    return row


@router.delete("/api/learning/records/{rid}")
def delete_record(rid: int, user: dict = Depends(require_admin)) -> dict:
    if not service.delete_record(rid):
        raise HTTPException(status_code=404, detail="记录不存在")
    return {"ok": True}
