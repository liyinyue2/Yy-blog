"""P2.6 模型配置保存语义测试（自建临时库，不碰真实数据）。

回归的是这个真实缺陷：
  「保存配置」按钮曾传 activate=false，把已启用的配置顺手停用；
  effective() 随即回落到 .env 的旧地址与旧模型，页面看起来像"改完配置就丢了"。

覆盖：
- 首次保存自动启用（体验兼容）
- **已启用时保存不改变启用状态**（核心修复）
- 保存后生效配置就是新值，不回落 env
- 显式停用 / 显式启用
- 停用状态下保存不会擅自启用
- 保存不带 api_key 时保留原密钥
- 启用状态与字段值互不影响

用法：.venv/Scripts/python.exe tests/test_p26_config_save.py
"""
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p26cfg-")
os.environ["DATABASE_DIR"] = TMP
os.environ["AI_BASE_URL"] = "http://env-host:8000/v1"
os.environ["AI_MODEL"] = "env-model"
os.environ["AI_API_KEY"] = "env-key"
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                            # noqa: E402
from app.scripts.migrate_v2 import run as migrate           # noqa: E402
from app.modules.ai import config_store as cs               # noqa: E402

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✓ {name}")
    else:
        failed += 1
        print(f"  ✗ {name}  {detail}")


BASE = {"service_type": "openai", "base_url": "http://db-host:8000/v1",
        "model": "db-model", "timeout": 45}


def main():
    migrate(quiet=True)
    db.init()

    print("\n【一】首次保存")
    view = cs.save({**BASE, "api_key": "sk-first"}, "admin")
    check("① 首次保存自动启用", view["enabled"] is True, str(view["enabled"]))
    eff = cs.effective()
    check("② 生效配置来自数据库", eff.source == "db", eff.source)
    check("③ 生效地址为数据库值", eff.base_url == BASE["base_url"], eff.base_url)
    check("④ 密钥可用", view["has_db_key"] is True)

    print("\n【二】已启用时保存（核心修复）")
    view = cs.save({**BASE, "base_url": "http://db-host-2:8000/v1",
                    "model": "db-model-2"}, "admin")
    check("⑤ 保存后仍保持启用（不会被顺手停用）",
          view["enabled"] is True, str(view["enabled"]))
    eff = cs.effective()
    check("⑥ 生效地址已更新且未回落 env",
          eff.base_url == "http://db-host-2:8000/v1" and eff.source == "db",
          f"{eff.base_url} / {eff.source}")
    check("⑦ 生效模型已更新", eff.model == "db-model-2", eff.model)
    check("⑧ 未传 api_key 时保留原密钥",
          view["has_db_key"] is True and cs.decrypt_secret(
              cs._load().get(cs.K_KEY_ENC, "")) == "sk-first")

    print("\n【三】显式停用与启用")
    view = cs.save({**BASE, "activate": False}, "admin")
    check("⑨ 显式停用生效", view["enabled"] is False, str(view["enabled"]))
    eff = cs.effective()
    check("⑩ 停用后回落环境变量", eff.source == "env", eff.source)
    check("⑪ 回落值为 env 的地址", eff.base_url == "http://env-host:8000/v1", eff.base_url)

    view = cs.save({**BASE, "model": "db-model-3"}, "admin")
    check("⑫ 停用状态下保存不会擅自启用",
          view["enabled"] is False, str(view["enabled"]))
    check("⑬ 停用状态下字段仍被保存",
          cs._load().get(cs.K_MODEL) == "db-model-3", cs._load().get(cs.K_MODEL))

    view = cs.save({**BASE, "activate": True}, "admin")
    check("⑭ 显式启用恢复", view["enabled"] is True)
    eff = cs.effective()
    check("⑮ 启用后立即生效（无需重启）",
          eff.source == "db" and eff.model == BASE["model"],
          f"{eff.source} / {eff.model}")

    print("\n【四】边界")
    view = cs.save({**BASE, "clear_key": True}, "admin")
    check("⑯ clear_key 清除密钥", view["has_db_key"] is False)
    eff = cs.effective()
    check("⑰ 启用状态下清空密钥不回落 env 密钥", not eff.api_key, eff.api_key[:6])
    view = cs.save(BASE, "admin")
    check("⑱ 连续保存不改变启用状态（仍是启用）", view["enabled"] is True)

    print(f"\n===== 通过 {passed} / 失败 {failed} =====")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
