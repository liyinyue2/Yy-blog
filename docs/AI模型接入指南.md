# AI 模型接入指南

> 面向运维/使用者：如何在 Y's Space 里接入一台外部推理服务器。
> 前置知识（各框架启动命令、Docker 网络注意事项）见 `docs/P0.5-阶段七-真实模型接入准备.md`。

---

## 一、两条路：界面配置（推荐）或环境变量

| 方式 | 适用场景 | 优先级 |
|---|---|---|
| 后台「AI 模型配置」页 | 日常使用、随时切换模型 | **高**（`ai_enabled=1` 时生效） |
| `.env` 环境变量 | 首次部署、容器化、无界面场景 | 低（数据库无启用配置时兜底） |

环境变量方式：

```bash
AI_BASE_URL=http://192.168.1.10:8000/v1
AI_MODEL=Qwen2.5-7B-Instruct
AI_API_KEY=                 # 内网无鉴权可留空（留空则不发送 Authorization 头）
AI_TIMEOUT=60               # 可选，单次上游请求超时（秒）
AI_CONFIG_ENCRYPTION_KEY=<至少16字符的随机串>   # 需要后台保存密钥时必须配置
```

> `AI_CONFIG_ENCRYPTION_KEY` 只用于加密数据库中保存的 API Key，**不配也能用**（只是无法在后台保存密钥）。
> 更换它会导致已存的密钥无法解密（表现为"未配置密钥"），需重新填写。

---

## 二、配置模型地址（Base URL）

**入口**：`/space/ai/config` → 「API Base URL」

规则：

1. 必须 `http://` 或 `https://` 开头
2. **必须带 `/v1`**（服务端真实接口是 `{BaseURL}/chat/completions`）
3. 尾斜杠可有可无（会自动去掉）
4. 不能带用户名密码（`user:pass@`）
5. 内网地址允许

| 填写 | 结果 |
|---|---|
| `http://192.168.1.10:8000/v1` | ✅ |
| `http://192.168.1.10:8000` | ❌ 404（缺 `/v1`） |
| `192.168.1.10:8000/v1` | ❌ 缺协议 |

---

## 三、配置模型名称（Model ID）

**不要凭印象填**，用服务端返回的原值：

```bash
curl -s http://<主机>:<端口>/v1/models
# 取 data[].id 的原值，例如 "Qwen/Qwen2.5-7B-Instruct" 或 "qwen2.5:7b"
```

界面里两种填法都支持：

- 点「**获取模型列表**」→ 从下拉候选中选（推荐）
- 直接手输（列表不可用、或服务不实现 `/models` 时）

> **列表加载失败不影响手动填写**，两者互不阻塞。

---

## 四、测试连接

点击「测试连接」→ 后端执行 `GET {BaseURL}/models`。

| 结果 | 含义 | 处理 |
|---|---|---|
| 通过 + "发现 N 个模型" | 地址可达、路径正确 | 继续下一步 |
| 失败 `network` | 连不上/超时 | 查网络、端口、容器 `127.0.0.1` 问题 |
| 失败 `model`（404） | 路径不对，多半缺 `/v1` | 补全 Base URL |
| 失败 `auth`（401/403） | 密钥无效 | 检查 API Key |
| 通过但"发现 0 个模型" | 服务可达但未返回列表 | 可继续，手动填模型名 |

---

## 五、测试聊天

点击「对话测试」→ 后端发一条固定短消息（`stream=false`, `max_tokens=32`）。

通过判定：`choices[0].message.content` 非空。结果里会显示 `finish_reason` 与回复片段。

> 这一步只证明"模型能正常回答"，**不证明它支持工具调用**。

---

## 六、测试 Function Calling

点击「Function Calling 测试」→ 后端发一个**专用探测工具** `probe_echo`，并强制 `tool_choice`。

判定（缺一即失败）：

1. 响应里 `tool_calls` 非空
2. `finish_reason` 为 `tool_calls`（若为 `stop` 但确有 tool_calls，判通过并标记 `finish_reason_mismatch`）
3. 工具名等于 `probe_echo`
4. `arguments` 是合法 JSON 对象
5. 含必填字段 `text`

```json
// 通过时的典型回显（界面会展示解析后的结果）
{ "finish_reason": "tool_calls", "tool": "probe_echo", "arguments": {"text": "hello"} }
```

**探测工具无副作用**，只用于验证，不触碰任何业务数据。

> 该模型若"只回文本不调工具"，常见原因是服务端没开工具解析（vLLM 缺 `--enable-auto-tool-choice`、SGLang `--tool-call-parser` 与模型不匹配）。

---

## 七、保存并启用

四个操作的区别：

| 按钮 | 行为 | 是否影响 AI 对话 |
|---|---|---|
| 保存配置 | 写入数据库，`ai_enabled=0` | ❌ 仍用原配置 |
| **保存并启用** | 写入数据库，`ai_enabled=1` | ✅ **下一次请求立即生效** |
| 测试当前配置 | 依次跑连接/对话/FC（用表单当前值，未保存也测） | ❌ 不改配置 |
| 恢复环境变量默认 | 删除数据库配置 | ✅ 回退到 `.env` |

**无需重启**：每次 AI 请求都会重新读取生效配置。

---

## 八、切换模型

三种方式，按场景选：

| 场景 | 操作 |
|---|---|
| 同一台服务器换模型 | 配置页改「模型名称」→ 保存并启用 |
| 换到另一台服务器 | 配置页改 Base URL（+ 必要时改密钥）→ 保存并启用 |
| 临时回退到 `.env` | 点「恢复环境变量默认」 |

**切换前建议先「测试连接」+「Function Calling 测试」**，因为不同模型对工具调用的支持差异很大，直接切过去可能出现"能聊天但不会调工具"。

> 切换模型不影响已保存的历史对话，但历史消息格式（尤其含 tool_calls 的）可能不被新模型理解，属正常现象。

---

## 九、常见错误速查

| 现象 | 最可能原因 |
|---|---|
| 对话返回 503 | 未配置 Base URL / 模型名 |
| 对话返回 429 | 触发限流（默认 60 秒 10 次，`AI_RATE_MAX` 可调） |
| 错误块显示"无法连接 …:port" | 服务未启动 / 端口不通 / 容器内用了 `127.0.0.1` |
| 错误块显示"服务端返回错误 404" | Base URL 少了 `/v1`，或模型名不对 |
| 错误块显示 401/403 | 密钥错误、或服务要求鉴权但没配 |
| 一直"调用中"然后变"已中断" | 流被中断（超时/服务崩溃/反代缓冲） |
| 模型只回文字、从不调工具 | 服务端未开启工具解析（见各框架启动参数） |
| 保存密钥报 400"未配置主密钥" | 未设置 `AI_CONFIG_ENCRYPTION_KEY`（≥16 字符） |

---

## 十、接口速查（管理员令牌）

```bash
TOKEN=...   # POST /api/auth/login 获取

curl -H "Authorization: Bearer $TOKEN" http://host:3002/api/space/ai/config
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"base_url":"http://192.168.1.10:8000/v1","model":"Qwen2.5-7B-Instruct"}' \
     http://host:3002/api/space/ai/test/connection
```
