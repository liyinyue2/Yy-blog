"""AI 模型配置中心 API（全部管理员鉴权）。

接口：
  GET  /api/space/ai/config                 读取当前配置（无明文密钥）
  PUT  /api/space/ai/config                 保存（可带 activate 决定是否启用）
  POST /api/space/ai/config/reset           删除数据库配置，回退环境变量
  POST /api/space/ai/test/connection        测试连接（GET /models）
  POST /api/space/ai/test/chat              测试普通对话
  POST /api/space/ai/test/tool-calling      测试 Function Calling
  POST /api/space/ai/models                 仅取模型列表

安全：所有接口 require_admin；请求日志与审计只记录事件与分类，从不记录密钥或完整 URL 凭据。
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.ratelimit import client_ip, rate_hit
from app.core.security import require_admin
from app.modules.ai import config_store, probe
from app.modules.ai.config_store import ConfigError, EffectiveConfig

router = APIRouter(prefix="/api/space/ai", tags=["ai-config"])


class ConfigBody(BaseModel):
    service_type: str = Field(default="openai")
    base_url: str = Field(min_length=8, max_length=300)
    model: str = Field(min_length=1, max_length=120)
    timeout: int = Field(default=60, ge=5, le=300)
    api_key: str | None = Field(default=None, max_length=500,
                                description="留空表示保留已有密钥")
    clear_key: bool = False
    activate: bool | None = Field(
        default=None,
        description="None 表示不改变当前启用状态；True 保存并启用；False 显式停用")


class TestBody(BaseModel):
    """测试时可覆盖表单值；不传则使用当前生效配置。"""
    service_type: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = Field(default=None, max_length=500,
                                description="留空表示沿用已保存/环境变量中的密钥")
    timeout: int | None = None


def _resolve(body: TestBody | None) -> EffectiveConfig:
    base = config_store.effective()
    if body is None:
        return base
    base_url = (body.base_url or base.base_url or "").strip()
    if not base_url:
        raise HTTPException(status_code=400, detail="请先填写 API Base URL")
    try:
        base_url = config_store.validate_url(base_url)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    timeout = body.timeout or base.timeout
    api_key = (body.api_key or "").strip() or base.api_key
    return EffectiveConfig(
        service_type=body.service_type or base.service_type,
        base_url=base_url,
        model=(body.model or base.model or "").strip(),
        api_key=api_key,
        timeout=max(config_store.MIN_TIMEOUT, min(int(timeout), config_store.MAX_TIMEOUT)),
        source="draft" if (body.base_url or body.model) else base.source,
        has_key=bool(api_key),
    )


def _guard(request: Request, user: dict) -> str:
    ip = client_ip(request)
    if rate_hit(f"ai-config:{user['username']}:{ip}", 60, 40):
        raise HTTPException(status_code=429, detail="操作过于频繁，请稍后再试")
    return ip


@router.get("/config")
def get_config(user: dict = Depends(require_admin)) -> dict:
    return config_store.public_view()


@router.put("/config")
def put_config(body: ConfigBody, request: Request, user: dict = Depends(require_admin)) -> dict:
    ip = _guard(request, user)
    try:
        return config_store.save(body.model_dump(), user["username"], ip)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/config/reset")
def reset_config(request: Request, user: dict = Depends(require_admin)) -> dict:
    ip = _guard(request, user)
    return config_store.reset_to_env(user["username"], ip)


@router.post("/models")
def list_models(body: TestBody, request: Request, user: dict = Depends(require_admin)) -> dict:
    ip = _guard(request, user)
    cfg = _resolve(body)
    res = probe.test_connection(cfg)
    return {**res.as_dict(), "models": res.detail.get("models", [])}


@router.post("/test/connection")
def test_connection(body: TestBody, request: Request,
                    user: dict = Depends(require_admin)) -> dict:
    ip = _guard(request, user)
    cfg = _resolve(body)
    res = probe.test_connection(cfg)
    if not (body.base_url or body.model):
        config_store.record_test("connection", res.ok, res.message)
    return res.as_dict()


@router.post("/test/chat")
def test_chat(body: TestBody, request: Request, user: dict = Depends(require_admin)) -> dict:
    ip = _guard(request, user)
    cfg = _resolve(body)
    res = probe.test_chat(cfg)
    if not (body.base_url or body.model):
        config_store.record_test("chat", res.ok, res.message)
    return res.as_dict()


@router.post("/test/tool-calling")
def test_tool_calling(body: TestBody, request: Request,
                      user: dict = Depends(require_admin)) -> dict:
    ip = _guard(request, user)
    cfg = _resolve(body)
    res = probe.test_tool_calling(cfg)
    if not (body.base_url or body.model):
        config_store.record_test("tool_calling", res.ok, res.message)
    return res.as_dict()
