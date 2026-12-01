"""AI 模型配置中心：后端核心逻辑测试（进程内，不访问网络、不调用模型）。

覆盖：环境变量回退、加密存储、空输入不清密钥、显式清除、URL/超时校验、
启用开关、动态生效、主密钥变更后的容错、以及"接口永不返回明文密钥"。

运行前请指定隔离库与主密钥：
    DATABASE_DIR=C:/tmp/ai-cfg-test AI_CONFIG_ENCRYPTION_KEY=test-master-key-0123456789 \
        .venv/Scripts/python.exe tests/test_ai_config.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.core.database import db
from app.modules.ai import config_store

PLAIN = "sk-live-DO-NOT-LEAK-123456"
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


def db_rows():
    return {r["key"]: r["value"] for r in
            db.conn().execute("SELECT key, value FROM settings WHERE key LIKE 'ai_%'")}


def main():
    db.init()
    from app.scripts.migrate_v2 import run as migrate
    migrate(quiet=True)
    config_store.reset_to_env("tester")

    # 基线：无数据库配置 → 回退环境变量
    settings.AI_BASE_URL = "http://env-host:8000/v1"
    settings.AI_MODEL = "env-model"
    settings.AI_API_KEY = "env-key"
    eff = config_store.effective()
    check("① 未保存时回退环境变量", eff.source == "env" and eff.model == "env-model", str(eff))

    # 主密钥缺失 → 拒绝保存密钥
    keep = settings.AI_CONFIG_ENCRYPTION_KEY
    settings.AI_CONFIG_ENCRYPTION_KEY = ""
    try:
        config_store.save({"base_url": "http://10.0.0.5:8000/v1", "model": "m1",
                           "api_key": PLAIN}, "tester")
        raised = False
    except config_store.ConfigError:
        raised = True
    check("② 无主密钥时拒绝保存明文密钥", raised)
    settings.AI_CONFIG_ENCRYPTION_KEY = keep

    # 有主密钥 → 密文入库
    view = config_store.save({"base_url": "http://10.0.0.5:8000/v1", "model": "m1",
                              "timeout": 45, "api_key": PLAIN}, "tester")
    rows = db_rows()
    stored = rows.get(config_store.K_KEY_ENC, "")
    check("③ 密钥以密文入库", stored.startswith("v1:") and PLAIN not in stored,
          stored[:24])
    check("④ 明文不出现在整行数据中", PLAIN not in " ".join(rows.values()))
    check("⑤ 接口视图不含密钥字段", "api_key" not in view and "api_key_enc" not in view,
          str(sorted(view)))
    check("⑥ 视图只报告已配置", view["has_key"] is True and view["enabled"] is True)
    check("⑦ 生效配置切换为数据库", config_store.effective().source == "db")
    check("⑧ 数据库密钥可解密为原值", config_store.effective().api_key == PLAIN)

    # 空输入不清密钥
    view = config_store.save({"base_url": "http://10.0.0.5:8000/v1", "model": "m2",
                              "api_key": ""}, "tester")
    check("⑨ 空密钥输入保留原密钥", view["has_key"] is True
          and config_store.effective().api_key == PLAIN)

    # 未传 api_key 也不清
    view = config_store.save({"base_url": "http://10.0.0.5:8000/v1", "model": "m3"}, "tester")
    check("⑩ 未传密钥字段仍保留", view["has_key"] is True)

    # 显式清除
    view = config_store.save({"base_url": "http://10.0.0.5:8000/v1", "model": "m3",
                              "clear_key": True}, "tester")
    check("⑪ clear_key 可清除密钥", view["has_key"] is False
          and not db_rows().get(config_store.K_KEY_ENC))

    # URL 校验
    for bad, label in [("ftp://x/v1", "非 http(s)"),
                       ("http://user:pass@host/v1", "携带凭据"),
                       ("", "空地址"),
                       ("http:///v1", "缺主机")]:
        try:
            config_store.save({"base_url": bad, "model": "m"}, "tester")
            rejected = False
        except config_store.ConfigError:
            rejected = True
        check(f"⑫ URL 校验拒绝：{label}", rejected, bad)

    # 超时范围
    for t, ok in [(4, False), (301, False), (30, True)]:
        try:
            config_store.save({"base_url": "http://h/v1", "model": "m", "timeout": t}, "tester")
            accepted = True
        except config_store.ConfigError:
            accepted = False
        check(f"⑬ 超时 {t}s 应{'接受' if ok else '拒绝'}", accepted == ok)

    # 保存但不启用 → 仍走环境变量
    config_store.save({"base_url": "http://10.0.0.9:8000/v1", "model": "draft",
                       "activate": False}, "tester")
    check("⑭ 保存但未启用时不影响生效配置",
          config_store.effective().source == "env", config_store.effective().source)

    # 启用 → 动态生效（无需重启）
    config_store.save({"base_url": "http://10.0.0.9:8000/v1", "model": "live",
                       "activate": True}, "tester")
    eff = config_store.effective()
    check("⑮ 启用后立即生效（无需重启）",
          eff.source == "db" and eff.model == "live" and eff.base_url.endswith("10.0.0.9:8000/v1"),
          f"{eff.source}/{eff.model}")

    # 主密钥变更 → 解密失败但服务不崩
    settings.AI_CONFIG_ENCRYPTION_KEY = "another-master-key-9876543210"
    config_store.save({"base_url": "http://10.0.0.9:8000/v1", "model": "live",
                       "api_key": PLAIN}, "tester")
    settings.AI_CONFIG_ENCRYPTION_KEY = keep          # 换回旧主密钥
    eff = config_store.effective()
    check("⑯ 主密钥不匹配时降级为无密钥且不抛异常",
          eff.has_key is False and eff.model == "live", f"has_key={eff.has_key}")
    settings.AI_CONFIG_ENCRYPTION_KEY = keep

    # 回退环境变量
    view = config_store.reset_to_env("tester")
    check("⑰ 重置后回退环境变量", view["source"] == "env" and view["model"] == "env-model"
          and not any(k.startswith("ai_") for k in db_rows()))

    # 审计日志不含密钥
    log = Path("logs/audit.log")
    if log.exists():
        text = log.read_text(encoding="utf-8", errors="replace")
        check("⑱ 审计日志不含明文密钥", PLAIN not in text and "another-master" not in text)

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
