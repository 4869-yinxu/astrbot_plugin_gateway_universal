"""
OpenClaw Gateway HTTP 客户端

负责与 OpenClaw Gateway 的 HTTP 通信（优先 /v1/responses，自动兼容回退 /v1/chat/completions）
"""

import asyncio
import json
import time
from typing import Any

import aiohttp

from astrbot.api import logger

from .response_parser import ResponseParser


class OpenClawClient:
    """OpenClaw Gateway HTTP 客户端"""

    @staticmethod
    def _disabled_endpoint_guide(status: int) -> str:
        return (
            f"❌ OpenClaw Gateway 未启用 HTTP API 端点（状态码 {status}）。\n"
            "OpenClaw 默认关闭 `POST /v1/responses`，请在 OpenClaw 配置文件（`~/.openclaw/openclaw.json`）中开启 "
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

    def __init__(
        self,
        gateway_url: str,
        agent_id: str,
        auth_token: str = "",
        timeout: int = 300,
    ):
        """初始化客户端"""
        self.gateway_url = gateway_url.rstrip("/")
        self.agent_id = agent_id
        self.auth_token = auth_token
        self.timeout = timeout
        self.parser = ResponseParser()

    def _build_headers(self, session_key: str) -> dict[str, str]:
        """构建请求头"""
        headers = {
            "Content-Type": "application/json",
            "x-openclaw-agent-id": self.agent_id,
            "x-openclaw-session-key": session_key,
        }
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    def _build_payload(
        self, message: str, session_key: str, stream: bool = True
    ) -> dict[str, Any]:
        """构建 /v1/responses 请求体"""
        return {
            "model": f"openclaw:{self.agent_id}",
            "input": message,
            "user": session_key,
            "stream": stream,
        }

    def _build_chat_completions_payload(
        self, message: str, session_key: str, stream: bool = True
    ) -> dict[str, Any]:
        """构建 /v1/chat/completions 回退请求体"""
        return {
            "model": f"openclaw:{self.agent_id}",
            "messages": [{"role": "user", "content": message}],
            "user": session_key,
            "stream": stream,
        }

    async def send_message(self, message: str, session_key: str) -> str | None:
        """发送消息到 OpenClaw Gateway"""
        if not message or not message.strip():
            logger.warning("[OpenClawClient] 消息为空，拒绝发送")
            return "❌ 消息不能为空"

        responses_url = f"{self.gateway_url}/v1/responses"
        headers = self._build_headers(session_key)
        payload = self._build_payload(message, session_key, stream=True)

        logger.info(f"[OpenClawClient] 📤 发送请求: {responses_url}")
        logger.debug(
            f"[OpenClawClient] 请求体: {json.dumps(payload, ensure_ascii=False)}"
        )

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    responses_url,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self.timeout),
                ) as response:
                    if response.status in (404, 405):
                        body_text = (await response.text()).strip()
                        # 仅当返回明确 JSON 业务错误指出 agent 不存在时才报 Agent 错误；
                        # 否则尝试回退到 /v1/chat/completions
                        if self._is_explicit_agent_not_found(body_text):
                            return f"❌ Agent {self.agent_id} 不存在或未启用: {body_text[:200]}"
                        logger.warning(
                            f"[OpenClawClient] /v1/responses 返回 {response.status}，尝试回退 /v1/chat/completions"
                        )
                        fallback_reply = await self._try_chat_completions_fallback(
                            session, message, session_key, headers, response.status
                        )
                        return fallback_reply
                    return await self._handle_response(response)

        except asyncio.TimeoutError:
            logger.error(f"[OpenClawClient] 请求超时 ({self.timeout}s)")
            return f"⏱️ 请求超时（{self.timeout}秒），请稍后重试"
        except aiohttp.ClientError as e:
            logger.error(f"[OpenClawClient] 连接错误: {e}")
            return f"❌ 无法连接到 Gateway ({self.gateway_url})"
        except Exception as e:
            logger.error(f"[OpenClawClient] 未知错误: {e}", exc_info=True)
            return f"❌ 发生错误: {str(e)}"

    @staticmethod
    def _is_explicit_agent_not_found(body_text: str) -> bool:
        if not body_text.startswith("{"):
            return False
        try:
            parsed = json.loads(body_text)
        except json.JSONDecodeError:
            return False
        raw = json.dumps(parsed, ensure_ascii=False).lower()
        return "agent" in raw and ("not found" in raw or "不存在" in raw or "unknown agent" in raw)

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
                    f"[OpenClawClient] /v1/responses ({original_status}) 与 /v1/chat/completions ({chat_resp.status}) 均未启用"
                )
                return self._disabled_endpoint_guide(original_status)
            return await self._handle_response(chat_resp)

    async def probe_gateway(self, timeout: int = 5) -> dict[str, Any]:
        """探测 Gateway 连通性以及 /v1/responses HTTP 端点可用性"""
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

                # 零 Token 消耗探测 POST /v1/responses 是否已启用且认证有效
                headers = self._build_headers("probe_healthcheck")
                async with session.post(
                    f"{self.gateway_url}/v1/responses",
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
                        result["error"] = "Gateway 认证失败（请检查 gateway_auth_token）"
                    elif api_resp.status in (404, 405):
                        result["responses_api_ready"] = False
                        result["error"] = (
                            f"/v1/responses 未启用 (HTTP {api_resp.status})，请在 openclaw.json 开启 gateway.http.endpoints.responses.enabled: true"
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
        """处理 HTTP 响应"""
        logger.info(f"[OpenClawClient] 📥 响应状态: {response.status}")
        content_type = response.headers.get("Content-Type", "")

        if response.status == 200:
            if content_type.startswith("text/event-stream"):
                return await self._handle_sse_response(response)
            return await self._handle_json_response(response)
        if response.status in (401, 403):
            logger.error("[OpenClawClient] 认证失败")
            return "❌ Gateway 认证失败，请检查 gateway_auth_token 是否与 OpenClaw 配置的 gateway.auth.token 一致"
        if response.status in (404, 405):
            return self._disabled_endpoint_guide(response.status)

        error_text = await response.text()
        logger.error(f"[OpenClawClient] API 错误: {response.status} - {error_text}")
        return f"❌ Gateway 错误 ({response.status}): {error_text[:200]}"

    async def _handle_sse_response(
        self, response: aiohttp.ClientResponse
    ) -> str | None:
        """处理 SSE 流式响应"""
        logger.info("[OpenClawClient] 🔄 处理 SSE 流式响应")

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
                    logger.info("[OpenClawClient] 收到 SSE 结束标记")
                    done_received = True
                    break

                if line.startswith("data: "):
                    try:
                        data = json.loads(line[6:])
                        event_count += 1

                        result = self.parser.parse_sse_event(data)
                        logger.debug(
                            f"[OpenClawClient] SSE 事件 #{event_count}: {result['type']}"
                        )

                        if result["is_error"]:
                            return f"❌ OpenClaw 错误: {result['error_message']}"

                        if result["text"]:
                            if result["type"] == "response.output_text.delta":
                                accumulated_text += result["text"]
                            elif result["type"] == "response.completed":
                                final_response_text = result["text"]
                            elif result["type"] == "response.output_text.done":
                                if len(result["text"]) >= len(accumulated_text):
                                    accumulated_text = result["text"]

                    except json.JSONDecodeError as e:
                        logger.warning(f"[OpenClawClient] 解析 SSE 失败: {e}")
                        continue
            if done_received:
                break

        logger.info(
            f"[OpenClawClient] SSE 完成: 事件数={event_count}, 累计={len(accumulated_text)}, 最终={len(final_response_text)}"
        )

        result_text = final_response_text if final_response_text else accumulated_text

        if result_text:
            logger.info(f"[OpenClawClient] ✅ 成功获取响应 (长度: {len(result_text)})")
            return result_text
        logger.warning("[OpenClawClient] ⚠️ 未收集到文本内容")
        return "✅ 命令已执行完成（无文本输出）"

    async def _handle_json_response(
        self, response: aiohttp.ClientResponse
    ) -> str | None:
        """处理非流式 JSON 响应"""
        logger.info("[OpenClawClient] 📋 处理 JSON 响应")

        result = await response.json()
        logger.debug(
            f"[OpenClawClient] 响应: {json.dumps(result, ensure_ascii=False)[:500]}"
        )

        text = self.parser.parse_json_response(result)

        if text:
            logger.info(f"[OpenClawClient] ✅ 成功获取响应 (长度: {len(text)})")
            return text

        if result.get("status") == "completed":
            return "✅ 命令已执行完成"

        logger.warning(
            f"[OpenClawClient] ⚠️ 未知响应格式: {json.dumps(result, ensure_ascii=False)[:200]}"
        )
        return None
