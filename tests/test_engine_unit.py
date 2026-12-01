"""Agent Engine 内部逻辑单元测试（不联网、不调模型）。

覆盖两类最容易踩坑的细节：
1. 流式片段累积：增量式 / 累计式重发 / 重复发送 三种上游风格都不能把工具名拼错；
2. 端点拼接：用户把 Base URL 填成完整端点时不能拼出 `.../chat/completions/chat/completions`。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.modules.ai.engine import _accumulate, _merge_call, endpoint_url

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
    # 1. 片段累积
    cases = [
        ("", "list_", "list_", "首片"),
        ("list_", "todos", "list_todos", "增量式"),
        ("list_", "list_todos", "list_todos", "累计式重发（旧实现会拼成 list_list_todos）"),
        ("list_todos", "list_todos", "list_todos", "完全重复"),
        ("list_todo", "s", "list_todos", "单字符增量"),
        ("abc", "xyz", "abcxyz", "无关片段仍需拼接"),
    ]
    for existing, piece, want, label in cases:
        got = _accumulate(existing, piece)
        check(f"① 名称累积：{label}", got == want, f"{existing!r}+{piece!r}={got!r}")

    # 2. 多工具按 index 归并，互不干扰
    calls = {}
    _merge_call(calls, {"index": 0, "id": "call_a", "function": {"name": "list_", "arguments": '{"li'}})
    _merge_call(calls, {"index": 1, "id": "call_b", "function": {"name": "list_projects", "arguments": "{}"}})
    _merge_call(calls, {"index": 0, "function": {"name": "todos", "arguments": 'mit": 1}'}})
    merged = [calls[i] for i in sorted(calls)]
    check("② 两个 index 互不串台",
          merged[0]["function"]["name"] == "list_todos"
          and merged[0]["function"]["arguments"] == '{"limit": 1}'
          and merged[1]["function"]["name"] == "list_projects", str(merged))

    # 3. ID 分片
    calls = {}
    _merge_call(calls, {"index": 0, "id": "call_", "function": {"name": "list_todos", "arguments": "{}"}})
    _merge_call(calls, {"index": 0, "id": "split", "function": {}})
    check("③ ID 分片可累积", calls[0]["id"] == "call_split", calls[0]["id"])

    # 4. 端点拼接
    urls = [
        ("http://h:8000/v1", "http://h:8000/v1/chat/completions"),
        ("http://h:8000/v1/", "http://h:8000/v1/chat/completions"),
        ("http://h:8000/v1/chat/completions", "http://h:8000/v1/chat/completions"),
        ("http://h:8000/v1/models", "http://h:8000/v1/chat/completions"),
    ]
    for base, want in urls:
        got = endpoint_url(base, "/chat/completions")
        check(f"④ 端点拼接：{base}", got == want, f"得到 {got}")

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
