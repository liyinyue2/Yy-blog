"""S3 媒体库：缩略图端点契约测试（进程内，不访问网络）。

覆盖：未登录 401、图片 200+webp 缓存、非图 415、缺行 404、列表含 mime。
自带隔离 + 真实库硬闸门（照抄 test_s3_calendar.py 模式）。

    .venv/Scripts/python.exe tests/test_s3_media.py
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-media-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))

sys.path.insert(0, str(REPO))

from app.core.config import settings                        # noqa: E402

if str(settings.DATABASE_DIR.resolve()).startswith(str((REPO / "data").resolve())):
    print("FATAL: DATABASE_DIR 落在仓库 data/ 内，拒绝执行")
    sys.exit(2)

from app.core.database import db                            # noqa: E402
from app.core import security                               # noqa: E402
from app.scripts.migrate_v2 import run as migrate           # noqa: E402
from app.main import app                                    # noqa: E402
from fastapi.testclient import TestClient                   # noqa: E402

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

# ---------- 造一个真 PNG + 一个 TXT ----------
from PIL import Image                                       # noqa: E402

cloud_dir = (settings.UPLOAD_DIR / "cloud").resolve()
cloud_dir.mkdir(parents=True, exist_ok=True)
png_name = "aaaa1111.png"
img_path = cloud_dir / png_name
Image.new("RGB", (640, 480), (30, 90, 200)).save(img_path, "PNG")
txt_name = "bbbb2222.txt"
(cloud_dir / txt_name).write_text("hello", encoding="utf-8")

conn = db.conn()
conn.execute("INSERT INTO users (username, password_hash, role, created_at) "
             "VALUES ('t', 'x', 'admin', datetime('now','localtime'))")
conn.execute("INSERT INTO files (uuid_name, original_name, size, mime, created_at) "
             "VALUES (?, ?, ?, 'image/png', datetime('now','localtime'))",
             (png_name, "pic.png", img_path.stat().st_size))
conn.execute("INSERT INTO files (uuid_name, original_name, size, mime, created_at) "
             "VALUES (?, ?, ?, 'text/plain', datetime('now','localtime'))",
             (txt_name, "note.txt", 5))
conn.commit()
rows = conn.execute("SELECT id, mime FROM files ORDER BY id").fetchall()
pid = {r["mime"]: r["id"] for r in rows}

token = security.create_access_token({"username": "t", "role": "admin"})
H = {"Authorization": f"Bearer {token}"}
client = TestClient(app)

r = client.get(f"/api/cloud/thumb/{pid['image/png']}")
ok(r.status_code == 401, "未登录 401")

r = client.get(f"/api/cloud/thumb/{pid['image/png']}", headers=H)
ok(r.status_code == 200, "图片缩略图 200")
ok(r.headers.get("content-type", "").startswith("image/webp"), "content-type webp")
tpath = cloud_dir / "thumbs" / (png_name + ".webp")
ok(tpath.exists(), "缓存文件已生成")
mtime1 = tpath.stat().st_mtime_ns
r = client.get(f"/api/cloud/thumb/{pid['image/png']}", headers=H)
ok(r.status_code == 200 and tpath.stat().st_mtime_ns == mtime1, "二次命中缓存不重生成")

r = client.get(f"/api/cloud/thumb/{pid['text/plain']}", headers=H)
ok(r.status_code == 415, "非图片 415")
r = client.get("/api/cloud/thumb/999999", headers=H)
ok(r.status_code == 404, "缺行 404")

r = client.get("/api/cloud/files?limit=100", headers=H)
_body = r.json()
_items = _body if isinstance(_body, list) else _body.get("items", [])
ok(r.status_code == 200 and any(i.get("mime") == "image/png" for i in _items),
   "列表含 mime 供画廊过滤")

print(f"通过 {PASS} / 失败 {FAIL}")
sys.exit(1 if FAIL else 0)
