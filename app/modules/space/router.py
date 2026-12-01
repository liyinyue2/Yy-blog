"""个人空间模块：全局聚合搜索 / 番茄钟记录 / 网络信息（全部 require_admin）。

聚合搜索只查标题/摘要类短字段（LIKE），返回分类分组的轻量结果；
番茄钟仅落库记录（前端 localStorage 保活，完成后上报）。
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.database import db
from app.core.ratelimit import client_ip
from app.core.security import require_admin
from app.modules.space import service as space_service

router = APIRouter(prefix="/api/space", tags=["space"])


class PomodoroBody(BaseModel):
    label: str = Field(default="", max_length=120)
    minutes: int = Field(default=25, ge=1, le=180)
    completed: bool = True
    todo_id: int = Field(default=0, ge=0)      # 关联的待办（可选）
    project_id: int = Field(default=0, ge=0)   # 关联的项目（可选，可由待办推导）


@router.get("/search")
def space_search(q: str = "", user: dict = Depends(require_admin)):
    return space_service.search(q)


@router.get("/pomodoro")
def list_pomodoro(limit: int = 20, offset: int = 0, project_id: int = -1,
                  user: dict = Depends(require_admin)):
    return space_service.list_pomodoro(limit, offset, project_id)


@router.post("/pomodoro")
def create_pomodoro(body: PomodoroBody, request: Request, user: dict = Depends(require_admin)):
    try:
        new_id = space_service.create_pomodoro(
            body.label, body.minutes, body.completed, body.todo_id, body.project_id,
            user=user, ip=client_ip(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "id": new_id}


@router.get("/focus-summary")
def focus_summary(days: int = 7, user: dict = Depends(require_admin)):
    """专注去向：今日分钟数 + 最近 N 天按项目 / 按天聚合。"""
    return space_service.focus_summary(days)


@router.get("/netinfo")
def net_info(request: Request, user: dict = Depends(require_admin)):
    """本机连接信息：出口 IP / UA / 请求头快照（网络工具用，无外部请求，规避 SSRF）。"""
    from app.core.ratelimit import client_ip
    from datetime import datetime
    headers = {k.lower(): v for k, v in request.headers.items()
               if k.lower() in ("user-agent", "accept-language", "host")}
    return {"ip": client_ip(request), "time": datetime.now().isoformat(timespec="seconds"),
            "headers": headers}
