import asyncio
import json
import os
import re
from typing import Any
from urllib import error, request

from bot.config.config import settings


class OpenAIError(RuntimeError):
    pass


def _extract_json_object(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match is None:
            raise OpenAIError("OpenAI returned invalid JSON") from None
        return json.loads(match.group(0))


class OpenAIClient:
    def __init__(self) -> None:
        self.api_key = settings.ai.api_key or os.getenv("OPENAI_API_KEY")
        self.base_url = "https://api.openai.com/v1"
        self.timeout = settings.ai.request_timeout_seconds
        if not self.api_key:
            raise OpenAIError("OpenAI API key is not configured")

    def _post(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        raw_payload = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url,
            data=raw_payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore")
            raise OpenAIError(f"OpenAI HTTP {exc.code}: {details}") from exc
        except error.URLError as exc:
            raise OpenAIError(f"Failed to reach OpenAI: {exc.reason}") from exc

        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise OpenAIError("OpenAI returned non-JSON response") from exc

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model or settings.ai.model_name,
            "messages": self._normalize_messages(messages),
        }

        if temperature is not None:
            payload["temperature"] = temperature
        if response_format is not None:
            payload["response_format"] = response_format
        if str(payload["model"]).startswith("gpt-5"):
            payload["reasoning_effort"] = "low"

        data = await asyncio.to_thread(self._post, f"{self.base_url}/chat/completions", payload)
        choices = data.get("choices") or []
        if not choices:
            raise OpenAIError("OpenAI returned no choices")

        message = choices[0].get("message") or {}
        content = message.get("content", "")
        if isinstance(content, list):
            text_chunks = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text_chunks.append(str(part.get("text") or ""))
            content = "".join(text_chunks)

        if not isinstance(content, str) or not content.strip():
            raise OpenAIError("OpenAI returned an empty response")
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
            response_format={"type": "json_object"},
        )
        return _extract_json_object(content)

    def _normalize_messages(self, messages: list[dict[str, str]]) -> list[dict[str, str]]:
        normalized: list[dict[str, str]] = []
        for item in messages:
            role = str(item.get("role") or "user")
            if role == "system":
                role = "developer"
            normalized.append(
                {
                    "role": role,
                    "content": str(item.get("content") or ""),
                }
            )
        return normalized
