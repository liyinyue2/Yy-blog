"""AI 模型配置中心：后端核心逻辑测试（进程内，不访问网络、不调用模型）。

覆盖：环境变量回退、加密存储、空输入不清密钥、显式清除、URL/超时校验、
启用开关、动态生效、主密钥变更后的容错、以及"接口永不返回明文密钥"。

⚠ 本用例会调用 reset_to_env()，即**删除库中全部 ai_* 配置**，所以它自带隔离：
在 import 业务代码之前，把 DATABASE_DIR / LOG_DIR / UPLOAD_DIR 指到
tempfile.mkdtemp() 的临时目录，并注入测试用主密钥与 env 兜底值。
直接运行即可，不需要也不应该手动指定 DATABASE_DIR：
    .venv/Scripts/python.exe tests/test_ai_config.py

另有一道硬闸门（见 _guard_real_database）：解析最终生效的 DATABASE_DIR，
若落在仓库 data/ 之内（含等于）立即打印错误并以退出码 2 终止，绝不继续执行。

（事故背景：本文件早期只在文档里写"运行前请指定隔离库"，代码自身不设置，
于是未带 DATABASE_DIR 运行时连上了 data/blog.db，reset_to_env() 删掉了真实库里
9 个 ai_* 配置。文档约束不算约束，闸门才算。）
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# ---------- 环境隔离：必须在 import app.core.* 之前完成 ----------
# pydantic-settings 在 Settings() 实例化那一刻读环境，晚一步就来不及了。
# 用 setdefault：外部显式给的 DATABASE_DIR 优先生效（它可能是刻意的隔离库），
# 但紧接着的 _guard_real_database() 会硬性拒绝仓库 data/ —— 这样既不会偷偷改掉
# 调用者的意图，也保证真实库永远碰不到。
_TMP = Path(tempfile.mkdtemp(prefix="ai-cfg-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))        # 否则审计写进仓库 logs/audit.log
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))  # ensure_dirs() 会 mkdir
os.environ["AI_BASE_URL"] = "http://env-host:8000/v1"   # 断言①⑰依赖可控的 env 兜底值
os.environ["AI_MODEL"] = "env-model"
os.environ["AI_API_KEY"] = "env-key"
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"

sys.path.insert(0, str(REPO))

from app.core.config import settings                        # noqa: E402
from app.core.database import db                            # noqa: E402
from app.modules.ai import config_store                     # noqa: E402


# ---------- 硬闸门：真实库一律拒绝执行 ----------
_REAL_DATA = (REPO / "data").resolve()


def _resolve_variants(p: Path) -> list[Path]:
    """把 DATABASE_DIR 解析成绝对路径。

    业务代码按当前工作目录解析相对路径，而回归脚本通常在仓库根运行，
    两种基准都要看一遍，避免"cwd 不同 → 闸门看不见真实库"。
    """
    out: list[Path] = []
    for base in (Path.cwd(), REPO):
        cand = (p if p.is_absolute() else base / p).resolve()
        if cand not in out:
            out.append(cand)
    return out


def _guard_real_database() -> None:
    for cand in _resolve_variants(Path(settings.DATABASE_DIR)):
        if cand == _REAL_DATA or _REAL_DATA in cand.parents:
            print("拒绝执行：该用例会清空 AI 配置（reset_to_env 删除全部 ai_* 记录），"
                  "必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            print("  处理：不要指定 DATABASE_DIR（本脚本会自动隔离到临时目录）；"
                  "若要指定，请指向仓库 data/ 之外的临时目录。")
            sys.exit(2)


_guard_real_database()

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

    # 审计日志不含密钥（读本用例自己写的临时日志，不读仓库 logs/audit.log）
    log = Path(settings.LOG_DIR) / "audit.log"
    if log.exists():
        text = log.read_text(encoding="utf-8", errors="replace")
        check("⑱ 审计日志不含明文密钥", PLAIN not in text and "another-master" not in text)

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
