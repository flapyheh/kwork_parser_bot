import asyncio
import json
import os
import re
import time
from typing import Any
from urllib import error, request

from bot.config.config import settings


class GroqError(RuntimeError):
    pass


class GroqRateLimitError(GroqError):
    def __init__(self, message: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _extract_json_object(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match is None:
            raise GroqError("Groq returned invalid JSON") from None
        return json.loads(match.group(0))


def _extract_retry_after_seconds(details: str) -> float | None:
    if not details:
        return None

    patterns = [
        r"Please try again in (\d+)ms",
        r"Please try again in (\d+(?:\.\d+)?)s",
        r"retry in (\d+)ms",
        r"retry in (\d+(?:\.\d+)?)s",
    ]
    for pattern in patterns:
        match = re.search(pattern, details, re.IGNORECASE)
        if not match:
            continue
        value = float(match.group(1))
        if "ms" in pattern:
            return max(0.05, value / 1000.0)
        return max(0.05, value)
    return None


class GroqClient:
    _request_lock = asyncio.Lock()
    _next_request_monotonic: float = 0.0

    def __init__(self) -> None:
        self.api_key = settings.ai.api_key or os.getenv("GROQ_API_KEY")
        self.base_url = settings.ai.groq_base_url.rstrip("/")
        self.timeout = settings.ai.request_timeout_seconds
        self.min_interval_seconds = max(0.0, float(settings.ai.groq_min_interval_seconds))
        if not self.api_key:
            raise GroqError("Groq API key is not configured")

    @classmethod
    def _push_back_next_request(cls, retry_after_seconds: float | None) -> None:
        delay = max(0.0, float(retry_after_seconds or 0.0))
        target = time.monotonic() + delay
        if target > cls._next_request_monotonic:
            cls._next_request_monotonic = target

    async def _wait_for_turn(self) -> None:
        async with self.__class__._request_lock:
            now = time.monotonic()
            wait_for = max(0.0, self.__class__._next_request_monotonic - now)
            if wait_for > 0:
                await asyncio.sleep(wait_for)

            now = time.monotonic()
            self.__class__._next_request_monotonic = now + self.min_interval_seconds

    def _post_once(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        raw_payload = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url,
            data=raw_payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "kwork-parser-bot/1.0",
            },
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore")
            if exc.code == 403 and "error code: 1010" in details.lower():
                raise GroqError(
                    "Groq rejected the request with Cloudflare 1010. "
                    "Check that the API key is valid, the base URL is https://api.groq.com/openai/v1, "
                    "and that your network or IP is not blocked by Cloudflare."
                ) from exc
            if exc.code == 403:
                raise GroqError(
                    "Groq HTTP 403: request was forbidden. "
                    "This usually means the provider blocked this specific prompt or access policy rejected it. "
                    f"Response: {details}"
                ) from exc
            if exc.code == 429:
                raise GroqRateLimitError(
                    f"Groq HTTP 429: {details}",
                    retry_after_seconds=_extract_retry_after_seconds(details),
                ) from exc
            raise GroqError(f"Groq HTTP {exc.code}: {details}") from exc
        except error.URLError as exc:
            raise GroqError(f"Failed to reach Groq: {exc.reason}") from exc

        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise GroqError("Groq returned non-JSON response") from exc

    def _post(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempts = 2
        last_error: GroqRateLimitError | None = None

        for attempt in range(attempts):
            try:
                return self._post_once(url, payload)
            except GroqRateLimitError as exc:
                last_error = exc
                retry_after = exc.retry_after_seconds or 1.0
                if attempt >= attempts - 1 or retry_after > 3.0:
                    raise
                time.sleep(retry_after)

        if last_error is not None:
            raise last_error
        raise GroqError("Groq request failed")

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

        await self._wait_for_turn()
        try:
            data = await asyncio.to_thread(self._post, f"{self.base_url}/chat/completions", payload)
        except GroqRateLimitError as exc:
            self._push_back_next_request(exc.retry_after_seconds)
            raise
        choices = data.get("choices") or []
        if not choices:
            raise GroqError("Groq returned no choices")

        message = choices[0].get("message") or {}
        content = message.get("content", "")
        if isinstance(content, list):
            text_chunks = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text_chunks.append(str(part.get("text") or ""))
            content = "".join(text_chunks)

        if not isinstance(content, str) or not content.strip():
            raise GroqError("Groq returned an empty response")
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
            normalized.append(
                {
                    "role": str(item.get("role") or "user"),
                    "content": str(item.get("content") or ""),
                }
            )
        return normalized
