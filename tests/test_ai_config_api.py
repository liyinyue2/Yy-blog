"""AI 模型配置中心：API 层测试（真实 HTTP，自带桩服务，不依赖外部 mock）。

覆盖：管理员鉴权、密钥不外泄、URL 校验、连接/对话/FC 三类测试在"合规服务"下通过、
在"不可达/路径错误"下正确分类、清除密钥、恢复环境变量，
以及"保存并启用后 Agent 立即用新配置（不重启）"与"配置驱动的完整闭环"。

前置：被测实例必须设置 AI_CONFIG_ENCRYPTION_KEY（≥16 字符），否则保存密钥会被拒绝（这是预期行为）。

两道闸门（2026-12 事故后加）：
1. 目标端口解析为 3002 → 直接拒绝（退出码 2）：3002 是主预览实例，本测试会清空它的 AI 配置。
2. 写入用例（PUT /config、POST /config/reset、建会话/聊天、以及依赖"已保存配置"的测试）
   默认**不执行**；只有显式设置 ALLOW_DESTRUCTIVE=1 才会跑。默认只跑只读校验。

用法：
    python tests/test_ai_config_api.py http://127.0.0.1:3003            # 只读校验
    ALLOW_DESTRUCTIVE=1 python tests/test_ai_config_api.py http://127.0.0.1:3003
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3003").rstrip("/")

# 本套测试的写入部分会 PUT 配置并调用 /config/reset，**会清空目标实例的 AI 配置**。
# 3002 是主预览实例、连真实数据库，对着它跑一次就会把用户的模型配置清掉
# （2026-12 已实际发生过两次：清 ai_* 配置、清全部 ai_* 行）。
# 判定用 urlsplit().port 而不是 ":3002" in BASE 的字符串包含：
# 字符串包含会漏判（地址里带 :3002 但在路径/账号里）也会误判（:30020 之类）。
ALLOW_DESTRUCTIVE = os.environ.get("ALLOW_DESTRUCTIVE", "").strip() == "1"


def _target_port(url: str):
    """解析目标端口；返回 None 表示无法判定（调用处一律拒绝）。"""
    try:
        parts = urllib.parse.urlsplit(url if "//" in url else "//" + url)
    except ValueError:
        return None
    try:
        if parts.port is not None:
            return parts.port
    except ValueError:          # 端口不是数字
        return None
    return {"https": 443, "http": 80}.get(parts.scheme)


_TARGET_PORT = _target_port(BASE)
if _TARGET_PORT is None:
    print(f"拒绝执行：无法从 {BASE!r} 解析出目标端口。")
    print("请传入完整地址，例如 http://127.0.0.1:3003")
    sys.exit(2)
if _TARGET_PORT == 3002:
    print("拒绝执行：3002 是主预览实例，本测试会清空它的 AI 配置。")
    print("请用隔离实例：DATABASE_DIR=C:/tmp/xxx uvicorn ... --port 3003")
    sys.exit(2)

SECRET = "sk-live-SHOULD-NOT-LEAK-9988"
passed = 0
failed = 0
skipped = 0


# ---------- 内置桩：一个最小的 OpenAI 兼容服务 ----------

class StubHandler(BaseHTTPRequestHandler):
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") == "/v1/models":     # 严格路径：错误前缀应得 404
            return self._json({"object": "list", "data": [
                {"id": "stub-model-a"}, {"id": "stub-model-b"}]})
        self._json({"error": {"message": "not found"}}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        forced = isinstance(body.get("tool_choice"), dict)
        stream = bool(body.get("stream"))
        tool_msgs = sum(1 for m in body.get("messages", []) if m.get("role") == "tool")

        if not stream:
            if forced and body.get("tools"):
                return self._json({"choices": [{
                    "message": {"role": "assistant", "content": None, "tool_calls": [{
                        "id": "call_probe", "type": "function",
                        "function": {"name": "probe_echo", "arguments": '{"text":"hi"}'}}]},
                    "finish_reason": "tool_calls"}]})
            return self._json({"choices": [{
                "message": {"role": "assistant", "content": "桩回复：你好"},
                "finish_reason": "stop"}]})

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if body.get("tools") and tool_msgs == 0:
            payload = json.dumps({"limit": 2}, ensure_ascii=False)
            self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_stub", "type": "function",
                 "function": {"name": "list_todos", "arguments": payload}}]}}],
                "finish_reason": None}) + "\n\n").encode())
            self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\n')
        else:
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"\xe5\xb7\xb2\xe6\x9f\xa5\xe8\xaf\xa2\xe3\x80\x82"}}]}\n\n')
            self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n')
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def start_stub():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/v1"


# ---------- 工具函数 ----------

def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def skip(name, reason="需写入目标实例配置，未设置 ALLOW_DESTRUCTIVE=1"):
    """写入类用例被闸门挡下时记账：跳过数必须显式打印，不能静默减少。"""
    global skipped
    skipped += 1
    print(f"  SKIP  {name}（{reason}）")


def print_report():
    if skipped:
        print(f"\n结果：{passed} 通过 / {failed} 失败 / {skipped} 跳过"
              f"（跳过的是写入用例，需 ALLOW_DESTRUCTIVE=1；已执行 {passed + failed} 项）")
    else:
        print(f"\n结果：{passed} 通过 / {failed} 失败")


def call(path, method="GET", token=None, body=None):
    req = urllib.request.Request(BASE + path, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=60) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        try:
            return exc.code, json.loads(payload or b"null")
        except ValueError:
            return exc.code, {"raw": payload.decode("utf-8", "replace")[:200]}


def stream_chat(token, cid, text):
    events = []
    req = urllib.request.Request(BASE + "/api/space/ai/chat", method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Content-Type", "application/json")
    body = json.dumps({"conversation_id": cid, "content": text}).encode()
    with urllib.request.urlopen(req, data=body, timeout=60) as resp:
        for line in resp:
            raw = line.decode("utf-8", "replace").strip()
            if raw.startswith("data: {"):
                try:
                    events.append(json.loads(raw[6:]))
                except ValueError:
                    pass
    return events


def main():
    srv, stub = start_stub()
    mode = ("写入模式 ALLOW_DESTRUCTIVE=1，会改动目标实例配置"
            if ALLOW_DESTRUCTIVE else "只读模式（写入用例跳过）")
    print(f"AI 配置 API 测试 → {BASE}（桩服务 {stub}）")
    print(f"  模式：{mode}")
    try:
        st, _ = call("/api/space/ai/config")
        check("① 未登录访问配置 401", st == 401, f"实际 {st}")

        st, data = call("/api/auth/login", "POST",
                        body={"username": "admin", "password": "admin"})
        token = (data or {}).get("access_token", "")
        if not token:
            print("登录失败"); return 1

        st, cfg = call("/api/space/ai/config", token=token)
        check("② 读取配置成功", st == 200 and "has_key" in cfg, str(cfg)[:120])
        check("③ 配置视图不含密钥字段", "api_key" not in json.dumps(cfg), "")

        # ---------- 只读校验：不改变目标实例的任何数据 ----------
        # ⑬⑭⑮ 显式带 base_url/model 调 /test/*、/models，服务端 config_router 只在
        # "未指定 base_url/model"（即用已保存配置）时才 record_test() 落库，
        # 所以这三项不会写入 settings，可以放心放在只读段。
        st, r = call("/api/space/ai/test/connection", "POST", token,
                     {"base_url": "http://127.0.0.1:9/v1", "model": "m"})
        check("⑬ 不可达归类 network", r["kind"] == "network", str(r)[:120])
        st, r = call("/api/space/ai/test/connection", "POST", token,
                     {"base_url": stub.replace("/v1", "/wrong"), "model": "m"})
        check("⑭ 路径错误给出 404 提示", r["kind"] in ("model", "upstream"), str(r)[:140])

        st, r = call("/api/space/ai/models", "POST", token, {"base_url": stub, "model": "m"})
        check("⑮ 模型列表返回 2 个", r["ok"] is True and len(r["models"]) == 2, str(r)[:120])

        # ---------- 写入用例：默认不执行，必须显式 ALLOW_DESTRUCTIVE=1 ----------
        if not ALLOW_DESTRUCTIVE:
            for name in ("④ 非 http(s) 地址被拒 400", "⑤ 含凭据的地址被拒 400",
                         "⑥ 保存配置成功（密钥加密）", "⑦ 保存响应不含明文密钥",
                         "⑧ 再次读取不回传密钥", "⑨ 生效来源切换为后台配置",
                         "⑩ 连接测试通过并返回模型列表", "⑪ 对话测试通过",
                         "⑫ Function Calling 测试通过（校验名称与参数）",
                         "⑯ 空密钥不清除已有密钥", "⑰ 显式清除密钥生效",
                         "⑱ 配置驱动完整闭环：工具调用→结果→文本",
                         "⑲ 工具结果包含真实业务数据", "⑳ 恢复环境变量成功"):
                skip(name)
            print_report()
            return 0 if failed == 0 else 1

        st, _ = call("/api/space/ai/config", "PUT", token, {
            "service_type": "openai", "base_url": "ftp://x/v1", "model": "m"})
        check("④ 非 http(s) 地址被拒 400", st == 400, f"实际 {st}")
        st, _ = call("/api/space/ai/config", "PUT", token, {
            "service_type": "openai", "base_url": "http://u:p@h/v1", "model": "m"})
        check("⑤ 含凭据的地址被拒 400", st == 400, f"实际 {st}")

        st, saved = call("/api/space/ai/config", "PUT", token, {
            "service_type": "openai", "base_url": stub, "model": "stub-model-a",
            "timeout": 20, "api_key": SECRET, "activate": True})
        master_missing = st == 400 and "主密钥" in json.dumps(saved)
        check("⑥ 保存配置成功（密钥加密）", st == 200 and saved.get("has_key") is True,
              "实例未设置 AI_CONFIG_ENCRYPTION_KEY" if master_missing else f"{st} {saved}")
        check("⑦ 保存响应不含明文密钥", SECRET not in json.dumps(saved), "")
        st, cfg2 = call("/api/space/ai/config", token=token)
        check("⑧ 再次读取不回传密钥",
              SECRET not in json.dumps(cfg2) and cfg2["has_key"] is True, "")
        check("⑨ 生效来源切换为后台配置", cfg2["source"] == "db", cfg2["source"])

        if not master_missing:
            st, r = call("/api/space/ai/test/connection", "POST", token, {})
            check("⑩ 连接测试通过并返回模型列表",
                  r["ok"] is True and r["detail"].get("models"), str(r)[:140])
            st, r = call("/api/space/ai/test/chat", "POST", token, {})
            check("⑪ 对话测试通过", r["ok"] is True and r["detail"].get("reply"), str(r)[:140])
            st, r = call("/api/space/ai/test/tool-calling", "POST", token, {})
            check("⑫ Function Calling 测试通过（校验名称与参数）",
                  r["ok"] is True and r["detail"].get("tool") == "probe_echo"
                  and r["detail"].get("arguments") == {"text": "hi"}, str(r)[:160])

        if not master_missing:
            st, saved = call("/api/space/ai/config", "PUT", token, {
                "service_type": "openai", "base_url": stub, "model": "stub-model-a",
                "api_key": ""})
            check("⑯ 空密钥不清除已有密钥", saved["has_key"] is True, str(saved)[:100])
            st, saved = call("/api/space/ai/config", "PUT", token, {
                "service_type": "openai", "base_url": stub, "model": "stub-model-a",
                "clear_key": True})
            check("⑰ 显式清除密钥生效", saved["has_key"] is False, str(saved)[:100])

        # 配置驱动完整闭环：保存指向桩的配置 → Agent 调工具 → 回灌 → 文本
        call("/api/space/ai/config", "PUT", token, {
            "service_type": "openai", "base_url": stub, "model": "stub-model-a",
            "activate": True})
        st, conv = call("/api/space/ai/conversations", "POST", token, {"title": "cfg-loop"})
        events = stream_chat(token, conv["id"], "列一下待办")
        kinds = [e.get("type") for e in events if e.get("type")]
        check("⑱ 配置驱动完整闭环：工具调用→结果→文本",
              "tool_call" in kinds and "tool_result" in kinds
              and any("delta" in e for e in events), str(kinds))
        tool_res = next((e for e in events if e.get("type") == "tool_result"), None)
        check("⑲ 工具结果包含真实业务数据", tool_res and tool_res.get("ok") is True
              and "total" in (tool_res.get("preview") or ""), str(tool_res)[:120])

        st, back = call("/api/space/ai/config/reset", "POST", token, {})
        check("⑳ 恢复环境变量成功", st == 200 and "source" in back, str(back)[:100])
    finally:
        srv.shutdown()

    print_report()
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
