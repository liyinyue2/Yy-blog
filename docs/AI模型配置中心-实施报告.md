# AI 模型配置中心 · 实施报告

**时间**：2026-11-30
**范围**：在现有管理后台新增「AI 模型配置」页，实现外部推理服务器配置的存储、加密、测试与动态生效
**结论**：功能已实现并通过契约级测试（单元 23 项 + API 18 项 + 冒烟 17 项 + 前端构建）；
**真实模型验证未进行**——环境中没有任何可用的推理服务器地址。

---

## 一、修改文件清单

### 新增

| 文件 | 职责 |
|---|---|
| `app/modules/ai/config_store.py` | 配置存储（复用 settings 表）、Fernet 加解密、优先级解析、URL/超时校验 |
| `app/modules/ai/probe.py` | 三项独立探测：连接（/models）、对话、Function Calling；错误五分类 |
| `app/modules/ai/config_router.py` | 7 个管理接口（GET/PUT/reset + connection/chat/tool-calling/models） |
| `frontend/src/admin/panels/AiConfigPanel.vue` | 配置页（四区域，沿用现有玻璃/卡片/按钮样式） |
| `tests/test_ai_config.py` | 存储与安全逻辑测试（进程内，23 项） |
| `tests/test_ai_config_api.py` | API 层测试（真实 HTTP，18 项） |

### 修改

| 文件 | 改动 |
|---|---|
| `app/core/config.py` | 新增 `AI_TIMEOUT`、`AI_MAX_RESPONSE_BYTES`、`AI_CONFIG_ENCRYPTION_KEY` |
| `app/modules/ai/engine.py` | `iter_upstream` 改为**每次请求读当前生效配置**；`build_request(..., api_key)` 支持显式密钥 |
| `app/modules/ai/router.py` | 503 判断改为动态配置；旧版纯聊天通道同步改造 |
| `app/main.py` | 挂载 `ai_config_router` |
| `frontend/src/admin/SiteManager.vue` | 注册 `ai-config` 面板 |
| `frontend/src/router.js` | 新增 `/space/ai/config` 路由 |
| `frontend/src/space/SpaceShell.vue` | AI 中心菜单新增「模型配置」 |
| `requirements.txt` | 新增 `cryptography>=42` |

---

## 二、数据库迁移说明

**无需迁移**。配置复用已有的 `settings`（key/value）表，新增以下键：

```
ai_service_type / ai_base_url / ai_model / ai_timeout / ai_enabled
ai_api_key_enc        ← 密文，形如 "v1:gAAAAA..."
ai_last_test_at / ai_last_test_kind / ai_last_test_ok / ai_last_test_message
```

选择 KV 而非新表的原因：配置是单条、低频、整组读写的数据；KV 无需 DDL，也不会与 v4.6 的迁移文件产生冲突。

写入方式为 `INSERT ... ON CONFLICT(key) DO UPDATE`，与现有 `update_settings` 一致的幂等写法；`reset` 即删除上述键，`is_enabled` 缺省为 false。

---

## 三、配置读取流程

```
每次 AI 请求（chat / agent 循环的每一轮）
   └─ config_store.effective()
        ├─ 读 settings 中 ai_* 键
        ├─ ai_enabled == "1" ?  → 用数据库值（密钥 = Fernet 解密）
        │                        source = "db"
        └─ 否则                 → 用环境变量 AI_BASE_URL / AI_MODEL / AI_API_KEY
                                 source = "env"
   └─ 得到 EffectiveConfig(base_url, model, api_key, timeout, source, has_key)
        ├─ engine.iter_upstream  → 拼 URL、建请求、按 cfg.timeout 设超时
        └─ router.chat 503 判断  → base_url/model 缺失才 503（密钥可空）
```

关键点：

- **不缓存**，每次请求重新读库 → 后台「保存并启用」后**下一个请求即生效，无需重启**（测试 ⑰ 验证：改配置后同一进程的 Agent 立刻使用新主机）。
- 数据库密钥清空后**不会回落**到环境变量密钥（避免"点了清除却还在用旧密钥"的错觉）；只有 `ai_enabled` 为 false 时才整体回落环境变量。
- Agent 的工具注册表、白名单、轮次上限、SSE 事件结构均未改动。

---

## 四、API 安全说明

| 风险 | 处置 |
|---|---|
| 密钥回传前端 | 响应体只有 `has_key: bool`，代码中不存在返回明文的路径（测试 ③⑦⑧） |
| 密钥落库明文 | Fernet（AES-128-CBC + HMAC，认证加密），前缀 `v1:` 便于轮换（测试 ③④，库内实测无明文） |
| 主密钥缺失 | 拒绝保存密钥并返回 400 明确提示；界面显示警告条（测试 ②） |
| 主密钥与密文同库 | 主密钥只来自 `AI_CONFIG_ENCRYPTION_KEY` 环境变量，绝不入库 |
| 空输入误清密钥 | `api_key` 缺省/空串 = 保留；清除必须显式 `clear_key=true`（测试 ⑨⑩⑮⑯） |
| 日志/审计泄露 | 审计只记 `fields=...`、`kind/ok`，不记值；`_classify` 的错误信息只含 host（测试 ⑱） |
| SSE 泄露 | 错误事件只带 `kind/message`，不含 Authorization 内容 |
| 任意地址访问（SSRF） | URL 仅允许 http/https，**禁止 userinfo**（`user:pass@`），长度上限 300；允许内网地址（按需） |
| 前端直连模型 | 所有模型请求由 FastAPI 发出；测试接口也只接受配置、不接受任意 URL 下载 |
| 超时与响应体 | 连接/读取超时取配置（5–300s，默认 60）；响应体读取上限 512KB |
| 滥用 | 配置与测试接口全部 `require_admin` + 每管理员 40 次/分钟限流（测试 ①） |
| 配置变更留痕 | `ai-config-save` / `ai-config-reset` 审计事件，记录字段名与启用状态，不含值 |

---

## 五、测试结果

### 5.1 单元/存储层（`tests/test_ai_config.py`）—— 23/23 通过

覆盖：环境变量回退、无主密钥拒绝存密钥、密文入库、视图无密钥、空输入保留、显式清除、
URL 四类非法值、超时边界（4/30/301）、保存未启用不影响生效、启用后立即生效、
主密钥变更后降级不崩、重置回退、审计不含密钥。

### 5.2 API 层（`tests/test_ai_config_api.py`）—— 18/18 通过

覆盖：401 未登录、读取回退 env、URL 校验 400、保存成功且不回传密钥、来源切换 db、
连接/对话/FC 三类测试在"不可达"下均归类 `network`、错误路径给出 404 提示、
模型列表接口、空密钥保留、显式清除、**Agent 立即使用新配置**、reset 回退。

### 5.3 回归

- `tests/smoke_test.py`：**17/17 通过**
- 前端 `npm run build`：**成功**
- 工具面核对：`AGENT_ALLOW_WRITE=False`，暴露 5 个只读工具，无写工具

### 5.4 Mock 与真实模型的界限（必须分开看）

| 类别 | 内容 |
|---|---|
| **契约/错误路径测试（已做）** | 上述 44 项全部基于**真实 HTTP 请求**，但目标要么是"无人监听的端口"（网络失败），要么是本站自身（404）。验证的是**我们的行为**，不含任何"模型回答"。 |
| **真实模型测试（未做）** | 连接成功、对话返回、`tool_calls` 解析、`finish_reason` 正确性——**全部未验证**，因为没有任何推理服务器可连。 |

界面上的三项测试按钮**已经具备真实判定逻辑**（例如 FC 测试会检查 `finish_reason` 与 `tool_calls[0].function.name/arguments`，缺一即判失败），但"判定逻辑正确"与"某模型真的能通过"是两件事，后者需要真实服务器。

---

## 六、未完成事项与风险

1. **真实模型未验证**：需要一条 `AI_BASE_URL`（vLLM / SGLang / Ollama / 云服务均可）。给我地址后，可在 2 分钟内完成连接、对话、FC 三项真实验证。
2. **前端仅通过构建与接口验证，未在浏览器人工点检**（无模型时页面可用，但按钮返回的错误均属预期）。
3. **主密钥轮换会导致已保存密钥失效**：解密失败按"无密钥"处理（不崩、不报错），需重新填写。建议后续加"轮换脚本"。
4. **配置为整组覆盖**，无并发合并语义：两个管理员同时保存时后写覆盖前写（单管理员场景可接受）。
5. **测试接口可被管理员用作内网探测**：已限 http/https + 管理员 + 限流，但未做 IP 段白名单（需求明确"不能简单禁止私有 IP"）。
6. **`AI_TIMEOUT` 同时对连接与读取生效**（urllib 不支持分别设置）；对慢速生成场景可能需要更长超时。
7. **3002 仍运行旧代码**（14:37 启动），新页面在重启后才可见；重启会同时应用 v4.6 迁移。

---

## 七、验收路径（等真实服务器）

1. 打开 `/space/ai/config`
2. 填写 `http://<主机>:<端口>/v1`、模型名（可先点「获取模型列表」）
3. 「测试连接」→ 应显示发现 N 个模型
4. 「对话测试」→ 应返回实际回复片段
5. 「Function Calling 测试」→ 应显示 `finish_reason=tool_calls`、工具名与解析后的参数
6. 「保存并启用」→ 提示已启用
7. 切到「AI 对话」直接提问 → 无需重启即生效
