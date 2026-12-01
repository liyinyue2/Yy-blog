"""自定义页面接口：公开只读（仅 visible）+ 管理端整表替换。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.ratelimit import client_ip
from app.core.security import require_admin
from app.modules.pages import service as page_service

router = APIRouter(tags=["pages"])


class PageItem(BaseModel):
    slug: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=50000)
    visible: bool = True


class PagesBody(BaseModel):
    items: list[PageItem] = Field(default_factory=list, max_length=40)


@router.get("/api/public/pages")
def public_pages() -> list[dict]:
    """公开列表（不含正文，减少传输）。"""
    return [{k: v for k, v in p.items() if k != "body"}
            for p in page_service.get_pages()]


@router.get("/api/public/pages/{slug}")
def public_page_detail(slug: str) -> dict:
    page = page_service.get_page(slug)
    if page is None:
        raise HTTPException(status_code=404, detail="页面不存在")
    return page


@router.get("/api/admin/pages")
def admin_pages(user: dict = Depends(require_admin)) -> list[dict]:
    return page_service.get_pages(include_hidden=True)


@router.put("/api/admin/pages")
def admin_save_pages(body: PagesBody, request: Request,
                     user: dict = Depends(require_admin)) -> dict:
    saved = page_service.save_pages([i.model_dump() for i in body.items],
                                    user["username"], client_ip(request))
    return {"ok": True, "items": saved, "count": len(saved)}
