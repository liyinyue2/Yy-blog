"""友链接口：公开只读 + 管理端整表替换。

数据源是 settings 表里的 friend_links（见 service.py），无独立表、无迁移。
"""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.core.ratelimit import client_ip
from app.core.security import require_admin
from app.modules.links import service as link_service

router = APIRouter(tags=["links"])


class LinkItem(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    url: str = Field(min_length=8, max_length=300)
    desc: str = Field(default="", max_length=120)


class LinksBody(BaseModel):
    items: list[LinkItem] = Field(default_factory=list, max_length=60)


@router.get("/api/public/links")
def public_links() -> list[dict]:
    """公开只读：站点前台展示友链用。"""
    return link_service.get_links()


@router.get("/api/admin/links")
def admin_links(user: dict = Depends(require_admin)) -> list[dict]:
    return link_service.get_links()


@router.put("/api/admin/links")
def admin_save_links(body: LinksBody, request: Request,
                     user: dict = Depends(require_admin)) -> dict:
    """整表替换：前端一次性提交完整列表，语义简单、无并发合并问题。"""
    saved = link_service.save_links([i.model_dump() for i in body.items],
                                    user["username"], client_ip(request))
    return {"ok": True, "items": saved, "count": len(saved)}
