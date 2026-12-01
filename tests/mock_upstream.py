"""Mock OpenAI 兼容上游 —— P0 验收用（覆盖必测场景）。

触发词（取用户消息）：
  纯聊天   → 只返回文本
  两步     → 第 1 轮 list_todos，第 2 轮 list_pomodoro，第 3 轮文本
  分片     → tool_calls 的 id / name / arguments 分别拆成多帧
  坏参数   → list_todos 传 limit=999（Schema 越界）
  幽灵工具 → 调用不存在的 delete_everything
  超轮     → 永远返回工具调用
  写待办   → create_todo（P1 场景，P0 下应被白名单拒绝）
  其他     → 单个 list_todos
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def sse(obj) -> bytes:
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()


def frame(delta=None, finish=None) -> bytes:
    return sse({"choices": [{"delta": delta or {}, "finish_reason": finish}]})


def tc_chunk(args="", name="", call_id="", index=0) -> bytes:
    payload = {"index": index, "function": {}}
    if call_id:
        payload["id"] = call_id
        payload["type"] = "function"
    if name:
        payload["function"]["name"] = name
    if args:
        payload["function"]["arguments"] = args
    return frame({"tool_calls": [payload]})


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        messages = body.get("messages", [])
        users = " ".join(m.get("content") or "" for m in messages if m.get("role") == "user")
        tool_msgs = sum(1 for m in messages if m.get("role") == "tool")

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        out = b""

        if "纯聊天" in users:
            out += frame({"content": "你好，我是助手。"})
            out += frame({"content": "有什么可以帮你？"})
            out += frame(finish="stop")

        elif "两步" in users:
            if tool_msgs == 0:
                out += tc_chunk(json.dumps({"limit": 2}), "list_todos", "call_a")
                out += frame(finish="tool_calls")
            elif tool_msgs == 1:
                out += tc_chunk(json.dumps({"limit": 2}), "list_pomodoro", "call_b")
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "待办与专注记录都查完了。"})
                out += frame(finish="stop")

        elif "分片" in users:
            if tool_msgs == 0:
                # id / name / arguments 都拆帧，验证累积逻辑
                out += tc_chunk('{"lim', call_id="call_")
                out += tc_chunk("it", name="list_", call_id="split")
                out += tc_chunk('": 2, "done": -1}', name="todos")
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "分片参数已正确合并并执行。"})
                out += frame(finish="stop")

        elif "坏参数" in users:
            if tool_msgs == 0:
                out += tc_chunk(json.dumps({"limit": 999}), "list_todos", "call_bad")
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "参数被拒绝了，我换个问法。"})
                out += frame(finish="stop")

        elif "幽灵工具" in users:
            if tool_msgs == 0:
                out += tc_chunk("{}", "delete_everything", "call_ghost")
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "这个工具不存在，我无法执行。"})
                out += frame(finish="stop")

        elif "学习计划" in users and tool_msgs == 0:
            out += tc_chunk(json.dumps({
                "plan_name": "30天网络运维学习计划",
                "goal": "掌握 Linux 网络服务配置、网络故障排查和基础网络安全",
                "total_days": 30,
                "phases": [
                    {"name": "阶段一：Linux网络服务配置", "days": "第1-12天",
                     "objective": "掌握常用网络服务搭建", "deliverable": "独立搭建DHCP/DNS/NFS",
                     "tasks": [
                         {"title": "搭建实验环境", "due": "2026-12-03", "priority": 2},
                         {"title": "配置DHCP与DNS", "due": "2026-12-09", "priority": 1},
                     ]},
                    {"name": "阶段二：网络故障排查", "days": "第13-24天",
                     "objective": "掌握故障定位方法", "deliverable": "能定位常见网络故障",
                     "tasks": [
                         {"title": "学习抓包分析", "due": "2026-12-18", "priority": 1},
                     ]},
                    {"name": "阶段三：基础网络安全", "days": "第25-30天",
                     "objective": "建立安全意识", "deliverable": "掌握防火墙与访问控制",
                     "tasks": [
                         {"title": "配置iptables防火墙", "due": "2026-12-28", "priority": 1},
                     ]},
                ]}), "create_learning_plan", "call_plan")
            out += frame(finish="tool_calls")

        elif "完整场景" in users and tool_msgs == 0:
            out += tc_chunk(json.dumps({
                "name": "网络运维学习项目", "summary": "选拔演示用完整场景",
                "todos": [
                    {"content": "网络基础知识复习"},
                    {"content": "Linux 网络服务配置", "priority": 1},
                    {"content": "网络故障排查训练", "due": "2026-12-05"},
                ]}), "create_project_with_todos", "call_pw")
            out += frame(finish="tool_calls")

        elif "建项目" in users and tool_msgs == 0:
            out += tc_chunk(json.dumps({"name": "mock 独立创建的项目"}), "create_project", "call_pp")
            out += frame(finish="tool_calls")

        elif "写待办" in users and tool_msgs == 0:
            out += tc_chunk(json.dumps({"content": "P0 下不该被创建的待办"}),
                            "create_todo", f"call_w{len(users)}")
            out += frame(finish="tool_calls")

        elif "坏JSON" in users:
            if tool_msgs == 0:
                out += tc_chunk('{"limit":', "list_todos", "call_badjson")
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "参数不完整，我不会执行它。"})
                out += frame(finish="stop")

        elif "并行两工具" in users:
            if tool_msgs < 2:
                out += tc_chunk(json.dumps({"limit": 1}), "list_todos", "call_p1", index=0)
                out += tc_chunk(json.dumps({"limit": 1}), "list_pomodoro", "call_p2", index=1)
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "两个工具都执行完了。"})
                out += frame(finish="stop")

        elif "超轮" in users:
            out += tc_chunk(json.dumps({"limit": 1}), "list_todos", f"call_{tool_msgs}")
            out += frame(finish="tool_calls")

        else:
            if tool_msgs == 0:
                out += tc_chunk(json.dumps({"limit": 3}), "list_todos", "call_1")
                out += frame(finish="tool_calls")
            else:
                out += frame({"content": "已查到待办，共 "})
                out += frame({"content": "若干条。"})
                out += frame(finish="stop")

        self.wfile.write(out)
        self.wfile.write(b"data: [DONE]\n\n")

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            body = json.dumps({"object": "list", "data": [{"id": "mock-chat", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 3999), Handler).serve_forever()
