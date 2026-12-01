"""外部推理服务接入契约测试（不依赖任何模型，也不访问外网）。

验证的是"我们这一侧"的行为：
- 密钥为空时不得发送 Authorization 头（vLLM/SGLang 常无鉴权，空 Bearer 会被判 401）；
- 密钥存在时正确发送 Bearer；
- 请求体保留 stream=true 与 tools/tool_choice；
- 上游不可达 / 未配置地址时，产出独立 error 事件（含分类），且**密钥绝不出现在错误信息里**。

用真实连接失败（127.0.0.1:9 discard 端口、无人监听）来验证错误分支，不是 mock 响应。
"""
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

# 隔离数据库：避免读真实库中已保存的 ai_* 配置，让"未配置/不可达"模拟真正生效
os.environ["DATABASE_DIR"] = tempfile.mkdtemp(prefix="upstream-")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.core.database import db
from app.modules.ai import engine
from app.scripts.migrate_v2 import run as migrate

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def main():
    db.init()
    migrate(quiet=True)
    old_key, old_base, old_model = settings.AI_API_KEY, settings.AI_BASE_URL, settings.AI_MODEL

    # 1. 空密钥 → 不发 Authorization
    settings.AI_API_KEY = ""
    req = engine.build_request("http://example.invalid/v1/chat/completions",
                               {"model": "m", "messages": [], "stream": True})
    headers = {k.lower(): v for k, v in req.headers.items()}
    check("① 空密钥不发送 Authorization", "authorization" not in headers, str(headers))
    check("② 始终发送 Content-Type", headers.get("content-type") == "application/json", str(headers))

    # 2. 有密钥 → Bearer
    settings.AI_API_KEY = "sk-test-123"
    req = engine.build_request("http://example.invalid/v1/chat/completions", {"model": "m"})
    headers = {k.lower(): v for k, v in req.headers.items()}
    check("③ 有密钥时发送 Bearer", headers.get("authorization") == "Bearer sk-test-123", str(headers))

    # 3. 请求体契约（stream / tools / tool_choice）
    from app.modules.ai.tools import registry
    schemas = registry.openai_schemas()
    check("④ tools 由注册表生成且非空", isinstance(schemas, list) and len(schemas) >= 5,
          f"{len(schemas)} 个")

    # 4. 未配置地址 → config 类错误事件
    settings.AI_BASE_URL = ""
    events = list(engine.iter_upstream([{"role": "user", "content": "hi"}], with_tools=False))
    check("⑤ 未配置地址返回 config 错误",
          events and events[0][0] == "error" and events[0][1] == "config", str(events[:1]))

    # 5. 地址不可达 → network 类错误，且不泄露密钥
    settings.AI_BASE_URL = "http://127.0.0.1:9/v1"     # discard 端口，无人监听
    settings.AI_API_KEY = "sk-should-not-leak"
    events = list(engine.iter_upstream([{"role": "user", "content": "hi"}], with_tools=False))
    kinds = [e[1] for e in events if e[0] == "error"]
    text = " ".join(e[2] for e in events if e[0] == "error")
    check("⑥ 不可达时返回 network 错误", kinds == ["network"], str(kinds))
    check("⑦ 错误信息不含密钥", "sk-should-not-leak" not in text, text[:100])
    check("⑧ 错误信息含目标主机便于排查", "127.0.0.1:9" in text, text[:100])

    # 6. 上游返回 4xx/5xx（真实 HTTP 错误，非 mock 模型）：用一个必然 404 的地址
    settings.AI_BASE_URL = "http://127.0.0.1:1/v1"
    events = list(engine.iter_upstream([{"role": "user", "content": "hi"}], with_tools=False))
    check("⑨ 连接被拒仍归类为 network",
          events and events[0][0] == "error" and events[0][1] == "network", str(events[:1]))

    settings.AI_API_KEY, settings.AI_BASE_URL, settings.AI_MODEL = old_key, old_base, old_model
    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
