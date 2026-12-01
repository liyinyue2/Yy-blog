"""周报复盘模块（Agent B 交付区）。

对外端点（挂载前缀 /api/space/reports）：
  GET  /weekly?week=YYYY-MM-DD   指定周（任一天，服务端归一到周一~周日）；无快照时现算不写库
  GET  /weekly/latest            最近一期已生成周报
  GET  /weekly/history?limit=    已生成周报列表（按周倒序）
  POST /weekly/generate          生成/重算指定周（同周 UPSERT，不堆积多份）

所有数字由 service 现算，接口不接受任何百分比入参。
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.ratelimit import client_ip, rate_hit
from app.core.security import require_admin
from app.modules.reports import service

router = APIRouter(prefix="/api/space/reports", tags=["reports"])


class GenerateBody(BaseModel):
    week: str = Field(default="", max_length=10,
                      description="该周任意一天 YYYY-MM-DD；留空为本周")


@router.get("/weekly")
def weekly(week: str = Query(default="", max_length=10),
           user: dict = Depends(require_admin)):
    try:
        return service.weekly(week)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/weekly/latest")
def weekly_latest(user: dict = Depends(require_admin)):
    """最近一期已生成周报；从未生成时返回当前周现算结果（generated=false）。"""
    item = service.latest()
    if item is None:
        out = service.weekly("")
        out["history_empty"] = True
        return out
    out = dict(item)
    out["generated"] = True
    return out


@router.get("/weekly/history")
def weekly_history(limit: int = Query(default=12, ge=1, le=52),
                   user: dict = Depends(require_admin)):
    return {"items": service.history(limit)}


@router.post("/weekly/generate")
def weekly_generate(body: GenerateBody, request: Request,
                    user: dict = Depends(require_admin)):
    ip = client_ip(request)
    if rate_hit(f"weekly:{user['username']}:{ip}", 60, 10):
        raise HTTPException(status_code=429, detail="生成太频繁，请稍后再试")
    try:
        out = service.generate(body.week)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit_log("weekly-report-generate",
              f"week={out['week_start']}~{out['week_end']}", ip,
              user=user.get("username", "-"))
    return out
