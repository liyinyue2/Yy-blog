"""冒烟测试：只依赖标准库，不引入 pytest。

用途：每次改动后 30 秒内确认"站点没塌"——页面可达、鉴权边界正确、公开接口有响应。

用法：
    python tests/smoke_test.py                     # 默认 http://127.0.0.1:3002
    python tests/smoke_test.py http://127.0.0.1:3003

退出码：0 全通过 / 1 有失败。故意不测"错误密码"，避免消耗登录失败限流额度。
"""
import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3002").rstrip("/")
USERNAME = "admin"
PASSWORD = "admin"

passed = 0
failed = 0


def call(path, method="GET", token=None, body=None, raw=False):
    req = urllib.request.Request(BASE + path, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=10) as resp:
            payload = resp.read()
            return resp.status, (payload if raw else _json(payload)), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        return exc.code, (payload if raw else _json(payload)), dict(exc.headers)


def _json(payload):
    try:
        return json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def main():
    print(f"冒烟测试 → {BASE}")

    # 1. 公开面
    status, _, _ = call("/")
    check("首页 200", status == 200, f"实际 {status}")

    status, data, _ = call("/api/health")
    check("健康检查 ok", status == 200 and (data or {}).get("status") == "ok", f"实际 {status}")

    for path in ("/api/articles", "/api/settings", "/api/public/resources",
                 "/api/public/music/tracks"):
        status, data, _ = call(path)
        check(f"{path} 200", status == 200, f"实际 {status}")

    status, _, _ = call("/space")
    check("SPA 深链 /space 200", status == 200, f"实际 {status}")

    # 2. 鉴权边界（无令牌）
    for path in ("/api/admin/articles", "/api/admin/audit", "/api/cloud/files",
                 "/api/workspace/todos", "/api/space/search?q=x"):
        status, _, _ = call(path)
        check(f"{path} 无令牌 401", status == 401, f"实际 {status}")

    # 3. 登录 + 令牌类型校验
    status, data, _ = call("/api/auth/login", "POST",
                           body={"username": USERNAME, "password": PASSWORD})
    token = (data or {}).get("access_token", "")
    refresh = (data or {}).get("refresh_token", "")
    check("管理员登录成功", status == 200 and bool(token), f"实际 {status}")

    if token:
        status, _, _ = call("/api/admin/articles", token=token)
        check("access 令牌可访问管理接口", status == 200, f"实际 {status}")

        status, _, _ = call("/api/admin/articles", token=refresh)
        check("refresh 冒充 access 被拒 401", status == 401, f"实际 {status}")

        status, data, headers = call("/api/admin/audit", token=token)
        check("审计日志可读", status == 200 and isinstance((data or {}).get("items"), list),
              f"实际 {status}")

    # 4. 安全响应头
    status, _, headers = call("/")
    csp = {k.lower(): v for k, v in headers.items()}.get("content-security-policy", "")
    check("CSP 存在且限制脚本源", "script-src 'self'" in csp, csp[:60] or "缺失")

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
