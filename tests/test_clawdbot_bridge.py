"""Regression tests for GitHub Issues #1, #2, #3 on astrbot_plugin_clawdbot_bridge."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import sys

from aiohttp import web
import pytest

from astrbot.api.event import AstrMessageEvent
from astrbot.api.star import Context

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_plugin_package():
    pkg_name = "astrbot_plugin_clawdbot_bridge_under_test"
    if pkg_name in sys.modules:
        return sys.modules[pkg_name]
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        REPO_ROOT / "main.py",
        submodule_search_locations=[str(REPO_ROOT)],
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = mod
    spec.loader.exec_module(mod)
    return mod


async def _collect_replies(bridge, event: AstrMessageEvent) -> list[str]:
    texts: list[str] = []
    async for res in bridge.handle_message(event):
        for comp in getattr(res, "chain", []):
            if hasattr(comp, "text"):
                texts.append(comp.text)
    return texts


def test_default_agent_id_is_openclaw_standard_main():
    """Issue #3: OpenClaw default agent ID should be 'main', not author-private 'clawdbotbot'."""
    mod = _load_plugin_package()
    schema = json.loads((REPO_ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    example = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))

    assert mod.DEFAULT_AGENT_ID == "main"
    assert schema["clawdbot_agent_id"]["default"] == "main"
    assert example["clawdbot_agent_id"] == "main"


def test_issue2_status_and_study_group_use_get_message_type_without_attribute_error():
    """Issue #2: AiocqhttpMessageEvent has get_message_type() and get_group_id(), NOT .message_type or .group_id."""

    async def _run():
        mod = _load_plugin_package()
        ctx = Context(admins_id=["10001"])
        bridge = mod.ClawdbotBridge(
            ctx,
            {
                "clawdbot_gateway_url": "http://127.0.0.1:18789",
                "study_groups": ["888888"],
                "admin_qq_id": "10001",
            },
        )

        # Simulate '//clawd status' -> AstrBot strips leading '/' leaving '/clawd status' or 'clawd status'
        private_event = AstrMessageEvent(message_str="clawd status", sender_id="10001")
        assert not hasattr(private_event, "message_type")
        replies = await _collect_replies(bridge, private_event)
        assert len(replies) == 1
        assert "私聊" in replies[0]

        # Double slash '//clawd status' -> AstrBot strips one '/' leaving '/clawd status', or raw '//clawd status'
        double_slash_event = AstrMessageEvent(
            message_str="//clawd status", sender_id="10001", group_id="999999"
        )
        group_replies = await _collect_replies(bridge, double_slash_event)
        assert len(group_replies) == 1
        assert "群聊" in group_replies[0]

        # Study group detection via get_group_id() + private DM via AstrBot v4 MessageSession
        study_event = AstrMessageEvent(
            message_str="/clawd status", sender_id="10001", group_id="888888"
        )
        assert not hasattr(study_event, "group_id")
        study_replies = await _collect_replies(bridge, study_event)
        assert study_replies == []
        assert len(ctx.sent_messages) == 1
        sent_session, sent_chain = ctx.sent_messages[0]
        assert sent_session.session_id == "10001"
        assert "888888" in sent_chain.chain[0].text

    asyncio.run(_run())


def test_command_handler_exit_without_slash_and_prefix_boundaries():
    """Issue #3: Exit commands stripped of '/' must work; '/clawdbot' must not match '/clawd' leaving 'bot'; '管理员你好' must not hijack chat."""
    mod = _load_plugin_package()
    handler = mod.CommandHandler(
        switch_commands=["/clawd", "/管理", "/clawdbot"],
        exit_commands=["/exit", "/退出", "/返回"],
    )

    # AstrBot strips leading '/' on wake commands
    assert handler.parse_command("退出") == ("exit", None)
    assert handler.parse_command("exit") == ("exit", None)
    assert handler.parse_command("返回") == ("exit", None)
    assert handler.parse_command("//退出") == ("exit", None)

    # '/clawdbot' must NOT match '/clawd' and leave 'bot'
    assert handler.parse_command("/clawdbot") == ("switch", None)
    assert handler.parse_command("clawdbot") == ("switch", None)
    assert handler.parse_command("/clawdbot 你好") == ("switch", "你好")

    # Normal sentence starting with '管理' must NOT falsely trigger switch mode
    assert handler.parse_command("管理员你好") == ("none", None)
    assert handler.parse_command("clawd_other") == ("none", None)


def test_issue3_empty_non_text_message_in_clawdbot_mode_does_not_reply_error():
    """Issue #3: Sending an image/sticker/poke (empty message_str) while in OpenClaw mode must NOT return '❌ 消息不能为空'."""

    async def _run():
        mod = _load_plugin_package()
        ctx = Context(admins_id=["10001"])
        bridge = mod.ClawdbotBridge(ctx, {})

        # Enter OpenClaw mode
        enter_event = AstrMessageEvent(message_str="/clawd", sender_id="10001")
        enter_replies = await _collect_replies(bridge, enter_event)
        assert any("已切换到 OpenClaw 模式" in r for r in enter_replies)

        # Now send a non-text event (e.g. image/sticker where message_str is "")
        image_event = AstrMessageEvent(message_str="   ", sender_id="10001")
        replies = await _collect_replies(bridge, image_event)
        assert replies == []
        assert not image_event._stopped

    asyncio.run(_run())


def test_issue1_and_issue3_405_and_404_diagnose_disabled_responses_endpoint():
    """Issues #1 & #3: 405 (older OpenClaw) and 404 'Not Found' (newer OpenClaw) when /v1/responses is disabled must explain gateway.http.endpoints.responses.enabled instead of blaming missing agent."""

    async def _run():
        mod = _load_plugin_package()

        async def handle_405(_request: web.Request) -> web.Response:
            return web.Response(status=405, text="Method Not Allowed")

        async def handle_404(_request: web.Request) -> web.Response:
            return web.Response(status=404, text="Not Found")

        # Case 1: 405 Method Not Allowed on both /v1/responses and /v1/chat/completions
        app405 = web.Application()
        app405.router.add_route("*", "/{tail:.*}", handle_405)
        runner405 = web.AppRunner(app405)
        await runner405.setup()
        site405 = web.TCPSite(runner405, "127.0.0.1", 0)
        await site405.start()
        port405 = site405._server.sockets[0].getsockname()[1]

        # Case 2: 404 Not Found on both /v1/responses and /v1/chat/completions
        app404 = web.Application()
        app404.router.add_route("*", "/{tail:.*}", handle_404)
        runner404 = web.AppRunner(app404)
        await runner404.setup()
        site404 = web.TCPSite(runner404, "127.0.0.1", 0)
        await site404.start()
        port404 = site404._server.sockets[0].getsockname()[1]

        try:
            client405 = mod.OpenClawClient(
                gateway_url=f"http://127.0.0.1:{port405}",
                agent_id="main",
                auth_token="secret",
            )
            res405 = await client405.send_message("你好", "sess_1")
            assert res405 is not None
            assert "gateway.http.endpoints.responses.enabled" in res405

            client404 = mod.OpenClawClient(
                gateway_url=f"http://127.0.0.1:{port404}",
                agent_id="main",
                auth_token="secret",
            )
            res404 = await client404.send_message("你好", "sess_1")
            assert res404 is not None
            assert "gateway.http.endpoints.responses.enabled" in res404
            assert "Agent main 不存在或未启用" not in res404

            # probe_gateway should detect that /v1/responses is disabled!
            probe404 = await client404.probe_gateway(timeout=3)
            assert probe404.get("responses_api_ready") is False
        finally:
            await runner405.cleanup()
            await runner404.cleanup()

    asyncio.run(_run())


def test_issue1_fallback_to_chat_completions_when_responses_disabled():
    """Issues #1 & #3: If /v1/responses returns 404/405 but /v1/chat/completions is enabled, automatically fall back and return the assistant reply."""

    async def _run():
        mod = _load_plugin_package()

        async def handle_responses(_request: web.Request) -> web.Response:
            return web.Response(status=404, text="Not Found")

        async def handle_chat_completions(request: web.Request) -> web.StreamResponse:
            body = await request.json()
            assert body["messages"][-1]["content"] == "测试回退"
            assert request.headers.get("x-openclaw-agent-id") == "main"
            resp = web.StreamResponse(
                status=200,
                headers={"Content-Type": "text/event-stream"},
            )
            await resp.prepare(request)
            chunk1 = 'data: {"choices":[{"delta":{"content":"来自Chat"}}]}\n\n'
            chunk2 = 'data: {"choices":[{"delta":{"content":"Completions"}}]}\n\n'
            chunk3 = "data: [DONE]\n\n"
            await resp.write((chunk1 + chunk2 + chunk3).encode("utf-8"))
            await resp.write_eof()
            return resp

        app = web.Application()
        app.router.add_post("/v1/responses", handle_responses)
        app.router.add_post("/v1/chat/completions", handle_chat_completions)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        try:
            client = mod.OpenClawClient(
                gateway_url=f"http://127.0.0.1:{port}",
                agent_id="main",
                auth_token="secret",
            )
            reply = await client.send_message("测试回退", "sess_fallback")
            assert reply == "来自ChatCompletions"
        finally:
            await runner.cleanup()

    asyncio.run(_run())
