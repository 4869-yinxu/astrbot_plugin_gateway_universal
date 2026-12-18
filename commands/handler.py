"""
命令处理器

负责识别和处理用户命令
"""


class CommandHandler:
    """命令处理器"""

    def __init__(
        self,
        switch_commands: list[str],
        exit_commands: list[str],
    ):
        """初始化命令处理器

        Args:
            switch_commands: 切换到 OpenClaw 模式的命令列表
            exit_commands: 退出 OpenClaw 模式的命令列表
        """
        self.switch_commands = switch_commands
        self.exit_commands = exit_commands

    @staticmethod
    def _normalize_message(message: str) -> str:
        """折叠多余的前导斜杠（例如 AstrBot 唤醒前缀导致的 //clawd -> /clawd）"""
        msg = message.strip()
        if msg.startswith("//"):
            msg = "/" + msg.lstrip("/")
        return msg

    @staticmethod
    def _candidate_tokens(commands: list[str]) -> list[str]:
        """生成带 '/' 与去 '/' 的候选命令词，并按长度降序排列防止前缀误匹配（如 /clawd 抢匹配 /clawdbot）"""
        tokens: list[str] = []
        seen: set[str] = set()
        for raw in commands:
            if not isinstance(raw, str):
                continue
            cmd = raw.strip()
            if not cmd:
                continue
            base = cmd.lstrip("/")
            if not base:
                continue
            for variant in (f"/{base}", base):
                key = variant.lower()
                if key not in seen:
                    seen.add(key)
                    tokens.append(variant)
        tokens.sort(key=len, reverse=True)
        return tokens

    @staticmethod
    def _match_prefix_with_boundary(message: str, token: str) -> str | None:
        """若 message 以 token 开头且满足词边界（结尾或后跟空白字符），返回剩余参数文本；否则返回 None"""
        if not message.lower().startswith(token.lower()):
            return None
        rest = message[len(token) :]
        if rest and not rest[0].isspace():
            return None
        return rest.strip()

    def is_switch_command(self, message: str) -> bool:
        """检查是否为切换命令"""
        msg = self._normalize_message(message)
        for token in self._candidate_tokens(self.switch_commands):
            if self._match_prefix_with_boundary(msg, token) is not None:
                return True
        return False

    def is_exit_command(self, message: str) -> bool:
        """检查是否为退出命令（兼容 AstrBot 剥离前导 '/' 后的文本，如 '退出' / 'exit'）"""
        msg = self._normalize_message(message)
        for token in self._candidate_tokens(self.exit_commands):
            if self._match_prefix_with_boundary(msg, token) is not None:
                return True
        return False

    def is_help_command(self, message: str) -> bool:
        """检查是否为帮助命令"""
        return self._match_subcommand(message, ["help", "帮助"])

    def is_status_command(self, message: str) -> bool:
        """检查是否为状态命令"""
        return self._match_subcommand(message, ["status", "状态"])

    def is_config_command(self, message: str) -> bool:
        """检查是否为配置查看命令"""
        return self._match_subcommand(message, ["config", "配置"])

    def is_init_command(self, message: str) -> bool:
        """检查是否为初始化自检命令"""
        return self._match_subcommand(message, ["init", "check", "检查"])

    def _match_subcommand(self, message: str, keywords: list[str]) -> bool:
        """检查是否匹配子命令"""
        msg = self._normalize_message(message)
        keyword_set = {k.lower() for k in keywords}
        for token in self._candidate_tokens(self.switch_commands):
            rest = self._match_prefix_with_boundary(msg, token)
            if rest is not None and rest.lower() in keyword_set:
                return True
        return False

    def extract_message(self, message: str) -> str:
        """从消息中提取实际内容（去除命令前缀）"""
        msg = self._normalize_message(message)
        for token in self._candidate_tokens(self.switch_commands):
            rest = self._match_prefix_with_boundary(msg, token)
            if rest is not None:
                return rest
        return msg

    def is_session_command(self, message: str) -> bool:
        """检查是否为会话选择命令"""
        msg = self._normalize_message(message)
        for token in self._candidate_tokens(self.switch_commands):
            rest = self._match_prefix_with_boundary(msg, token)
            if rest is not None and self._match_prefix_with_boundary(rest, "session") is not None:
                return True
        return False

    def extract_session_name(self, message: str) -> str | None:
        """从消息中提取会话名称"""
        msg = self._normalize_message(message)
        for token in self._candidate_tokens(self.switch_commands):
            rest = self._match_prefix_with_boundary(msg, token)
            if rest is not None:
                session_arg = self._match_prefix_with_boundary(rest, "session")
                if session_arg is not None:
                    return session_arg or None
        return None

    def parse_command(self, message: str) -> tuple[str, str | None]:
        """解析命令

        Returns:
            (command_type, extracted_message)
            command_type: "switch", "exit", "help", "status", "config", "init", "session", "none"
            extracted_message: 提取的消息内容（对 switch/session 命令有效）
        """
        if self.is_help_command(message):
            return ("help", None)

        if self.is_status_command(message):
            return ("status", None)

        if self.is_config_command(message):
            return ("config", None)

        if self.is_init_command(message):
            return ("init", None)

        if self.is_exit_command(message):
            return ("exit", None)

        if self.is_session_command(message):
            session_name = self.extract_session_name(message)
            return ("session", session_name)

        if self.is_switch_command(message):
            extracted = self.extract_message(message)
            return ("switch", extracted if extracted else None)

        return ("none", None)

    @staticmethod
    def get_help_text() -> str:
        """获取帮助文本"""
        return """🤖 OpenClaw 桥接插件使用说明

📋 切换指令：
  /clawd <消息>  - 切换到 OpenClaw 模式并发送消息
  /管理 <消息>   - 同上（别名）

📋 状态与自检：
  /clawd status  - 查看当前模式、会话与连接配置
  /clawd config  - 查看当前生效配置（敏感信息脱敏）
  /clawd init    - 执行网关连通性与 /v1/responses 端点检查

📋 会话管理：
  /clawd session <名称> - 切换到指定会话
  /clawd session        - 查看当前会话

📋 退出指令：
  /退出 或 /返回 - 退出 OpenClaw 模式，返回 AstrBot

💡 使用示例：
  /clawd 帮我检查系统状态
  /clawd status
  /clawd init
  /clawd session work   - 切换到工作会话
  /clawd session home   - 切换到个人会话
  /退出

⚠️ 注意：
  - 仅管理员可使用此功能
  - 需在 OpenClaw 配置中开启 gateway.http.endpoints.responses.enabled: true
  - 不同会话的对话历史相互独立
  - 长时间任务可能需要等待"""
