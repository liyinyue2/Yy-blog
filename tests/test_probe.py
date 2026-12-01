"""模型探测（probe）行为测试：用可控桩服务验证三类测试的判定语义。

重点证明「HTTP 200 ≠ 成功」：
- 只返回文本没有 tool_calls        → FC 测试必须失败
- tool_calls 有但工具名不对        → 必须失败
- arguments 不是合法 JSON          → 必须失败
- arguments 缺必需字段             → 必须失败
- finish_reason 不是 tool_calls    → 仍判成功，但带 flags 标记
- /models 返回空列表               → 判成功且 models 为空
- 401                              → 归类 auth
"""
import json
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.modules.ai import probe
from app.modules.ai.config_store import EffectiveConfig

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


def frame(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


class Handler(BaseHTTPRequestHandler):
    """按 URL 首段决定行为，便于一个桩覆盖多场景。"""

    def _send(self, obj, code=200):
        body = frame(obj)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        mode = self.path.split("/")[1] if self.path.count("/") >= 1 else ""
        if self.path.endswith("/models"):
            if mode == "empty":
                return self._send({"object": "list", "data": []})
            if mode == "auth":
                return self._send({"error": "unauthorized"}, 401)
            return self._send({"object": "list", "data": [{"id": "m-1"}, {"id": "m-2"}]})
        self._send({"error": "not found"}, 404)

    def do_POST(self):
        mode = self.path.split("/")[1] if self.path.count("/") >= 1 else ""
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)

        if mode == "text":
            return self._send({"choices": [{"message": {"role": "assistant",
                                                        "content": "只有文本"}, 
                                             "finish_reason": "stop"}]})
        if mode == "badname":
            return self._send({"choices": [{"message": {"role": "assistant", "content": None,
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "wrong_tool", "arguments": '{"text":"x"}'}}]},
                "finish_reason": "tool_calls"}]})
        if mode == "badjson":
            return self._send({"choices": [{"message": {"role": "assistant", "content": None,
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "probe_echo", "arguments": '{text: x'}}]},
                "finish_reason": "tool_calls"}]})
        if mode == "missing":
            return self._send({"choices": [{"message": {"role": "assistant", "content": None,
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "probe_echo", "arguments": '{"other":1}'}}]},
                "finish_reason": "tool_calls"}]})
        if mode == "mismatch":
            return self._send({"choices": [{"message": {"role": "assistant", "content": None,
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "probe_echo", "arguments": '{"text":"hi"}'}}]},
                "finish_reason": "stop"}]})
        if mode == "auth":
            return self._send({"error": "unauthorized"}, 401)
        return self._send({"choices": [{"message": {"role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "probe_echo", "arguments": '{"text":"hi"}'}}]},
            "finish_reason": "tool_calls"}]})

    def log_message(self, *args):
        pass


def cfg(port, mode, model="m"):
    return EffectiveConfig(service_type="openai",
                           base_url=f"http://127.0.0.1:{port}/{mode}/v1",
                           model=model, api_key="", timeout=10,
                           source="draft", has_key=False)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    print(f"probe 测试（桩端口 {port}）")
    try:
        r = probe.test_connection(cfg(port, "ok"))
        check("① 连接成功并解析模型 ID",
              r.ok and r.detail["models"] == ["m-1", "m-2"], str(r.detail))

        r = probe.test_connection(cfg(port, "empty"))
        check("② 模型列表为空仍判连接成功",
              r.ok and r.detail["models"] == [], str(r.detail))

        r = probe.test_connection(cfg(port, "auth"))
        check("③ 401 归类 auth", not r.ok and r.kind == "auth", f"{r.kind} {r.message}")

        r = probe.test_chat(cfg(port, "text"))
        check("④ 对话测试通过并带回 finish_reason 与回复片段",
              r.ok and r.detail.get("finish_reason") == "stop"
              and r.detail.get("reply") == "只有文本", str(r.detail))

        r = probe.test_tool_calling(cfg(port, "ok"))
        check("⑤ FC 正常：工具名与参数均校验通过",
              r.ok and r.detail["tool"] == "probe_echo"
              and r.detail["arguments"] == {"text": "hi"} and r.detail["flags"] == [],
              str(r.detail))

        r = probe.test_tool_calling(cfg(port, "text"))
        check("⑥ 只有文本没有 tool_calls → FC 失败",
              not r.ok and "finish_reason" in r.message, r.message)

        r = probe.test_tool_calling(cfg(port, "badname"))
        check("⑦ 工具名不符 → FC 失败", not r.ok and "工具名不符" in r.message, r.message)

        r = probe.test_tool_calling(cfg(port, "badjson"))
        check("⑧ 参数非法 JSON → FC 失败", not r.ok and "不是合法 JSON" in r.message, r.message)

        r = probe.test_tool_calling(cfg(port, "missing"))
        check("⑨ 参数缺必需字段 → FC 失败", not r.ok and "必需字段" in r.message, r.message)

        r = probe.test_tool_calling(cfg(port, "mismatch"))
        check("⑩ finish_reason=stop 但含 tool_calls → 通过且标记差异",
              r.ok and "finish_reason_mismatch" in r.detail.get("flags", []), str(r.detail))

        r = probe.test_tool_calling(cfg(port, "auth"))
        check("⑪ FC 遇 401 归类 auth", not r.ok and r.kind == "auth", r.kind)
    finally:
        srv.shutdown()

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
