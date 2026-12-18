#!/usr/bin/env python3
"""
AstrBot ↔ OpenClaw 桥接插件

允许管理员通过 QQ 消息与 OpenClaw AI Agent 交互
"""

import sys

from astrbot.api import logger
from astrbot.api.all import *
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Plain
from astrbot.api.star import Context, Star, register

try:
    from astrbot.core.message.message_event_result import MessageChain
    from astrbot.core.platform.message_session import MessageSession
    from astrbot.core.platform.message_type import MessageType
except ImportError:  # pragma: no cover
    MessageChain = None
    MessageSession = None
    MessageType = None

from .commands import CommandHandler
from .gateway import OpenClawClient
from .session import SessionManager

# 默认配置
DEFAULT_GATEWAY_URL = "http://host.docker.internal:18789"
DEFAULT_AGENT_ID = "main"
DEFAULT_TIMEOUT = 300
DEFAULT_SWITCH_COMMANDS = ["/clawd", "/管理", "/clawdbot"]
DEFAULT_EXIT_COMMANDS = ["/exit", "/退出", "/返回"]
DEFAULT_SESSION = "main"


@register(
    "clawdbot_bridge",
    "4869-yinxu",
    "AstrBot 与 OpenClaw 桥接插件，允许管理员通过 QQ 与 OpenClaw AI Agent 交互",
    "1.5.0",
)
class ClawdbotBridge(Star):
    """AstrBot ↔ OpenClaw 桥接插件"""

    def __init__(self, context: Context, config: dict = None):
        super().__init__(context, config)
        self.config = config or {}

        # 读取配置
        gateway_url = self._get_config("clawdbot_gateway_url", DEFAULT_GATEWAY_URL)
        agent_id = self._get_config("clawdbot_agent_id", DEFAULT_AGENT_ID)
        auth_token = self._get_config("gateway_auth_token", "")
        timeout = self._get_config("timeout", DEFAULT_TIMEOUT)
        switch_commands = self._get_config("switch_commands", DEFAULT_SWITCH_COMMANDS)
        exit_commands = self._get_config("exit_commands", DEFAULT_EXIT_COMMANDS)
        self.passthrough_commands = set(
            str(x).strip().lstrip("/")
            for x in (self._get_config("passthrough_commands", []) or [])
            if str(x).strip()
        )
        self.default_session = self._get_config("default_session", DEFAULT_SESSION)
        self.share_with_webui = self._get_config("share_with_webui", False)
        self.gateway_url = gateway_url
        self.timeout = timeout
        self.gateway_auth_token = auth_token
        self.agent_id = agent_id
        self.study_groups = [
            str(g) for g in (self._get_config("study_groups", []) or [])
        ]
        self.admin_qq_id = str(self._get_config("admin_qq_id", "") or "")

        # 初始化组件
        self.client = OpenClawClient(
            gateway_url=gateway_url,
            agent_id=agent_id,
            auth_token=auth_token,
            timeout=timeout,
        )
        self.session_manager = SessionManager()
        self.command_handler = CommandHandler(
            switch_commands=switch_commands,
            exit_commands=exit_commands,
        )

        logger.info(
            f"[clawdbot_bridge] 插件初始化完成 - Gateway: {gateway_url}, Agent: {agent_id}, "
            f"默认会话: {self.default_session}, 共享WebUI: {self.share_with_webui}, "
            f"学习群: {self.study_groups}, 管理员: {self.admin_qq_id}"
        )

    def _get_config(self, key: str, default):
        """获取配置值"""
        if isinstance(self.config, dict):
            return self.config.get(key, default)
        return getattr(self.config, key, default)

    @staticmethod
    def _get_event_message_type(event: AstrMessageEvent):
        """兼容 AstrBot v4+ (event.get_message_type()) 与旧版 (event.message_type)"""
        getter = getattr(event, "get_message_type", None)
        if callable(getter):
            try:
                return getter()
            except Exception:
                pass
        return getattr(event, "message_type", None)

    @staticmethod
    def _get_event_group_id(event: AstrMessageEvent) -> str:
        """兼容 AstrBot v4+ (event.get_group_id()) 与旧版 (event.group_id)"""
        getter = getattr(event, "get_group_id", None)
        if callable(getter):
            try:
                gid = getter()
                if gid:
                    return str(gid)
            except Exception:
                pass
        raw_gid = getattr(event, "group_id", "")
        return str(raw_gid) if raw_gid else ""

    def _is_group_event(self, event: AstrMessageEvent) -> bool:
        """判断事件是否为群聊消息"""
        msg_type = self._get_event_message_type(event)
        if msg_type is not None:
            if msg_type == EventMessageType.GROUP_MESSAGE:
                return True
            if getattr(msg_type, "value", None) == getattr(
                EventMessageType.GROUP_MESSAGE, "value", "GroupMessage"
            ):
                return True
            return False
        return bool(self._get_event_group_id(event))

    @staticmethod
    def _mask_secret(secret: str) -> str:
        """脱敏敏感信息"""
        if not secret:
            return "(empty)"
        if len(secret) <= 8:
            return "*" * len(secret)
        return f"{secret[:4]}...{secret[-4:]}"

    def _build_status_text(
        self, event: AstrMessageEvent, session_id: str, is_in_clawdbot: bool
    ) -> str:
        """构建状态信息文本"""
        session_name = (
            self.session_manager.get_session_name(session_id) or self.default_session
        )
        session_key = self.session_manager.get_session_key(session_id)
        message_type = "群聊" if self._is_group_event(event) else "私聊"
        mode_text = "OpenClaw" if is_in_clawdbot else "AstrBot"
        shared_text = "是" if self.share_with_webui else "否"
        session_key_preview = self._mask_secret(session_key or "")

        return (
            "📊 Bridge 状态\n"
            f"- 当前模式: {mode_text}\n"
            f"- 会话名称: {session_name}\n"
            f"- 会话标识: {session_key_preview}\n"
            f"- 场景类型: {message_type}\n"
            f"- Agent: {self.agent_id}\n"
            f"- Gateway: {self.gateway_url}\n"
            f"- 共享 WebUI: {shared_text}"
        )

    def _build_config_text(self) -> str:
        """构建配置回显文本"""
        switch_commands = self._get_config("switch_commands", DEFAULT_SWITCH_COMMANDS)
        exit_commands = self._get_config("exit_commands", DEFAULT_EXIT_COMMANDS)

        return (
            "⚙️ Bridge 配置（已脱敏）\n"
            f"- clawdbot_gateway_url: {self.gateway_url}\n"
            f"- clawdbot_agent_id: {self.agent_id}\n"
            f"- gateway_auth_token: {self._mask_secret(self.gateway_auth_token)}\n"
            f"- timeout: {self.timeout}s\n"
            f"- default_session: {self.default_session}\n"
            f"- share_with_webui: {self.share_with_webui}\n"
            f"- switch_commands: {switch_commands}\n"
            f"- exit_commands: {exit_commands}"
        )

    async def _build_init_check_text(
        self, session_id: str, is_in_clawdbot: bool
    ) -> str:
        """执行初始化检查并构建结果文本"""
        checks = []

        checks.append(
            (
                "Gateway URL 配置",
                bool(
                    self.gateway_url
                    and self.gateway_url.startswith(("http://", "https://"))
                ),
            )
        )
        checks.append(("Agent ID 配置", bool(self.agent_id)))

        probe_result = await self.client.probe_gateway(
            timeout=min(int(self.timeout), 10)
        )
        checks.append(("Gateway 可达性", probe_result.get("ok", False)))

        api_ready = probe_result.get("responses_api_ready")
        if api_ready is not None:
            checks.append(("/v1/responses 端点已启用", bool(api_ready)))
        auth_ok = probe_result.get("auth_ok")
        if auth_ok is not None:
            checks.append(("Gateway Token 认证有效", bool(auth_ok)))

        current_session = (
            self.session_manager.get_session_name(session_id) or self.default_session
        )
        checks.append(("当前会话可用", bool(current_session)))

        passed_count = sum(1 for _, passed in checks if passed)
        total_count = len(checks)
        summary = "✅ 通过" if passed_count == total_count else "⚠️ 部分异常"
        mode_text = "OpenClaw" if is_in_clawdbot else "AstrBot"
        latency = probe_result.get("latency_ms")
        latency_text = f"{latency}ms" if latency is not None else "N/A"
        status_text = (
            probe_result.get("status")
            if probe_result.get("status") is not None
            else "N/A"
        )
        api_status_text = (
            probe_result.get("responses_status")
            if probe_result.get("responses_status") is not None
            else "N/A"
        )
        error_text = probe_result.get("error") or "(none)"

        detail_lines = "\n".join(
            [f"- {'✅' if passed else '❌'} {name}" for name, passed in checks]
        )

        return (
            f"🧪 Bridge 初始化检查：{summary}（{passed_count}/{total_count}）\n"
            f"{detail_lines}\n"
            f"- 当前模式: {mode_text}\n"
            f"- 当前会话: {current_session}\n"
            f"- Gateway 探测: status={status_text}, /v1/responses={api_status_text}, latency={latency_text}\n"
            f"- 错误信息: {error_text}"
        )

    def _is_admin(self, event: AstrMessageEvent) -> bool:
        """检查用户是否为管理员"""
        sender_id = str(event.get_sender_id())
        admins = [str(x) for x in (self.context.get_config().get("admins_id", []) or [])]
        is_admin = (
            sender_id in admins
            or "astrbot" in admins
            or (bool(self.admin_qq_id) and sender_id == self.admin_qq_id)
        )
        logger.debug(
            f"[clawdbot_bridge] 管理员检查: sender_id={sender_id}, admins={admins}, is_admin={is_admin}"
        )
        return is_admin

    def _is_study_group(self, event: AstrMessageEvent) -> bool:
        """检查是否为学习群"""
        if not self._is_group_event(event):
            return False
        group_id = self._get_event_group_id(event)
        is_study = bool(group_id) and group_id in self.study_groups
        logger.debug(
            f"[clawdbot_bridge] 学习群检查: group_id={group_id}, is_study={is_study}"
        )
        return is_study

    def _is_passthrough_command(self, message: str) -> bool:
        """检查是否为配置的透传命令（放行给其他插件处理）"""
        if not self.passthrough_commands or not message:
            return False
        first_token = message.strip().split()[0].lstrip("/")
        return first_token in self.passthrough_commands

    def _stop_event(self, event: AstrMessageEvent) -> None:
        """停止事件传播并禁止 LLM 调用"""
        event.stop_event()
        event.should_call_llm(True)
        event.call_llm = True
        event.set_extra("skip_llm_hooks", True)
        event._has_send_oper = True

    async def _send_private_admin_message(
        self, event: AstrMessageEvent, admin_message: str
    ) -> None:
        """兼容 AstrBot v4+ MessageSession 与旧版 send_message 的管理员私信发送"""
        if MessageSession is not None and MessageChain is not None and MessageType is not None:
            platform_id_getter = getattr(event, "get_platform_id", None)
            platform_id = (
                platform_id_getter()
                if callable(platform_id_getter)
                else event.get_platform_name()
            )
            session = MessageSession(
                platform_name=platform_id,
                message_type=MessageType.FRIEND_MESSAGE,
                session_id=str(self.admin_qq_id),
            )
            await self.context.send_message(
                session=session,
                message_chain=MessageChain([Plain(admin_message)]),
            )
            return

        await self.context.send_message(
            target_id=self.admin_qq_id,
            message=[Plain(admin_message)],
            message_type=EventMessageType.FRIEND_MESSAGE,
        )

    async def _send_response(
        self, event: AstrMessageEvent, response_text: str, is_study_group: bool
    ):
        """发送响应：如果在学习群则私信管理员，否则正常回复"""
        if is_study_group and self.admin_qq_id:
            logger.info(f"[clawdbot_bridge] 学习群响应，私信管理员 {self.admin_qq_id}")
            group_id = self._get_event_group_id(event) or "未知"
            sender_id = event.get_sender_id()
            message = event.message_str.strip()

            admin_message = (
                f"[学习群 OpenClaw]\n群号: {group_id}\n发送者: {sender_id}\n"
                f"原消息: {message[:100]}\n\n{response_text}"
            )
            try:
                await self._send_private_admin_message(event, admin_message)
            except Exception as e:
                logger.error(f"[clawdbot_bridge] 发送私信失败: {e}")
        else:
            result = event.plain_result(response_text)
            event.set_result(result)
            yield result

    @filter.event_message_type(EventMessageType.ALL, priority=sys.maxsize)
    async def handle_message(self, event: AstrMessageEvent, *args, **kwargs):
        """处理所有消息"""
        raw_message = (event.message_str or "").strip()
        logger.debug(
            f"[clawdbot_bridge] 收到事件: '{raw_message[:100]}' from sender_id={event.get_sender_id()}"
        )

        # 非文本事件（如表情包、图片、戳一戳等空 message_str）不拦截，避免报错“❌ 消息不能为空”
        if not raw_message:
            return

        # 检查管理员权限
        if not self._is_admin(event):
            return

        message = raw_message
        session_id = self.session_manager.get_session_id(event)
        is_in_clawdbot = self.session_manager.is_in_clawdbot_mode(session_id)

        # 解析命令
        cmd_type, extracted_msg = self.command_handler.parse_command(message)

        # 判断是否需要拦截
        should_intercept = (
            cmd_type != "none"
            or is_in_clawdbot
            or self.command_handler.is_help_command(message)
        )

        if cmd_type == "none" and self._is_passthrough_command(message):
            should_intercept = False

        if not should_intercept:
            return

        # 停止事件传播
        self._stop_event(event)

        # 检查是否在学习群
        is_study_group = self._is_study_group(event)

        logger.info(
            f"[clawdbot_bridge] 处理消息: {message[:50]} (命令: {cmd_type}, 模式: {'OpenClaw' if is_in_clawdbot else 'AstrBot'}, 学习群: {is_study_group})"
        )

        # 处理帮助命令
        if cmd_type == "help":
            async for resp in self._send_response(
                event, CommandHandler.get_help_text(), is_study_group
            ):
                yield resp
            return

        # 处理状态命令
        if cmd_type == "status":
            response_text = self._build_status_text(event, session_id, is_in_clawdbot)
            async for resp in self._send_response(event, response_text, is_study_group):
                yield resp
            return

        # 处理配置查看命令
        if cmd_type == "config":
            response_text = self._build_config_text()
            async for resp in self._send_response(event, response_text, is_study_group):
                yield resp
            return

        # 处理初始化检查命令
        if cmd_type == "init":
            if not is_study_group:
                yield event.plain_result("🔍 正在执行 Bridge 初始化检查...")
            response_text = await self._build_init_check_text(
                session_id, is_in_clawdbot
            )
            async for resp in self._send_response(event, response_text, is_study_group):
                yield resp
            return

        # 处理退出命令
        if cmd_type == "exit":
            self.session_manager.exit_clawdbot_mode(session_id)
            async for resp in self._send_response(
                event,
                "✅ 已退出 OpenClaw 模式，返回 AstrBot 正常对话。",
                is_study_group,
            ):
                yield resp
            return

        # 处理切换命令
        if cmd_type == "switch":
            if self.share_with_webui:
                session_key = self.session_manager.get_shared_session_key(
                    self.agent_id, self.default_session
                )
            else:
                session_key = self.session_manager.get_gateway_session_key(
                    event, self.default_session
                )

            self.session_manager.enter_clawdbot_mode(
                session_id, session_key, self.default_session
            )

            if not extracted_msg:
                mode_hint = "（与 WebUI 共享）" if self.share_with_webui else ""
                response_text = f"💡 已切换到 OpenClaw 模式{mode_hint}（会话: {self.default_session}）。发送消息即可与 OpenClaw 对话，使用 /退出 返回。"
                async for resp in self._send_response(
                    event, response_text, is_study_group
                ):
                    yield resp
                return

            if not is_study_group:
                yield event.plain_result("🔄 正在连接 OpenClaw...")

            response = await self.client.send_message(extracted_msg, session_key)
            async for resp in self._send_response(
                event, response or "✅ OpenClaw 已处理，但未返回消息。", is_study_group
            ):
                yield resp
            return

        # 处理会话切换命令
        if cmd_type == "session":
            if not extracted_msg:
                current_session = self.session_manager.get_session_name(session_id)
                response_text = f"📌 当前会话: {current_session or 'default'}"
                async for resp in self._send_response(
                    event, response_text, is_study_group
                ):
                    yield resp
                return

            if is_in_clawdbot:
                success = self.session_manager.set_session_name(
                    session_id,
                    extracted_msg,
                    event,
                    self.agent_id,
                    self.share_with_webui,
                )
                response_text = (
                    f"✅ 已切换到会话: {extracted_msg}"
                    if success
                    else "❌ 切换会话失败"
                )
                async for resp in self._send_response(
                    event, response_text, is_study_group
                ):
                    yield resp
            else:
                if self.share_with_webui:
                    session_key = self.session_manager.get_shared_session_key(
                        self.agent_id, extracted_msg
                    )
                else:
                    session_key = self.session_manager.get_gateway_session_key(
                        event, extracted_msg
                    )

                self.session_manager.enter_clawdbot_mode(
                    session_id, session_key, extracted_msg
                )
                response_text = f"✅ 已进入 OpenClaw 模式，会话: {extracted_msg}"
                async for resp in self._send_response(
                    event, response_text, is_study_group
                ):
                    yield resp
            return

        # 在 OpenClaw 模式下转发消息
        if is_in_clawdbot:
            session_key = self.session_manager.get_session_key(session_id)
            if session_key:
                response = await self.client.send_message(message, session_key)
                async for resp in self._send_response(
                    event,
                    response or "✅ OpenClaw 已处理，但未返回消息。",
                    is_study_group,
                ):
                    yield resp
                return

    async def terminate(self):
        """插件终止时清理资源"""
        count = self.session_manager.clear_all()
        logger.info(f"[clawdbot_bridge] 插件已终止，已清理 {count} 个会话")
