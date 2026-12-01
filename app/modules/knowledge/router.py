"""个人知识关联模块（Agent B 交付区）。

对外端点（挂载前缀 /api/space/knowledge）：
  GET    /links?note_id=           某笔记已落库的关联实体（auto/manual/ignored）
  GET    /related?q=               按关键词找相关笔记（无命中返回空列表）
  GET    /related?project_id=      按项目目标推荐相关笔记
  GET    /related?todo_id=         按待办内容推荐相关笔记（计划详情页入口）
  GET    /overview?limit=          知识关联视图（节点 + 边）
  POST   /links/sync               重算并落库某笔记的自动关联（只动 auto）
  POST   /links                    建立关联（origin=manual / ignored）
  POST   /links/{id}/confirm       确认推荐：origin → manual
  POST   /links/{id}/ignore        忽略推荐：origin → ignored（保留行）
  DELETE /links/{id}               解除关联

所有检索响应带 score_source: model | lexical；模型不可用时只回退，不报错。
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.ratelimit import client_ip
from app.core.security import require_admin
from app.modules.knowledge import service

router = APIRouter(prefix="/api/space/knowledge", tags=["knowledge"])


class LinkBody(BaseModel):
    note_id: int = Field(ge=1)
    target_type: str = Field(max_length=12, description="project / todo / article / note")
    target_id: int = Field(ge=1)
    weight: float = Field(default=3.0, ge=0, le=10)
    origin: str = Field(default="manual", pattern="^(manual|ignored)$",
                        description="manual=用户确认；ignored=用户忽略（重算不再推荐）")


class SyncBody(BaseModel):
    note_id: int = Field(ge=1)


@router.get("/links")
def list_links(note_id: int = Query(ge=1), user: dict = Depends(require_admin)):
    try:
        return {"note_id": note_id, "items": service.links_of_note(note_id)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/related")
def related(q: str = Query(default="", max_length=80),
            project_id: int = Query(default=-1, ge=-1),
            todo_id: int = Query(default=-1, ge=-1),
            limit: int = Query(default=8, ge=1, le=50),
            offset: int = Query(default=0, ge=0),
            user: dict = Depends(require_admin)):
    """三种模式互斥：todo_id → 待办推荐；project_id → 项目推荐；否则按关键词。"""
    if project_id > 0 and todo_id > 0:
        raise HTTPException(status_code=400, detail="project_id 与 todo_id 不能同时传")
    try:
        if todo_id > 0:
            return service.related_for_todo(todo_id, limit, offset)
        if project_id > 0:
            return service.recommend_for_project(project_id, limit, offset)
        return service.related_notes(q, limit, offset)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/overview")
def overview(limit: int = Query(default=8, ge=1, le=20),
             user: dict = Depends(require_admin)):
    return service.overview(limit)


@router.post("/links/sync")
def sync_links(body: SyncBody, request: Request, user: dict = Depends(require_admin)):
    try:
        out = service.sync_note(body.note_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_log("note-link-sync", f"note={body.note_id} links={out['synced']}",
              client_ip(request), user=user.get("username", "-"))
    return out


@router.post("/links")
def create_link(body: LinkBody, request: Request, user: dict = Depends(require_admin)):
    try:
        out = service.add_link(body.note_id, body.target_type, body.target_id,
                               body.weight, body.origin)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit_log("note-link-create",
              f"note={body.note_id} {body.target_type}={body.target_id} origin={body.origin}",
              client_ip(request), user=user.get("username", "-"))
    return out


@router.post("/links/{link_id}/confirm")
def confirm_link(link_id: int, request: Request, user: dict = Depends(require_admin)):
    """确认一条推荐：origin 改为 manual；重算不再覆盖或删除。"""
    try:
        out = service.confirm_link(link_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_log("note-link-confirm", f"link={link_id}", client_ip(request),
              user=user.get("username", "-"))
    return out


@router.post("/links/{link_id}/ignore")
def ignore_link(link_id: int, request: Request, user: dict = Depends(require_admin)):
    """忽略一条推荐：保留行（origin=ignored），重算不再推荐同一目标。"""
    try:
        out = service.ignore_link(link_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_log("note-link-ignore", f"link={link_id}", client_ip(request),
              user=user.get("username", "-"))
    return out


@router.delete("/links/{link_id}")
def delete_link(link_id: int, request: Request, user: dict = Depends(require_admin)):
    try:
        out = service.remove_link(link_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_log("note-link-delete", f"link={link_id}", client_ip(request),
              user=user.get("username", "-"))
    return out
