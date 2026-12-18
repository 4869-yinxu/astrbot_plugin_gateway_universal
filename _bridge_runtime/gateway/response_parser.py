"""
OpenClaw Gateway 响应解析器

负责解析 OpenResponses API 与 OpenAI Chat Completions 兼容格式的响应
"""

from typing import Any


class ResponseParser:
    """OpenResponses / ChatCompletions 响应解析器"""

    @staticmethod
    def extract_text_from_output(output: list[dict[str, Any]]) -> str | None:
        """从 output 数组中提取文本内容"""
        if not output or not isinstance(output, list):
            return None

        texts = []
        for item in output:
            text = ResponseParser._extract_text_from_item(item)
            if text:
                texts.append(text)

        return "\n".join(texts) if texts else None

    @staticmethod
    def _extract_text_from_item(item: Any) -> str | None:
        """从单个 output 项中提取文本"""
        if isinstance(item, str):
            return item

        if not isinstance(item, dict):
            return None

        item_type = item.get("type", "")

        if item_type == "text" and "content" in item:
            return item["content"]

        if item_type == "message" and "content" in item:
            return ResponseParser._extract_text_from_content(item["content"])

        for key in ["text", "content", "message"]:
            if key in item:
                value = item[key]
                if isinstance(value, str) and value:
                    return value
                if isinstance(value, list):
                    text = ResponseParser._extract_text_from_content(value)
                    if text:
                        return text

        return None

    @staticmethod
    def _extract_text_from_content(content: Any) -> str | None:
        """从 content 字段中提取文本"""
        if isinstance(content, str):
            return content

        if not isinstance(content, list):
            return None

        texts = []
        for content_item in content:
            if isinstance(content_item, str):
                texts.append(content_item)
            elif isinstance(content_item, dict):
                if content_item.get("type") == "output_text" and "text" in content_item:
                    text = content_item["text"]
                    if text:
                        texts.append(text)
                elif "text" in content_item:
                    text = content_item["text"]
                    if text:
                        texts.append(text)

        return "\n".join(texts) if texts else None

    @staticmethod
    def parse_sse_event(data: dict[str, Any]) -> dict[str, Any]:
        """解析 SSE 事件（兼容 OpenResponses 与 /v1/chat/completions 流式 chunk）"""
        event_type = data.get("type", "")
        result = {
            "type": event_type,
            "text": None,
            "is_done": False,
            "is_error": False,
            "error_message": None,
        }

        if event_type == "response.output_text.delta":
            result["text"] = data.get("delta", "")

        elif event_type == "response.output_text.done":
            result["text"] = data.get("text", "")
            result["is_done"] = True

        elif event_type == "response.completed":
            result["is_done"] = True
            response_obj = data.get("response", {})
            if response_obj:
                output = response_obj.get("output", [])
                result["text"] = ResponseParser.extract_text_from_output(output)
                result["status"] = response_obj.get("status", "")

        elif event_type == "response.failed":
            result["is_error"] = True
            result["is_done"] = True
            error_obj = data.get("response", {}).get("error", {})
            result["error_message"] = error_obj.get("message", "Unknown error")

        elif "choices" in data and isinstance(data["choices"], list) and data["choices"]:
            choice = data["choices"][0]
            if isinstance(choice, dict):
                delta = choice.get("delta") or {}
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    result["type"] = "response.output_text.delta"
                    result["text"] = delta["content"]
                elif isinstance(choice.get("message"), dict):
                    msg_content = choice["message"].get("content")
                    if isinstance(msg_content, str) and msg_content:
                        result["type"] = "response.completed"
                        result["text"] = msg_content
                        result["is_done"] = True

        elif "error" in data and isinstance(data["error"], dict):
            result["is_error"] = True
            result["is_done"] = True
            result["error_message"] = data["error"].get("message", "Unknown error")

        return result

    @staticmethod
    def parse_json_response(result: dict[str, Any]) -> str | None:
        """解析非流式 JSON 响应"""
        if "output" in result and isinstance(result["output"], list):
            text = ResponseParser.extract_text_from_output(result["output"])
            if text:
                return text

        if "choices" in result and len(result["choices"]) > 0:
            content = result["choices"][0].get("message", {}).get("content", "")
            if content:
                return content

        if "content" in result:
            return result["content"]

        return None
