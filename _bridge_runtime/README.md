# AstrBot OpenClaw Bridge 插件 (`astrbot_plugin_clawdbot_bridge`)

> **新架构推荐：Lumina（直接替代 AstrBot + OpenClaw 桥接方案）**
>
> 如果你觉得 `OneBot -> AstrBot -> Bridge 插件 -> OpenClaw` 链路太长、双端配置麻烦或经常遇到版本兼容问题，推荐直接切换到我新做的一体化 QQ 智能体架构 **[Lumina](https://github.com/4869-yinxu/lumina)**：
> - 直接接入 OneBot 11（[SnowLuma](https://github.com/4869-yinxu/SnowLuma)），不再需要 AstrBot + 外部 Gateway 双层套娃；
> - 原生 ReAct 多步函数调用 Agent，内置 198 个 OneBot 动作（支持权限分级与语义按需检索挂载），原生支持 MCP、Skills、Plugins；
> - 自带多模型供应商回退、定时任务、长期记忆知识库、用户画像和 Vue3 Web 管理台，Docker Compose 开箱即用。

AstrBot 与 OpenClaw 的桥接插件，允许管理员通过 QQ 消息直接与 OpenClaw AI Agent 交互，执行系统管理、文档生成等任务。

> 💡 **分支说明**：本分支为 OpenClaw 独立桥接插件（`astrbot_plugin_clawdbot_bridge`）。如需同时支持 `hermes` 与 `openclaw` 双后端及 L1 统一网关配置，也可使用默认 `master` 分支的 `astrbot_plugin_gateway_universal`（将 `gateway_backend` 设为 `"openclaw"`）。

## 功能特性

- 🔐 **管理员专属**：仅管理员可使用，确保安全
- 🔄 **模式切换**：通过指令在 AstrBot 和 OpenClaw 模式间切换（兼容 AstrBot 剥离 `/` 唤醒前缀）
- 💬 **会话隔离**：每个用户在每个群组/私聊都有独立会话，亦支持与 OpenClaw WebUI 共享会话
- 🛠️ **工具执行**：支持 OpenClaw 的工具调用（如执行系统命令）
- 📡 **流式响应**：优先使用 OpenResponses `/v1/responses` SSE 流式传输，并自动兼容回退 `/v1/chat/completions`
- 📊 **状态可视化**：支持命令查看当前模式、会话与关键配置
- 🧪 **初始化自检**：`/clawd init` 一键检测 Gateway 连通性、`/v1/responses` 端点启用状态与 Token 认证状态

## 前置要求（必看：启用 OpenClaw HTTP 端点）

OpenClaw Gateway **默认关闭** HTTP `/v1/responses` 端点（未开启时请求会返回 `404 Not Found` 或旧版 `405 Method Not Allowed`）。

使用本插件前，请在 OpenClaw 配置文件 `~/.openclaw/openclaw.json` 中开启 `gateway.http.endpoints.responses.enabled` 并重启 OpenClaw Gateway：

```json
{
  "gateway": {
    "auth": {
      "token": "your-token-here"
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

- **Agent ID**：OpenClaw 默认智能体 ID 为 `main`（本插件默认已设为 `main`）。如果你在 `openclaw.json` 的 `agents.list` 中自定义了其他 `id`，请将 `clawdbot_agent_id` 改为对应 ID。
- **Docker 网络注意**：
  - macOS / Windows Docker Desktop：容器内可通过 `http://host.docker.internal:18789` 访问宿主机。
  - Linux Docker：需确保容器添加 `--add-host=host.docker.internal:host-gateway`（或使用宿主机网桥 IP），且 OpenClaw Gateway 监听地址不能仅绑定 `127.0.0.1`（可在 `openclaw.json` 配置 `gateway.bind: "lan"` 或绑定网桥 IP，并务必开启 `gateway.auth.token`）。

## 安装

```bash
git clone -b astrbot_plugin_clawdbot_bridge https://github.com/4869-yinxu/astrbot_plugin_gateway_universal.git astrbot_plugin_clawdbot_bridge
```

将 `astrbot_plugin_clawdbot_bridge` 目录放入 AstrBot 的 `data/plugins/` 目录下，重启 AstrBot 或在管理面板重载插件即可。

## 配置

### 配置项说明

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `clawdbot_gateway_url` | string | `http://host.docker.internal:18789` | OpenClaw Gateway 地址 |
| `clawdbot_agent_id` | string | `main` | OpenClaw Agent ID（默认 `main`） |
| `gateway_auth_token` | string | `""` | Gateway 认证 Token（对应 `gateway.auth.token`） |
| `switch_commands` | list | `["/clawd", "/管理", "/clawdbot"]` | 切换到 OpenClaw 模式的命令 |
| `exit_commands` | list | `["/exit", "/退出", "/返回"]` | 退出 OpenClaw 模式的命令 |
| `passthrough_commands` | list | `[]` | 在 OpenClaw 模式下仍放行给其他插件处理的命令 |
| `timeout` | int | `300` | API 请求超时时间（秒） |
| `default_session` | string | `main` | 默认会话名称 |
| `share_with_webui` | bool | `false` | 是否与 OpenClaw WebUI 共享会话 |
| `study_groups` | list | `[]` | 学习群群号列表（群内触发时改为私信 `admin_qq_id`） |
| `admin_qq_id` | string | `""` | 接收学习群响应私信的管理员 QQ |

### 配置示例

```json
{
  "clawdbot_gateway_url": "http://host.docker.internal:18789",
  "clawdbot_agent_id": "main",
  "gateway_auth_token": "your-token-here",
  "switch_commands": ["/clawd", "/管理", "/clawdbot"],
  "exit_commands": ["/exit", "/退出", "/返回"],
  "timeout": 300,
  "default_session": "main",
  "share_with_webui": true
}
```

## 使用方法

### 切换到 OpenClaw 模式

```
/clawd 帮我检查系统状态
```

或先切换模式，再连续发送消息：

```
/clawd
```

### 状态与初始化自检

```
/clawd status
/clawd config
/clawd init
```

### 会话管理

```
/clawd session work
/clawd session
```

### 退出 OpenClaw 模式

```
/退出
```

## 常见问题

### 1. 报错 `404` / `405 Method Not Allowed` / 未启用 HTTP API 端点
- 原因：OpenClaw 默认禁用 `POST /v1/responses`。
- 解决：在 `~/.openclaw/openclaw.json` 中设置 `gateway.http.endpoints.responses.enabled: true`（或启用 `chatCompletions.enabled: true`）并重启 OpenClaw Gateway，随后运行 `/clawd init` 验证。

### 2. 报错 `401 Unauthorized` / 认证失败
- 检查插件 `gateway_auth_token` 是否与 `~/.openclaw/openclaw.json` 中的 `gateway.auth.token`（或环境变量 `OPENCLAW_GATEWAY_TOKEN`）一致。

### 3. 响应不完整或超时
- 如果 Agent 需要执行耗时工具，建议将 `timeout` 保持在 `300` 秒或更高。

## 许可证

MIT License
