# astrbot_plugin_gateway_universal

> **新架构推荐：Lumina（直接替代 AstrBot + 网关桥接多层链路）**
>
> 如果你在实际使用中觉得 `QQ (OneBot) -> AstrBot -> 桥接插件 -> OpenClaw / Hermes` 链路过长、配置繁琐或容易受 AstrBot 版本升级影响，推荐直接迁移到我新开源的一体化 QQ Agent 架构 **[Lumina](https://github.com/4869-yinxu/lumina)**：
> - 直接运行在 OneBot 11（[SnowLuma](https://github.com/4869-yinxu/SnowLuma)）之上，省去中间桥接转发层；
> - 原生 ReAct 多步工具调用循环，内置 198 个 OneBot 动作（按风险分级 + `bge-m3` 语义按需挂载），原生支持 MCP、Skills、插件扩展；
> - 自带多模型热切换与失败回退、Agent 定时任务、知识库长期记忆、人物画像与 Vue3 管理台，Docker Compose 一键启动。

AstrBot 通用网关桥接插件（推荐唯一入口）。

通过一个插件统一支持 **`openclaw`** 与 **`hermes`** 两种后端网关，避免同时维护/启用多个桥接插件。

> 💡 如果你只需要轻量独立的 OpenClaw 桥接插件，也可以切换到本仓库的 [`astrbot_plugin_clawdbot_bridge`](https://github.com/4869-yinxu/astrbot_plugin_gateway_universal/tree/astrbot_plugin_clawdbot_bridge) 分支。

---

## 1. 功能清单

- **管理员专属**：仅管理员会触发桥接逻辑
- **双后端支持**：`gateway_backend` 一键切换 `openclaw` 或 `hermes`
- **模式切换**：支持进入/退出网关模式（兼容 AstrBot 剥离前导 `/` 唤醒前缀）
- **会话隔离与共享**：按用户 + 群/私聊隔离会话，支持 `session <name>` 切换或与 OpenClaw WebUI 共享会话
- **工具执行与流式响应**：优先通过 `/v1/responses` SSE 流式传输完整工具结果，自动兼容回退 `/v1/chat/completions`
- **状态可视化与自检**：支持 `status` / `config` / `init`（一键检测连通性、`/v1/responses` 启用状态与 Token 认证）

---

## 2. 快速开始（OpenClaw 模式）

### 第一步：在 OpenClaw 中启用 `/v1/responses` HTTP 端点（必做！）

OpenClaw Gateway **默认禁用** `POST /v1/responses`（未开启时会返回 `404 Not Found` 或旧版 `405 Method Not Allowed`）。

编辑 `~/.openclaw/openclaw.json` 并重启 OpenClaw Gateway：

```json
{
  "gateway": {
    "auth": {
      "token": "your-openclaw-token"
    },
    "http": {
      "endpoints": {
        "responses": {
          "enabled": true
        }
      }
    }
  }
}
```

### 第二步：配置本插件

在 AstrBot WebUI 插件配置或 `AstrBot/data/config/astrbot_plugin_gateway_universal_config.json` 中设置：

```json
{
  "gateway_backend": "openclaw",
  "clawdbot_gateway_url": "http://host.docker.internal:18789",
  "clawdbot_agent_id": "main",
  "gateway_auth_token": "your-openclaw-token",
  "switch_commands": ["/gateway", "/clawd", "/管理"],
  "exit_commands": ["/exit", "/退出", "/返回"],
  "timeout": 300
}
```

> 说明：OpenClaw 默认智能体 ID 为 `main`。如果你在 `openclaw.json` 的 `agents.list` 中自定义了其他 `id`，请将 `clawdbot_agent_id` 填写为对应的 Agent ID。

---

## 3. 快速开始（Hermes 模式）

```json
{
  "gateway_backend": "hermes",
  "hermes_gateway_url": "http://host.docker.internal:8642",
  "hermes_agent_id": "clawdbotbot",
  "hermes_gateway_auth_token": "YOUR_API_SERVER_KEY",
  "gateway_model_template": "hermes:{agent_id}",
  "admin_qq_ids": ["2337302325"]
}
```

---

## 4. 两层密钥说明（Hermes / OpenClaw）

链路为：`AstrBot -> Gateway (OpenClaw / Hermes) -> 上游模型 Provider`

1. **网关访问密钥**（AstrBot -> Gateway）
   - OpenClaw 模式：`gateway_auth_token`（对应 `openclaw.json` 的 `gateway.auth.token`）
   - Hermes 模式：`hermes_gateway_auth_token`（对应 Hermes 的 `API_SERVER_KEY`）
2. **上游模型密钥**（Gateway -> OpenAI / 智谱 / 阿里云等）
   - 配置在 OpenClaw 或 Hermes 侧，不应填到 AstrBot 插件的网关 Token 中。

---

## 5. 常用命令

默认命令（可在 `switch_commands` / `exit_commands` 自定义）：

- 进入模式：`/gateway` 或 `/clawd` 或 `/管理`（可附带消息，如 `/clawd 帮我检查系统状态`）
- 退出模式：`/exit`、`/退出`、`/返回`
- 帮助：`/gateway help`（或 `/clawd help`）
- 状态：`/gateway status`
- 配置回显：`/gateway config`
- 初始化自检：`/gateway init`
- 会话切换：`/gateway session work`

---

## 6. L1 统一配置（可选）

如使用 `data/config/gateway_bridges.json`：

- `unified_gateway_config_path`: L1 文件绝对路径（可留空走默认）
- `gateway_profile_id` / `active_gateway_profile`: 显式选择 profile

profile 选择优先级：

1. L2: `gateway_profile_id` / `active_gateway_profile`
2. L1: `active_profile_by_plugin["gateway_universal"]`
3. L1: `default_profile`

---

## 7. 常见问题排查

### 7.1 `404` / `405 Method Not Allowed` / 未启用 HTTP API 端点
- OpenClaw 默认未开启 `/v1/responses`，请确认 `~/.openclaw/openclaw.json` 已配置 `gateway.http.endpoints.responses.enabled: true` 并已重启 OpenClaw Gateway。
- 运行 `/gateway init`（或 `/clawd init`）可直接检测 `/v1/responses` 端点与 Token 状态。

### 7.2 `401 Unauthorized` / `invalid_api_key`
- 检查 `gateway_auth_token` / `hermes_gateway_auth_token` 是否与网关配置的认证密钥一致。

### 7.3 Docker 容器无法连接宿主机 Gateway
- macOS / Windows Docker Desktop 使用 `http://host.docker.internal:18789`。
- Linux Docker 容器需添加 `--add-host=host.docker.internal:host-gateway`，且宿主机网关不能仅绑定 `127.0.0.1`（需绑定网桥 IP 或 `0.0.0.0` 并开启认证 Token）。

### 7.4 多桥接插件冲突
- 建议只启用 `gateway_universal`；插件加载时会自动停用同进程的旧版 `hermes_bridge` / `clawdbot_bridge` 重复监听器以防冲突。
