import json
import re
import asyncio
from typing import Any
from urllib import error, request

from bot.config.config import settings


class OllamaError(RuntimeError):
    pass


def _extract_json_object(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match is None:
            raise OllamaError("Ollama returned invalid JSON") from None
        return json.loads(match.group(0))


class OllamaClient:
    def _post(self, url: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
        raw_payload = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url,
            data=raw_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=timeout) as response:
                body = response.read().decode("utf-8")
        except error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore")
            raise OllamaError(f"Ollama HTTP {exc.code}: {details}") from exc
        except error.URLError as exc:
            raise OllamaError(f"Failed to reach Ollama: {exc.reason}") from exc

        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise OllamaError("Ollama returned non-JSON response") from exc

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        response_format: str | dict[str, Any] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model or settings.ai.model_name,
            "messages": messages,
            "stream": False,
        }

        if temperature is not None:
            payload["options"] = {"temperature": temperature}

        if response_format is not None:
            payload["format"] = response_format

        timeout = settings.ai.request_timeout_seconds
        base_url = settings.ai.ollama_base_url.rstrip("/")
        data = await asyncio.to_thread(self._post, f"{base_url}/api/chat", payload, timeout)
        message = data.get("message", {})
        content = message.get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise OllamaError("Ollama returned an empty response")
        return content.strip()

    async def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any]:
        content = await self.chat(
            messages,
            model=model,
            temperature=temperature,
            response_format="json",
        )
        return _extract_json_object(content)
