"""权限闸门：执行工具前的检查。

1. 身份：必须是 admin（当前单用户体系，仍显式断言）；
2. 白名单：工具名必须命中 Registry（Registry 即白名单）；
3. 阶段：写工具需 AGENT_ALLOW_WRITE 开启，且**一律要求用户确认**
   （确认由引擎拦截 + actions 模块执行，此处只放行/拒绝）；
4. 参数：由执行器用工具自带的 Pydantic 模型校验。

拒绝时抛 ToolDenied，由引擎转成结构化错误回给模型。
"""
from app.core.config import settings
from app.modules.ai.tools.registry import ToolSpec, registry


class ToolDenied(Exception):
    """工具调用被拒绝（身份 / 白名单 / 阶段）。"""


def require_tool_access(user: dict, tool_name: str) -> ToolSpec:
    if (user or {}).get("role") != "admin":
        raise ToolDenied("当前身份无权调用系统工具")

    spec = registry.get(tool_name)
    if spec is None:
        raise ToolDenied(f"工具不存在：{tool_name}（只允许使用提供的工具清单）")

    if spec not in registry.enabled():
        raise ToolDenied(f"工具 {tool_name} 未在当前白名单中启用")

    if not spec.readonly and not settings.AGENT_ALLOW_WRITE:
        raise ToolDenied(f"工具 {tool_name} 会修改数据，当前服务端已禁用写入工具")
    return spec
