"""Regression tests for GitHub Issues #1, #2, #3, #4 on master (astrbot_plugin_gateway_universal)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import socket
import sys
import threading

from aiohttp import web

from astrbot.api.event import AstrMessageEvent
from astrbot.api.star import Context

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_universal_package():
    pkg_name = "astrbot_plugin_gateway_universal_under_test"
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


def test_issue4_remote_disconnected_on_plugin_init_does_not_crash():
    """Issue #4: When gateway port closes TCP connection without HTTP response (RemoteDisconnected), plugin __init__ MUST NOT crash."""
    mod = _load_universal_package()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    stop_flag = threading.Event()

    def _accept_and_close_immediately():
        srv.settimeout(0.2)
        while not stop_flag.is_set():
            try:
                conn, _ = srv.accept()
                # Read a tiny bit of request then close without any HTTP status line -> triggers http.client.RemoteDisconnected!
                try:
                    conn.recv(64)
                except OSError:
                    pass
                conn.close()
            except TimeoutError:
                continue
            except OSError:
                break

    t = threading.Thread(target=_accept_and_close_immediately, daemon=True)
    t.start()
    try:
        assert mod._is_url_reachable(f"http://127.0.0.1:{port}", timeout=0.5) is False
        ctx = Context(admins_id=["10001"])
        bridge = mod.GatewayUniversalBridge(
            ctx,
            {
                "gateway_backend": "hermes",
                "hermes_gateway_url": f"http://127.0.0.1:{port}",
            },
        )
        assert bridge is not None
    finally:
        stop_flag.set()
        srv.close()
        t.join(timeout=1.0)


def test_issue4_http_401_or_404_treated_as_reachable():
    """Issue #4: A running gateway returning HTTP 401 or 404 on /health IS reachable and must return True."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    mod = _load_universal_package()

    class _AuthRequiredHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(401)
            self.end_headers()

        def log_message(self, *_args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), _AuthRequiredHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        assert mod._is_url_reachable(f"http://127.0.0.1:{port}", timeout=1.0) is True
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_imports_without_hardcoded_data_plugins_folder_name():
    """Issue #4: Installing via astrbot_plugin_clawdbot_bridge repo URL must not break due to hardcoded data.plugins.astrbot_plugin_gateway_universal import."""
    source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
    assert "from data.plugins.astrbot_plugin_gateway_universal._gateway_lib" not in source


def test_issue2_and_issue3_on_gateway_universal_openclaw_and_hermes_modes():
    """Issues #2 & #3: Status/study_groups work without .message_type/.group_id, default openclaw agent is 'main', empty non-text events don't error, and exit without '/' works."""

    async def _run():
        mod = _load_universal_package()
        schema = json.loads((REPO_ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        assert schema["clawdbot_agent_id"]["default"] == "main"

        ctx = Context(admins_id=[])
        bridge = mod.GatewayUniversalBridge(
            ctx,
            {
                "gateway_backend": "openclaw",
                "clawdbot_gateway_url": "http://127.0.0.1:18789",
                "admin_qq_ids": ["10001"],
                "study_groups": ["888888"],
            },
        )
        assert bridge.agent_id == "main"

        # Status command without event.message_type (Issue #2) and admin_qq_ids in openclaw mode
        ev_status = AstrMessageEvent(message_str="gateway status", sender_id="10001")
        replies = await _collect_replies(bridge, ev_status)
        assert len(replies) == 1
        assert "私聊" in replies[0]

        # Enter mode, send empty non-text event -> no '❌ 消息不能为空', then exit without leading '/'
        ev_enter = AstrMessageEvent(message_str="/gateway", sender_id="10001")
        enter_replies = await _collect_replies(bridge, ev_enter)
        assert any("已切换到" in r for r in enter_replies)

        ev_empty = AstrMessageEvent(message_str="", sender_id="10001")
        assert await _collect_replies(bridge, ev_empty) == []

        ev_exit = AstrMessageEvent(message_str="退出", sender_id="10001")
        exit_replies = await _collect_replies(bridge, ev_exit)
        assert any("已退出" in r for r in exit_replies)

        # Study group DM in openclaw mode uses AstrBot v4 MessageSession without crashing
        ev_study = AstrMessageEvent(
            message_str="/gateway status", sender_id="10001", group_id="888888"
        )
        assert await _collect_replies(bridge, ev_study) == []
        assert len(ctx.sent_messages) == 1

    asyncio.run(_run())


def test_issue1_and_issue3_responses_client_404_405_fallback_and_diagnostics():
    """Issues #1 & #3: ResponsesGatewayClient falls back to /v1/chat/completions on 404/405 and gives clear OpenClaw endpoint setup instructions when both are disabled."""

    async def _run():
        mod = _load_universal_package()
        client_cls = mod._ResponsesGatewayClient

        # Server A: both /v1/responses and /v1/chat/completions return 404
        async def handle_404(_req: web.Request) -> web.Response:
            return web.Response(status=404, text="Not Found")

        app_a = web.Application()
        app_a.router.add_route("*", "/{tail:.*}", handle_404)
        runner_a = web.AppRunner(app_a)
        await runner_a.setup()
        site_a = web.TCPSite(runner_a, "127.0.0.1", 0)
        await site_a.start()
        port_a = site_a._server.sockets[0].getsockname()[1]

        # Server B: /v1/responses returns 405, /v1/chat/completions succeeds
        async def handle_405(_req: web.Request) -> web.Response:
            return web.Response(status=405, text="Method Not Allowed")

        async def handle_chat_ok(_req: web.Request) -> web.Response:
            return web.json_response(
                {"choices": [{"message": {"content": "通用客户端回退成功"}}]}
            )

        app_b = web.Application()
        app_b.router.add_post("/v1/responses", handle_405)
        app_b.router.add_post("/v1/chat/completions", handle_chat_ok)
        runner_b = web.AppRunner(app_b)
        await runner_b.setup()
        site_b = web.TCPSite(runner_b, "127.0.0.1", 0)
        await site_b.start()
        port_b = site_b._server.sockets[0].getsockname()[1]

        try:
            client_a = client_cls(
                gateway_url=f"http://127.0.0.1:{port_a}",
                agent_id="main",
                auth_token="secret",
            )
            res_a = await client_a.send_message("测试", "s1")
            assert res_a is not None
            assert "gateway.http.endpoints.responses.enabled" in res_a
            assert "Agent main 不存在或未启用" not in res_a

            client_b = client_cls(
                gateway_url=f"http://127.0.0.1:{port_b}",
                agent_id="main",
                auth_token="secret",
            )
            res_b = await client_b.send_message("测试", "s2")
            assert res_b == "通用客户端回退成功"
        finally:
            await runner_a.cleanup()
            await runner_b.cleanup()

    asyncio.run(_run())
