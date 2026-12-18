"""Test fixtures providing an accurate AstrBot v4.23+ runtime stub when astrbot is not installed."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import logging
from pathlib import Path
import sys
import tempfile
import types
from typing import Any

_TMP_DATA_DIR = tempfile.mkdtemp(prefix="astrbot_test_data_")


def _install_astrbot_stubs() -> None:
    if "astrbot" in sys.modules:
        return

    class EventMessageType(Enum):
        ALL = "all"
        GROUP_MESSAGE = "GroupMessage"
        FRIEND_MESSAGE = "FriendMessage"
        OTHER_MESSAGE = "OtherMessage"

    @dataclass
    class Plain:
        text: str

    @dataclass
    class MessageChain:
        chain: list[Any] = field(default_factory=list)

    @dataclass
    class MessageSession:
        platform_name: str
        message_type: EventMessageType
        session_id: str

    class Star:
        def __init__(self, context: Any, config: dict | None = None):
            self.context = context
            self.config = config or {}

    def register(*_args, **_kwargs):
        def _decorator(cls):
            return cls

        return _decorator

    class _Filter:
        @staticmethod
        def event_message_type(*_args, **_kwargs):
            def _decorator(fn):
                return fn

            return _decorator

    class AstrMessageEvent:
        """Accurate AstrBot v4.19+/v4.23+ event model: NO .message_type or .group_id attribute!"""

        def __init__(
            self,
            message_str: str = "",
            sender_id: str = "10001",
            group_id: str = "",
            platform_name: str = "aiocqhttp",
            platform_id: str = "qq_default",
            msg_type: EventMessageType | None = None,
        ):
            self.message_str = message_str
            self._sender_id = sender_id
            self._group_id = group_id
            self._platform_name = platform_name
            self._platform_id = platform_id
            self._msg_type = msg_type or (
                EventMessageType.GROUP_MESSAGE
                if group_id
                else EventMessageType.FRIEND_MESSAGE
            )
            self.session_id = (
                f"{platform_name}_{sender_id}_{group_id}"
                if group_id
                else f"{platform_name}_{sender_id}"
            )
            self._stopped = False
            self.call_llm = False
            self._extras: dict[str, Any] = {}
            self._result: Any = None
            self.message_obj = types.SimpleNamespace(
                type=self._msg_type,
                group_id=group_id,
                sender=types.SimpleNamespace(user_id=sender_id, nickname="admin"),
                message=[Plain(message_str)] if message_str else [],
                raw_message={"user_id": sender_id},
            )

        def get_message_type(self) -> EventMessageType:
            return self._msg_type

        def get_group_id(self) -> str:
            return self._group_id

        def get_sender_id(self) -> str:
            return self._sender_id

        def get_platform_name(self) -> str:
            return self._platform_name

        def get_platform_id(self) -> str:
            return self._platform_id

        def stop_event(self) -> None:
            self._stopped = True

        def should_call_llm(self, val: bool) -> None:
            self.call_llm = val

        def set_extra(self, key: str, val: Any) -> None:
            self._extras[key] = val

        def plain_result(self, text: str) -> MessageChain:
            return MessageChain([Plain(text)])

        def set_result(self, result: Any) -> None:
            self._result = result

    class Context:
        def __init__(self, admins_id: list[str] | None = None):
            self._cfg = {"admins_id": admins_id if admins_id is not None else ["10001"]}
            self.sent_messages: list[tuple[Any, Any]] = []

        def get_config(self) -> dict[str, Any]:
            return self._cfg

        async def send_message(
            self, session: MessageSession | str, message_chain: MessageChain
        ) -> bool:
            self.sent_messages.append((session, message_chain))
            return True

    astrbot_mod = types.ModuleType("astrbot")
    api_mod = types.ModuleType("astrbot.api")
    api_mod.logger = logging.getLogger("astrbot.test")

    all_mod = types.ModuleType("astrbot.api.all")
    all_mod.EventMessageType = EventMessageType

    event_mod = types.ModuleType("astrbot.api.event")
    event_mod.AstrMessageEvent = AstrMessageEvent
    event_mod.EventMessageType = EventMessageType
    event_mod.filter = _Filter()

    comp_mod = types.ModuleType("astrbot.api.message_components")
    comp_mod.Plain = Plain

    star_mod = types.ModuleType("astrbot.api.star")
    star_mod.Context = Context
    star_mod.Star = Star
    star_mod.register = register
    astrbot_mod.api = api_mod
    api_mod.star = star_mod

    core_mod = types.ModuleType("astrbot.core")
    msg_mod = types.ModuleType("astrbot.core.message")
    mer_mod = types.ModuleType("astrbot.core.message.message_event_result")
    mer_mod.MessageChain = MessageChain

    plat_mod = types.ModuleType("astrbot.core.platform")
    ms_mod = types.ModuleType("astrbot.core.platform.message_session")
    ms_mod.MessageSession = MessageSession
    ms_mod.MessageSesion = MessageSession
    mt_mod = types.ModuleType("astrbot.core.platform.message_type")
    mt_mod.MessageType = EventMessageType

    core_star_mod = types.ModuleType("astrbot.core.star")
    sh_mod = types.ModuleType("astrbot.core.star.star_handler")
    sh_mod.star_handlers_registry = []

    utils_mod = types.ModuleType("astrbot.core.utils")
    ap_mod = types.ModuleType("astrbot.core.utils.astrbot_path")
    ap_mod.get_astrbot_data_path = lambda: _TMP_DATA_DIR

    sys.modules["astrbot"] = astrbot_mod
    sys.modules["astrbot.api"] = api_mod
    sys.modules["astrbot.api.all"] = all_mod
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.message_components"] = comp_mod
    sys.modules["astrbot.api.star"] = star_mod
    sys.modules["astrbot.core"] = core_mod
    sys.modules["astrbot.core.message"] = msg_mod
    sys.modules["astrbot.core.message.message_event_result"] = mer_mod
    sys.modules["astrbot.core.platform"] = plat_mod
    sys.modules["astrbot.core.platform.message_session"] = ms_mod
    sys.modules["astrbot.core.platform.message_type"] = mt_mod
    sys.modules["astrbot.core.star"] = core_star_mod
    sys.modules["astrbot.core.star.star_handler"] = sh_mod
    sys.modules["astrbot.core.utils"] = utils_mod
    sys.modules["astrbot.core.utils.astrbot_path"] = ap_mod


_install_astrbot_stubs()
