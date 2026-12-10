"""S3 友链与自定义页面：进程内契约测试（不访问网络）。

覆盖：links/pages service 整表替换往返、隐藏页过滤、公开接口信封、
管理端未登录 401、未知 slug 404。自带隔离：import app 前把
DATABASE_DIR / LOG_DIR / UPLOAD_DIR 指到 mkdtemp，并有真实库硬闸门。

    .venv/Scripts/python.exe tests/test_s3_links_pages.py
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-links-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))

sys.path.insert(0, str(REPO))

from app.core.config import settings                        # noqa: E402

if str(settings.DATABASE_DIR.resolve()).startswith(str((REPO / "data").resolve())):
    print("FATAL: DATABASE_DIR 落在仓库 data/ 内，拒绝执行")
    sys.exit(2)

from app.core.database import db                            # noqa: E402
from app.scripts.migrate_v2 import run as migrate           # noqa: E402
from app.modules.links import service as link_service       # noqa: E402
from app.modules.pages import service as page_service       # noqa: E402

PASS = 0
FAIL = 0

def ok(cond, label):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL: {label}")

db.init()
migrate(quiet=True)

# ---------- service 往返 ----------
saved = link_service.save_links([
    {"name": "甲站", "url": "https://a.example.com", "desc": "写代码"},
    {"name": "乙站", "url": "https://b.example.com", "desc": ""},
], "t", "-")
ok(len(saved) == 2, "links save 返回 2 条")
ok([x["name"] for x in saved] == ["甲站", "乙站"], "links 顺序保持")
got = link_service.get_links()
ok([x["url"] for x in got] == ["https://a.example.com", "https://b.example.com"], "links get 往返一致")
saved2 = link_service.save_links([{"name": "丙", "url": "https://c.example.com", "desc": "x"}], "t", "-")
ok(len(link_service.get_links()) == 1, "links 整表替换后仅 1 条")
link_service.save_links([
    {"name": "甲站", "url": "https://a.example.com", "desc": "写代码"},
], "t", "-")

psaved = page_service.save_pages([
    {"slug": "about-me", "title": "关于我", "summary": "一句话", "body": "正文甲", "visible": True},
    {"slug": "secret", "title": "隐藏页", "summary": "", "body": "正文乙", "visible": False},
], "t", "-")
ok(len(psaved) == 2, "pages save 返回 2 条")
pub = page_service.get_pages()
ok([p["slug"] for p in pub] == ["about-me"], "隐藏页不进公开列表")
allp = page_service.get_pages(include_hidden=True)
ok(len(allp) == 2, "include_hidden 返回 2 条")
ok(page_service.get_page("about-me")["body"] == "正文甲", "详情含正文")
ok(page_service.get_page("nope") is None, "未知 slug 返回 None")

# ---------- HTTP 信封 ----------
from fastapi.testclient import TestClient                    # noqa: E402
from app.main import app                                     # noqa: E402

with TestClient(app) as c:
    r = c.get("/api/public/links")
    ok(r.status_code == 200 and isinstance(r.json(), list), "公开友链 200 列表")
    ok([x["name"] for x in r.json()] == ["甲站"], "公开友链内容一致")
    r = c.get("/api/public/pages")
    ok(r.status_code == 200 and len(r.json()) == 1, "公开页面列表 1 条")
    ok("body" not in r.json()[0], "公开列表不含正文")
    r = c.get("/api/public/pages/about-me")
    ok(r.status_code == 200 and r.json()["body"] == "正文甲", "公开详情含正文")
    r = c.get("/api/public/pages/secret")
    ok(r.status_code == 404, "隐藏页公开 404")
    r = c.get("/api/public/pages/nope")
    ok(r.status_code == 404, "未知 slug 404")
    r = c.get("/api/admin/links")
    ok(r.status_code == 401, "管理端友链未登录 401")
    r = c.get("/api/admin/pages")
    ok(r.status_code == 401, "管理端页面未登录 401")
    r = c.put("/api/admin/pages", json={"items": []})
    ok(r.status_code == 401, "管理端页面保存未登录 401")

print(f"通过 {PASS} / 失败 {FAIL}")
sys.exit(1 if FAIL else 0)
