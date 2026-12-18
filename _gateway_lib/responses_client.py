"""
与 OpenResponses 兼容的 Gateway HTTP 客户端（支持 /v1/chat/completions 自动回退，与具体品牌无关）。
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import aiohttp

from astrbot.api import logger

from .response_parser import ResponseParser


class ResponsesGatewayClient:
    """对 ``/v1/responses`` 类端点发送 ``model`` + ``input`` + ``user`` 请求，并在 404/405 时自动尝试回退 ``/v1/chat/completions``。"""

    def __init__(
        self,
        gateway_url: str,
        agent_id: str,
        auth_token: str = "",
        timeout: int = 300,
        *,
        model_template: str = "openclaw:{agent_id}",
        send_openclaw_headers: bool = True,
        responses_path: str = "/v1/responses",
        log_prefix: str = "[gateway]",
    ) -> None:
        self.gateway_url = gateway_url.rstrip("/")
        self.agent_id = agent_id
        self.auth_token = auth_token
        self.timeout = timeout
        self.model_template = model_template
        self.send_openclaw_headers = send_openclaw_headers
        self.responses_path = (
            responses_path if responses_path.startswith("/") else f"/{responses_path}"
        )
        self.log_prefix = log_prefix
        self.parser = ResponseParser()

    @staticmethod
    def _disabled_endpoint_guide(status: int) -> str:
        return (
            f"❌ Gateway 未启用 HTTP API 端点（状态码 {status}）。\n"
            "若使用 OpenClaw，默认关闭 `POST /v1/responses`，请在 `~/.openclaw/openclaw.json` 中开启 "
            "`gateway.http.endpoints.responses.enabled: true` 后重启 Gateway：\n"
            "{\n"
            '  "gateway": {\n'
            '    "http": {\n'
            '      "endpoints": {\n'
            '        "responses": { "enabled": true }\n'
            "      }\n"
            "    }\n"
            "  }\n"
            "}"
        )

    def _model_id(self) -> str:
        return (
            self.model_template.replace("{agent_id}", self.agent_id)
            if "{agent_id}" in self.model_template
            else self.model_template
        )

    def _build_headers(self, session_key: str) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.send_openclaw_headers:
            headers["x-openclaw-agent-id"] = self.agent_id
            headers["x-openclaw-session-key"] = session_key
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    def _build_payload(
        self, message: str, session_key: str, stream: bool = True
    ) -> dict[str, Any]:
        return {
            "model": self._model_id(),
            "input": message,
            "user": session_key,
            "stream": stream,
        }

    def _build_chat_completions_payload(
        self, message: str, session_key: str, stream: bool = True
    ) -> dict[str, Any]:
        return {
            "model": self._model_id(),
            "messages": [{"role": "user", "content": message}],
            "user": session_key,
            "stream": stream,
        }

    @staticmethod
    def _is_explicit_agent_not_found(body_text: str) -> bool:
        if not body_text.startswith("{"):
            return False
        try:
            parsed = json.loads(body_text)
        except json.JSONDecodeError:
            return False
        raw = json.dumps(parsed, ensure_ascii=False).lower()
        return "agent" in raw and (
            "not found" in raw or "不存在" in raw or "unknown agent" in raw
        )

    async def send_message(self, message: str, session_key: str) -> str | None:
        if not message or not message.strip():
            logger.warning("%s 消息为空，拒绝发送", self.log_prefix)
            return "❌ 消息不能为空"

        url = f"{self.gateway_url}{self.responses_path}"
        headers = self._build_headers(session_key)
        payload = self._build_payload(message, session_key, stream=True)

        logger.info("%s 📤 POST %s", self.log_prefix, url)
        logger.debug(
            "%s 请求体: %s",
            self.log_prefix,
            json.dumps(payload, ensure_ascii=False),
        )

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self.timeout),
                ) as response:
                    if response.status in (404, 405):
                        body_text = (await response.text()).strip()
                        if self._is_explicit_agent_not_found(body_text):
                            return (
                                f"❌ Agent {self.agent_id} 不存在或未启用: {body_text[:200]}"
                            )
                        logger.warning(
                            "%s %s 返回 %s，尝试回退 /v1/chat/completions",
                            self.log_prefix,
                            self.responses_path,
                            response.status,
                        )
                        return await self._try_chat_completions_fallback(
                            session, message, session_key, headers, response.status
                        )
                    return await self._handle_response(response)

        except asyncio.TimeoutError:
            logger.error("%s 请求超时 (%ss)", self.log_prefix, self.timeout)
            return f"⏱️ 请求超时（{self.timeout}秒），请稍后重试"
        except aiohttp.ClientError as e:
            logger.error("%s 连接错误: %s", self.log_prefix, e)
            return f"❌ 无法连接到 Gateway ({self.gateway_url})"
        except Exception as e:
            logger.error("%s 未知错误: %s", self.log_prefix, e, exc_info=True)
            return f"❌ 发生错误: {str(e)}"

    async def _try_chat_completions_fallback(
        self,
        session: aiohttp.ClientSession,
        message: str,
        session_key: str,
        headers: dict[str, str],
        original_status: int,
    ) -> str | None:
        chat_url = f"{self.gateway_url}/v1/chat/completions"
        chat_payload = self._build_chat_completions_payload(
            message, session_key, stream=True
        )
        async with session.post(
            chat_url,
            json=chat_payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=self.timeout),
        ) as chat_resp:
            if chat_resp.status in (404, 405):
                logger.error(
                    "%s %s (%s) 与 /v1/chat/completions (%s) 均未启用",
                    self.log_prefix,
                    self.responses_path,
                    original_status,
                    chat_resp.status,
                )
                return self._disabled_endpoint_guide(original_status)
            return await self._handle_response(chat_resp)

    async def probe_gateway(self, timeout: int = 5) -> dict[str, Any]:
        probe_url = self.gateway_url
        start_time = time.perf_counter()
        result: dict[str, Any] = {
            "ok": False,
            "url": probe_url,
            "status": None,
            "latency_ms": None,
            "responses_api_ready": None,
            "responses_status": None,
            "auth_ok": None,
            "error": "",
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    probe_url,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                    allow_redirects=True,
                ) as response:
                    latency_ms = int((time.perf_counter() - start_time) * 1000)
                    result["status"] = response.status
                    result["latency_ms"] = latency_ms
                    result["ok"] = True

                headers = self._build_headers("probe_healthcheck")
                async with session.post(
                    f"{self.gateway_url}{self.responses_path}",
                    json={},
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as api_resp:
                    result["responses_status"] = api_resp.status
                    if api_resp.status in (200, 400, 422):
                        result["responses_api_ready"] = True
                        result["auth_ok"] = True
                    elif api_resp.status in (401, 403):
                        result["responses_api_ready"] = True
                        result["auth_ok"] = False
                        result["error"] = "Gateway 认证失败（请检查 token 配置）"
                    elif api_resp.status in (404, 405):
                        result["responses_api_ready"] = False
                        result["error"] = (
                            f"{self.responses_path} 未启用 (HTTP {api_resp.status})，若为 OpenClaw 请在 openclaw.json 开启 gateway.http.endpoints.responses.enabled: true"
                        )
                    return result
        except asyncio.TimeoutError:
            result["error"] = f"请求超时（{timeout}秒）"
            return result
        except aiohttp.ClientError as e:
            result["error"] = f"连接失败: {str(e)}"
            return result
        except Exception as e:
            result["error"] = f"未知错误: {str(e)}"
            return result

    async def _handle_response(self, response: aiohttp.ClientResponse) -> str | None:
        logger.info("%s 📥 响应状态: %s", self.log_prefix, response.status)
        content_type = response.headers.get("Content-Type", "")

        if response.status == 200:
            if content_type.startswith("text/event-stream"):
                return await self._handle_sse_response(response)
            return await self._handle_json_response(response)
        if response.status in (401, 403):
            logger.error("%s 认证失败", self.log_prefix)
            return "❌ Gateway 认证失败，请检查 token 配置"
        if response.status in (404, 405):
            return self._disabled_endpoint_guide(response.status)
        error_text = await response.text()
        logger.error(
            "%s API 错误: %s - %s",
            self.log_prefix,
            response.status,
            error_text,
        )
        return f"❌ Gateway 错误 ({response.status}): {error_text[:200]}"

    async def _handle_sse_response(
        self, response: aiohttp.ClientResponse
    ) -> str | None:
        logger.info("%s 🔄 处理 SSE 流式响应", self.log_prefix)

        accumulated_text = ""
        final_response_text = ""
        buffer = ""
        event_count = 0
        done_received = False

        async for chunk in response.content.iter_any():
            if not chunk:
                continue

            chunk_str = chunk.decode("utf-8", errors="ignore")
            buffer += chunk_str

            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.strip()

                if not line or line.startswith("event:"):
                    continue

                if line == "data: [DONE]":
                    logger.info("%s 收到 SSE 结束标记", self.log_prefix)
                    done_received = True
                    break

                if line.startswith("data: "):
                    try:
                        data = json.loads(line[6:])
                        event_count += 1

                        result = self.parser.parse_sse_event(data)
                        logger.debug(
                            "%s SSE 事件 #%s: %s",
                            self.log_prefix,
                            event_count,
                            result["type"],
                        )

                        if result["is_error"]:
                            return f"❌ Gateway 错误: {result['error_message']}"

                        if result["text"]:
                            if result["type"] == "response.output_text.delta":
                                accumulated_text += result["text"]
                            elif result["type"] == "response.completed":
                                final_response_text = result["text"] or ""
                            elif result["type"] == "response.output_text.done":
                                if len(result["text"] or "") >= len(accumulated_text):
                                    accumulated_text = result["text"] or ""

                    except json.JSONDecodeError as e:
                        logger.warning("%s 解析 SSE 失败: %s", self.log_prefix, e)
                        continue
            if done_received:
                break

        logger.info(
            "%s SSE 完成: 事件数=%s, 累计=%s, 最终=%s",
            self.log_prefix,
            event_count,
            len(accumulated_text),
            len(final_response_text),
        )

        result_text = final_response_text if final_response_text else accumulated_text

        if result_text:
            logger.info(
                "%s ✅ 成功获取响应 (长度: %s)", self.log_prefix, len(result_text)
            )
            return result_text
        logger.warning("%s ⚠️ 未收集到文本内容", self.log_prefix)
        return "✅ 命令已执行完成（无文本输出）"

    async def _handle_json_response(
        self, response: aiohttp.ClientResponse
    ) -> str | None:
        logger.info("%s 📋 处理 JSON 响应", self.log_prefix)

        result = await response.json()
        logger.debug(
            "%s 响应: %s",
            self.log_prefix,
            json.dumps(result, ensure_ascii=False)[:500],
        )

        text = self.parser.parse_json_response(result)

        if text:
            logger.info("%s ✅ 成功获取响应 (长度: %s)", self.log_prefix, len(text))
            return text

        if result.get("status") == "completed":
            return "✅ 命令已执行完成"

        logger.warning(
            "%s ⚠️ 未知响应格式: %s",
            self.log_prefix,
            json.dumps(result, ensure_ascii=False)[:200],
        )
        return None
