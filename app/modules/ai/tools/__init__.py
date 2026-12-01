"""工具包入口：导入即完成注册（幂等）。

新增工具时在同目录写 impl_*.py 并在 __init__ 调用其 register 函数。
写工具是否注册由 settings.AGENT_ALLOW_WRITE 决定（关闭后模型连 schema 都看不到）。
"""
from app.core.config import settings
from app.modules.ai.tools.impl_plan import register_plan_tools
from app.modules.ai.tools.impl_plan_ops import register_plan_ops_tools
from app.modules.ai.tools.impl_report import register_report_tools
from app.modules.ai.tools.impl_read import register_readonly_tools
from app.modules.ai.tools.registry import ToolSpec, registry

register_readonly_tools()
register_plan_tools()
register_plan_ops_tools()
register_report_tools()
if settings.AGENT_ALLOW_WRITE:
    from app.modules.ai.tools.impl_write import register_write_tools

    register_write_tools()

__all__ = ["ToolSpec", "registry", "register_readonly_tools"]
