"""计划详情与调整 API（P2.4 + P2.5，全部 require_admin）。

只读部分（P2.4）：阶段、进度、阶段任务。
P2.5 新增：差异分析、调整提案（生成 / 列表 / 应用 / 拒绝）、风险提醒（扫描 / 列表 / 忽略）。
P2.6 新增：AI 处理建议 `GET /{project_id}/advice`（10 分钟指纹缓存，模型不可用回退规则文案）。

两条硬规矩：
1. 进度、差异、风险全部由 `plans.service` / `plans.analysis` 现算，接口不接受百分比入参；
2. 提案的「生成」与「应用」分离，应用在单事务内完成且逐条校验前置值，
   校验失败整笔回滚——不存在"改了一半"的中间态。

建议接口的第三条规矩：模型只写"怎么处理"，数字一律来自 `analysis.analyze_gaps`，
`based_on` 明确列出建议所依据的字段与取值，便于用户复核。
"""
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.security import require_admin
from app.modules.plans import adjust, advice, alerts, analysis
from app.core.audit import audit_log
from app.core.ratelimit import client_ip
from app.modules.plans import service as plan_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/space/plans", tags=["plans"])

ALERT_SCAN_INTERVAL = 1800   # 30 分钟一次；启动后先等 60 秒，避开启动峰值
_scheduler_task: asyncio.Task | None = None


class AdjustmentRequest(BaseModel):
    kind: str = Field(default="reschedule",
                      description="reschedule / split / rebalance / reprioritize")
    shift_days: int = Field(default=0, ge=0, le=30,
                            description="顺延天数；0 表示按偏差自动推算（仅 reschedule）")
    task_id: int = Field(default=0, ge=0,
                         description="拆分目标任务；0 表示自动挑选最该拆的一条（仅 split）")


# ---------------- 风险提醒 ----------------
# 注意：/alerts* 必须注册在 /{project_id} 之前，否则 "alerts" 会被当成 project_id 转换失败

@router.get("/alerts")
def list_alerts(project_id: int = 0, status: str = "open", limit: int = 50,
                user: dict = Depends(require_admin)):
    return alerts.list_alerts(project_id, status, limit)


@router.post("/alerts/scan")
def scan_alerts(project_id: int = 0, user: dict = Depends(require_admin)):
    try:
        return alerts.scan(project_id or None)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/alerts/{alert_id}/dismiss")
def dismiss_alert(alert_id: int, user: dict = Depends(require_admin)):
    try:
        return alerts.dismiss(alert_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ---------------- 计划清单与详情 ----------------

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


# ---------------- 差异分析 ----------------

@router.get("/{project_id}/analysis")
def plan_analysis(project_id: int, user: dict = Depends(require_admin)):
    data = analysis.analyze_gaps(project_id)
    if data is None:
        raise HTTPException(status_code=404, detail="该项目没有分阶段计划")
    data["suggested_shift_days"] = analysis.drift_days(data)
    return data


@router.get("/{project_id}/advice")
def plan_advice(project_id: int, refresh: int = 0,
                user: dict = Depends(require_admin)):
    """AI 处理建议：先做哪条差异、怎么做、预期效果。

    - `refresh=1` 跳过缓存强制重算（用于用户明确点击「重新分析」）；
    - 默认命中 10 分钟内的同指纹缓存，避免反复进页面就烧一次模型调用；
    - 模型不可用时 `source="rule"`，正文为各差异的 `detail` 拼接，HTTP 仍 200。
    """
    data = advice.build(project_id, use_cache=not bool(refresh))
    if data is None:
        raise HTTPException(status_code=404, detail="该项目没有分阶段计划")
    return data


# ---------------- 调整提案 ----------------

@router.get("/{project_id}/adjustments")
def list_adjustments(project_id: int, status: str = "", limit: int = 20,
                     user: dict = Depends(require_admin)):
    return {"items": adjust.list_adjustments(project_id, status, limit)}


@router.post("/{project_id}/adjustments")
def create_adjustment(project_id: int, body: AdjustmentRequest | None = None,
                      user: dict = Depends(require_admin)):
    body = body or AdjustmentRequest()
    try:
        return adjust.build_proposal(project_id, body.kind, body.shift_days, body.task_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{project_id}/adjustments/{adjustment_id}")
def get_adjustment(project_id: int, adjustment_id: int,
                   user: dict = Depends(require_admin)):
    try:
        return adjust.get_adjustment(project_id, adjustment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{project_id}/adjustments/{adjustment_id}/apply")
def apply_adjustment(project_id: int, adjustment_id: int,
                     user: dict = Depends(require_admin)):
    try:
        return adjust.apply_proposal(project_id, adjustment_id, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{project_id}/adjustments/{adjustment_id}/retry")
def retry_adjustment(project_id: int, adjustment_id: int,
                     user: dict = Depends(require_admin)):
    """只重跑失败条目；已成功的不会重复执行。"""
    try:
        return adjust.retry_proposal(project_id, adjustment_id, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{project_id}/adjustments/{adjustment_id}/reject")
def reject_adjustment(project_id: int, adjustment_id: int,
                      user: dict = Depends(require_admin)):
    try:
        return adjust.reject_proposal(project_id, adjustment_id, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------- 定时体检 ----------------

async def _alert_loop() -> None:
    """后台体检循环：异常吞掉并记日志，不能因为一次失败让任务死掉。"""
    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.to_thread(alerts.scan)
        except Exception as exc:                      # noqa: BLE001
            logger.warning("计划风险体检失败：%s", exc)
        await asyncio.sleep(ALERT_SCAN_INTERVAL)


@router.on_event("startup")
async def _start_alert_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(_alert_loop())


@router.on_event("shutdown")
async def _stop_alert_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        _scheduler_task = None


class PhaseRescheduleRequest(BaseModel):
    mode: str = Field(default="set", description="set=未完成全改到该日；shift=按天数平移")
    due: str = Field(default="", description="mode=set 的目标日 YYYY-MM-DD")
    days: int = Field(default=0, description="mode=shift 的平移天数（可负）")


class TaskToggleRequest(BaseModel):
    done: bool


@router.post("/{project_id}/phases/{phase_id}/reschedule")
def reschedule_phase(project_id: int, phase_id: int, body: PhaseRescheduleRequest,
                     request: Request, user: dict = Depends(require_admin)):
    try:
        out = plan_service.reschedule_phase(
            project_id, phase_id, body.mode, body.due, body.days,
            user=user["username"], ip=client_ip(request))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail="阶段不存在")
    return {"ok": True, **out}


@router.post("/{project_id}/tasks/{todo_id}/toggle")
def toggle_plan_task(project_id: int, todo_id: int, body: TaskToggleRequest,
                     request: Request, user: dict = Depends(require_admin)):
    ok = plan_service.toggle_task(project_id, todo_id, body.done,
                                  user=user["username"], ip=client_ip(request))
    if not ok:
        raise HTTPException(status_code=404, detail="任务不存在或不属于该项目")
    return {"ok": True}
