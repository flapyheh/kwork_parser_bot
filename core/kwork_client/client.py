import asyncio
import json
import re
from dataclasses import dataclass
from html import unescape
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

from bot.config.config import settings


@dataclass(slots=True)
class KworkAuthResult:
    success: bool
    message: str
    cookies_json: list[dict[str, Any]] | None = None
    requires_two_factor: bool = False
    two_factor_channel: str | None = None
    two_factor_mask: str | None = None
    login_payload: dict[str, Any] | None = None


@dataclass(slots=True)
class KworkOfferResult:
    success: bool
    message: str
    payload: dict[str, Any] | None = None


class KworkClient:
    def __init__(self) -> None:
        self.base_url = settings.kwork.base_url.rstrip("/")
        self.login_url = urljoin(f"{self.base_url}/", settings.kwork.login_path.lstrip("/"))
        self.projects_url = urljoin(f"{self.base_url}/", settings.kwork.projects_path.lstrip("/"))
        self.timeout_seconds = max(10, settings.ai.request_timeout_seconds)
        self.use_mock_source = settings.kwork.use_mock_source

    async def fetch_orders(self, cookies_json: dict | list | None = None) -> list[dict]:
        if self.use_mock_source:
            return await asyncio.to_thread(self._load_mock_orders)
        return await asyncio.to_thread(self._fetch_orders_sync, cookies_json)

    async def validate_cookies(self, cookies_json: dict | list | None) -> KworkAuthResult:
        return await asyncio.to_thread(self._validate_cookies_sync, cookies_json)

    async def authorize_with_credentials(self, login: str, password: str) -> KworkAuthResult:
        return await asyncio.to_thread(self._authorize_with_credentials_sync, login, password)

    async def complete_two_factor_auth(
        self,
        login_payload: dict[str, Any],
        channel: str,
        code: str,
    ) -> KworkAuthResult:
        return await asyncio.to_thread(self._complete_two_factor_auth_sync, login_payload, channel, code)

    async def fetch_offer_context(self, external_id: str, cookies_json: dict | list | None = None) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._fetch_offer_context_sync, external_id, cookies_json)

    async def create_custom_offer(
        self,
        external_id: str,
        cookies_json: dict | list | None,
        description: str,
        *,
        offer_name: str | None = None,
        price: int | None = None,
        duration_days: int | None = None,
    ) -> KworkOfferResult:
        return await asyncio.to_thread(
            self._create_custom_offer_sync,
            external_id,
            cookies_json,
            description,
            offer_name,
            price,
            duration_days,
        )

    def _load_mock_orders(self) -> list[dict]:
        path = Path(settings.kwork.mock_orders_path)
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def _fetch_orders_sync(self, cookies_json: dict | list | None) -> list[dict]:
        opener = self._build_opener(cookies_json)
        html, final_url, _ = self._request(opener, self.projects_url)
        if self._is_login_page(html, final_url):
            return []

        orders: dict[str, dict[str, Any]] = {}
        state_data = self._extract_state_data(html)
        for item in self._extract_orders_from_state_data(state_data, final_url):
            orders[item["external_id"]] = item

        for url in self._extract_project_links(html)[: settings.kwork.max_projects_per_poll]:
            details = self._fetch_project_page(opener, url)
            if not details:
                continue
            current = orders.get(details["external_id"], {})
            orders[details["external_id"]] = self._merge(current, details)

        return list(orders.values())

    def _validate_cookies_sync(self, cookies_json: dict | list | None) -> KworkAuthResult:
        opener = self._build_opener(cookies_json)
        html, final_url, _ = self._request(opener, self.projects_url)
        if self._is_login_page(html, final_url):
            return KworkAuthResult(
                success=False,
                message="Kwork не принял cookies. Сессия не авторизована.",
                cookies_json=self._cookiejar_to_json(opener.cookie_jar),
            )
        return KworkAuthResult(
            success=True,
            message="Kwork-сессия валидна.",
            cookies_json=self._cookiejar_to_json(opener.cookie_jar),
        )

    def _authorize_with_credentials_sync(self, login: str, password: str) -> KworkAuthResult:
        opener = self._build_opener()
        login_html, _, _ = self._request(opener, self.login_url)
        login_state = self._extract_state_data(login_html)
        captcha_token_name = self._extract_captcha_token_name(login_state)

        payload: dict[str, Any] = {
            "action_after": "",
            "l_username": login.strip(),
            "l_password": password,
            "jlog": "1",
            "recaptcha_pass_token": "",
            "track_client_id": "false",
            "l_remember_me": "1",
            captcha_token_name: "",
        }

        response = self._post_login_request(opener, payload)
        if response.get("success"):
            return KworkAuthResult(
                success=True,
                message="Kwork-сессия валидна.",
                cookies_json=self._cookiejar_to_json(opener.cookie_jar),
            )

        if response.get("error_code") == 262:
            channel = "email" if response.get("email_mask") else "phone" if response.get("phone_mask") else None
            if not channel:
                return KworkAuthResult(False, "Kwork запросил двухфакторную авторизацию, но не сообщил канал.")

            if response.get("recaptcha_pass_token"):
                payload["recaptcha_pass_token"] = response["recaptcha_pass_token"]

            send_payload = dict(payload)
            send_payload["auth_code_action"] = f"send_{channel}"
            send_payload["auth_code_value"] = ""
            send_response = self._post_login_request(opener, send_payload)
            if send_response.get("error_code") not in (None, 262) and not send_response.get("success"):
                return self._failed_auth_result(send_response)

            return KworkAuthResult(
                success=False,
                message="Kwork запросил код подтверждения.",
                requires_two_factor=True,
                two_factor_channel=channel,
                two_factor_mask=response.get(f"{channel}_mask") or send_response.get(f"{channel}_mask"),
                login_payload=payload,
            )

        return self._failed_auth_result(response)

    def _complete_two_factor_auth_sync(
        self,
        login_payload: dict[str, Any],
        channel: str,
        code: str,
    ) -> KworkAuthResult:
        opener = self._build_opener()
        self._request(opener, self.login_url)
        payload = dict(login_payload)
        payload["auth_code_action"] = f"check_{channel}"
        payload["auth_code_value"] = code.strip()
        response = self._post_login_request(opener, payload)
        if response.get("success"):
            return KworkAuthResult(
                success=True,
                message="Kwork-сессия валидна.",
                cookies_json=self._cookiejar_to_json(opener.cookie_jar),
            )
        return self._failed_auth_result(response)

    def _failed_auth_result(self, response: dict[str, Any]) -> KworkAuthResult:
        message = str(response.get("error") or "Неизвестная ошибка Kwork.")
        if response.get("recaptcha_show"):
            message = (
                f"{message} Kwork запросил капчу. "
                "Автоматический логин сейчас невозможен, используйте cookies."
            )
        return KworkAuthResult(success=False, message=message)

    def _fetch_offer_context_sync(self, external_id: str, cookies_json: dict | list | None) -> dict[str, Any] | None:
        external_id = self._extract_external_id(external_id)
        if not external_id:
            return None

        opener = self._build_opener(cookies_json)
        candidate_urls = [
            urljoin(f"{self.base_url}/", f"new_offer?project={external_id}"),
            urljoin(f"{self.base_url}/", f"projects/{external_id}/view"),
            urljoin(f"{self.base_url}/", f"projects/{external_id}"),
        ]
        for candidate_url in candidate_urls:
            html, final_url, _ = self._request(opener, candidate_url)
            if self._is_login_page(html, final_url):
                return None

            state_data = self._extract_state_data(html)
            context = self._extract_offer_context(state_data, html, external_id, final_url)
            if context is not None:
                context["source_url"] = final_url
                return context
        return None

    def _create_custom_offer_sync(
        self,
        external_id: str,
        cookies_json: dict | list | None,
        description: str,
        offer_name: str | None,
        price: int | None,
        duration_days: int | None,
    ) -> KworkOfferResult:
        external_id = self._extract_external_id(external_id)
        if not external_id:
            return KworkOfferResult(False, "Некорректный ID проекта.")

        opener = self._build_opener(cookies_json)
        candidate_urls = [
            urljoin(f"{self.base_url}/", f"new_offer?project={external_id}"),
            urljoin(f"{self.base_url}/", f"projects/{external_id}/view"),
            urljoin(f"{self.base_url}/", f"projects/{external_id}"),
        ]
        context = None
        for candidate_url in candidate_urls:
            html, final_url, _ = self._request(opener, candidate_url)
            if self._is_login_page(html, final_url):
                return KworkOfferResult(False, "Kwork-сессия недействительна. Нужна повторная авторизация.")

            state_data = self._extract_state_data(html)
            context = self._extract_offer_context(state_data, html, external_id, final_url)
            if context is not None:
                context["source_url"] = final_url
                break
        if context is None:
            return KworkOfferResult(False, "Не удалось получить параметры проекта для отправки отклика.")
        if context.get("user_has_offer") is True:
            return KworkOfferResult(False, "По этому проекту у аккаунта уже есть отклик в Kwork.")
        if context.get("can_add_offer_status") is False:
            return KworkOfferResult(False, "Kwork сейчас не разрешает отправить отклик по этому проекту.")

        payload = {
            "wantId": context["want_id"],
            "offerType": "custom",
            "description": self._normalize_offer_description(
                description,
                minimum_length=self._to_int(context.get("comment_min_length")) or 150,
                maximum_length=self._to_int(context.get("comment_max_length")) or 2000,
            ),
            "kwork_duration": self._resolve_offer_duration(context, duration_days),
            "kwork_price": self._resolve_offer_price(context, price),
            "kwork_name": self._normalize_offer_name(offer_name or context.get("title") or f"Проект {external_id}"),
        }
        body, boundary = self._encode_multipart(payload)
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Origin": self.base_url,
            "Referer": str(context.get("source_url") or candidate_urls[0]),
            "X-Requested-With": "XMLHttpRequest",
        }
        response_body, _, status_code = self._request(
            opener,
            urljoin(f"{self.base_url}/", "api/offer/createoffer"),
            method="POST",
            data=body,
            headers=headers,
        )
        if status_code == 0:
            return KworkOfferResult(False, "Kwork не ответил на отправку отклика.")

        try:
            parsed = json.loads(response_body)
        except json.JSONDecodeError:
            return KworkOfferResult(False, "Kwork вернул неожиданный ответ при отправке отклика.")

        if parsed.get("status") == "error":
            return KworkOfferResult(
                False,
                str(parsed.get("response") or parsed.get("error") or "Kwork отклонил отклик."),
                parsed,
            )
        if parsed.get("error"):
            return KworkOfferResult(False, str(parsed.get("error")), parsed)
        return KworkOfferResult(True, "Отклик отправлен.", parsed)

    def _post_login_request(self, opener, payload: dict[str, Any]) -> dict[str, Any]:
        url = urljoin(f"{self.base_url}/", "api/user/login")
        base_headers = {
            "Referer": self.login_url,
            "X-Requested-With": "XMLHttpRequest",
        }
        attempts = [
            (
                urlencode(payload, doseq=True).encode("utf-8"),
                "application/x-www-form-urlencoded; charset=UTF-8",
            ),
            (
                json.dumps(payload).encode("utf-8"),
                "application/json;charset=utf-8",
            ),
        ]

        last_response: dict[str, Any] = {}
        for data, content_type in attempts:
            headers = dict(base_headers)
            headers["Content-Type"] = content_type
            body, _, _ = self._request(opener, url, method="POST", data=data, headers=headers)
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                continue
            last_response = parsed
            if parsed.get("success") or parsed.get("error_code") == 262:
                return parsed
            if parsed.get("error_code") and "логин" not in str(parsed.get("error", "")).lower():
                return parsed
        return last_response

    def _fetch_project_page(self, opener, url: str) -> dict[str, Any] | None:
        html, final_url, _ = self._request(opener, url)
        if self._is_login_page(html, final_url):
            return None

        state_data = self._extract_state_data(html)
        candidates = self._extract_orders_from_state_data(state_data, final_url)
        if candidates:
            for item in candidates:
                if item["url"] == final_url or item["external_id"] in final_url:
                    return item
            return candidates[0]

        title = self._first_match(html, [r"<h1[^>]*>(.*?)</h1>", r'<meta property="og:title" content="(.*?)"', r"<title>(.*?)</title>"])
        description = self._first_match(html, [r'<meta name="description" content="(.*?)"', r'<div[^>]+class="[^"]*description[^"]*"[^>]*>(.*?)</div>'])
        budget = self._first_match(html, [r"Бюджет[^0-9]{0,30}([0-9\s.,]+ ?[₽рубUSD$€]*)", r"Цена[^0-9]{0,30}([0-9\s.,]+ ?[₽рубUSD$€]*)"])
        external_id = self._extract_external_id(final_url)
        if not external_id or not title:
            return None

        return {
            "external_id": external_id,
            "title": title,
            "description": description,
            "budget": budget,
            "category": "",
            "url": final_url,
            "published_at": None,
            "source": "project_page",
        }

    def _extract_offer_context(
        self,
        state_data: dict[str, Any] | None,
        html: str,
        external_id: str,
        final_url: str,
    ) -> dict[str, Any] | None:
        if not isinstance(state_data, dict):
            return None

        offer_params = state_data.get("offerParams")
        want = state_data.get("want")
        if not isinstance(offer_params, dict):
            offer_params = state_data
        if not isinstance(want, dict):
            want = state_data.get("wantData")
        if not isinstance(want, dict):
            return None

        want_id = self._extract_external_id(str(offer_params.get("wantId") or want.get("id") or external_id)) or external_id
        price_limit = self._to_int(want.get("possiblePriceLimit")) or self._to_int(want.get("priceLimit"))
        durations = offer_params.get("durations")
        duration_candidates: list[int] = []
        if isinstance(durations, dict):
            source_durations = durations.get("basic") or durations.get("available") or []
            duration_candidates = [value for value in (self._to_int(item) for item in source_durations) if value]
        elif isinstance(durations, list):
            duration_candidates = [value for value in (self._to_int(item) for item in durations) if value]
        if not duration_candidates:
            duration_candidates = [value for value in (self._to_int(item) for item in want.get("availableDurations") or []) if value]
        if not duration_candidates:
            duration_candidates = [value for value in (self._to_int(item) for item in state_data.get("availableDurations") or []) if value]

        return {
            "external_id": want_id,
            "want_id": want_id,
            "title": self._clean(str(want.get("name") or self._first_match(html, [r"<title>(.*?)</title>"]))),
            "description": self._clean(str(want.get("description") or "")),
            "min_price": self._to_int(offer_params.get("customMinPrice")) or self._to_int(state_data.get("customMinPrice")),
            "max_price": self._to_int(offer_params.get("customMaxPrice"))
            or self._to_int(state_data.get("customMaxPrice"))
            or price_limit,
            "price_limit": price_limit,
            "max_days": self._to_int(want.get("max_days")),
            "duration_candidates": duration_candidates,
            "comment_min_length": self._to_int(state_data.get("commentMinLength"))
            or self._to_int(offer_params.get("commentMinLength"))
            or 150,
            "comment_max_length": self._to_int(state_data.get("commentMaxLength"))
            or self._to_int(offer_params.get("commentMaxLength"))
            or 2000,
            "can_add_offer_status": state_data.get("canAddOfferStatus"),
            "user_has_offer": state_data.get("userHasOffer"),
            "url": final_url,
        }

    def _extract_orders_from_state_data(self, state_data: Any, source_url: str) -> list[dict[str, Any]]:
        orders: dict[str, dict[str, Any]] = {}
        for item in self._walk(state_data):
            normalized = self._normalize_order(item, source_url)
            if not normalized:
                continue
            orders[normalized["external_id"]] = self._merge(orders.get(normalized["external_id"], {}), normalized)
        return list(orders.values())

    def _normalize_order(self, item: dict[str, Any], source_url: str) -> dict[str, Any] | None:
        url_value = self._pick(item, ["url", "projectUrl", "project_url", "wantUrl", "want_url", "href"])
        if url_value.startswith("/"):
            url_value = urljoin(f"{self.base_url}/", url_value.lstrip("/"))

        external_id = self._pick(item, ["external_id", "projectId", "project_id", "wantId", "want_id", "id"])
        external_id = external_id or self._extract_external_id(url_value or source_url)
        title = self._pick(item, ["title", "name", "projectTitle", "projectName", "wantTitle", "wantName"])
        description = self._pick(item, ["description", "desc", "text", "projectDescription", "wantDescription", "message"])
        budget = self._pick(item, ["budget", "price", "priceLimit", "price_limit", "amount", "sum"])
        category = self._pick(item, ["category", "categoryName", "category_name", "parentCategoryName", "rubricName"])
        published_at = self._pick(item, ["published_at", "publishedAt", "createDate", "createdAt", "dateCreate"])

        if not external_id or not title:
            return None
        if not description and not budget and "/projects/" not in (url_value or ""):
            return None

        return {
            "external_id": external_id,
            "title": title,
            "description": description,
            "budget": budget,
            "category": category,
            "url": url_value or source_url,
            "published_at": published_at,
            "source": "state_data",
        }

    def _extract_project_links(self, html: str) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for match in re.finditer(r'href="(/projects/\d+(?:/view)?)"', html):
            url = urljoin(f"{self.base_url}/", match.group(1).lstrip("/"))
            if url in seen:
                continue
            seen.add(url)
            result.append(url)
        return result

    def _extract_state_data(self, html: str) -> dict[str, Any] | None:
        marker = "window.stateData="
        start = html.find(marker)
        if start == -1:
            return None

        idx = start + len(marker)
        depth = 0
        in_string = False
        escaped = False
        end = -1
        while idx < len(html):
            char = html[idx]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
            else:
                if char == '"':
                    in_string = True
                elif char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        end = idx + 1
                        break
            idx += 1

        if end == -1:
            return None

        try:
            return json.loads(html[start + len(marker) : end])
        except json.JSONDecodeError:
            return None

    def _extract_captcha_token_name(self, state_data: dict[str, Any] | None) -> str:
        if isinstance(state_data, dict) and state_data.get("yandexSmartCaptchaToken"):
            return str(state_data["yandexSmartCaptchaToken"])
        return "smart-token"

    def _is_login_page(self, html: str, final_url: str) -> bool:
        return (
            urlparse(final_url).path.rstrip("/") == urlparse(self.login_url).path.rstrip("/")
            or '<auth-page mode="login">' in html
            or '"pageName":"login"' in html
        )

    def _merge(self, base: dict[str, Any], fresh: dict[str, Any]) -> dict[str, Any]:
        merged = dict(base)
        for key, value in fresh.items():
            if value not in (None, "", [], {}):
                merged[key] = value
        return merged

    def _walk(self, value: Any):
        if isinstance(value, dict):
            yield value
            for nested in value.values():
                yield from self._walk(nested)
        elif isinstance(value, list):
            for item in value:
                yield from self._walk(item)

    def _pick(self, item: dict[str, Any], keys: list[str]) -> str:
        for key in keys:
            value = item.get(key)
            if value in (None, False) or isinstance(value, (dict, list)):
                continue
            text = self._clean(str(value))
            if text:
                return text
        return ""

    def _first_match(self, html: str, patterns: list[str]) -> str:
        for pattern in patterns:
            match = re.search(pattern, html, flags=re.IGNORECASE | re.DOTALL)
            if not match:
                continue
            text = self._clean(match.group(1))
            if text:
                return text
        return ""

    def _extract_external_id(self, value: str | None) -> str:
        if not value:
            return ""
        match = re.search(r"/projects/(\d+)", value)
        if match:
            return match.group(1)
        text = self._clean(value)
        return text if text.isdigit() else ""

    def _clean(self, value: str) -> str:
        value = re.sub(r"<[^>]+>", " ", value)
        value = unescape(value)
        return re.sub(r"\s+", " ", value).strip()

    def _normalize_offer_name(self, value: str) -> str:
        cleaned = self._clean(value)
        if not cleaned:
            cleaned = "Индивидуальное решение по проекту"
        return cleaned[:70].strip()

    def _normalize_offer_description(self, value: str, *, minimum_length: int, maximum_length: int) -> str:
        raw_text = (value or "").replace("\r\n", "\n").replace("\r", "\n")
        raw_lines = [self._clean(line) for line in raw_text.split("\n")]
        cleaned = "\n".join(line for line in raw_lines if line).strip()
        if len(cleaned) < minimum_length:
            addition = (
                " Готов быстро включиться в работу, уточнить детали по шаблону, "
                "настроить логику генерации счетов и довести решение до рабочего результата."
            )
            cleaned = f"{cleaned}{addition}".strip()
        return cleaned[:maximum_length].strip()

    def _resolve_offer_price(self, context: dict[str, Any], preferred_price: int | None) -> int:
        min_price = self._to_int(context.get("min_price")) or 500
        max_price = self._to_int(context.get("max_price")) or self._to_int(context.get("price_limit")) or min_price
        if max_price < min_price:
            max_price = min_price

        candidate = preferred_price if isinstance(preferred_price, int) and preferred_price > 0 else max_price
        if candidate < min_price:
            return min_price
        if candidate > max_price:
            return max_price
        return candidate

    def _resolve_offer_duration(self, context: dict[str, Any], preferred_duration: int | None) -> int:
        duration_candidates = [value for value in context.get("duration_candidates", []) if isinstance(value, int) and value > 0]
        max_days = self._to_int(context.get("max_days"))

        if isinstance(preferred_duration, int) and preferred_duration > 0:
            candidate = preferred_duration
        elif max_days:
            candidate = max_days
        elif duration_candidates:
            candidate = duration_candidates[0]
        else:
            candidate = 3

        if max_days and candidate > max_days:
            candidate = max_days

        if duration_candidates:
            for duration in duration_candidates:
                if duration >= candidate:
                    return duration
            return duration_candidates[-1]
        return max(1, candidate)

    def _encode_multipart(self, fields: dict[str, Any]) -> tuple[bytes, str]:
        boundary = f"----CodexKwork{uuid4().hex}"
        lines: list[bytes] = []
        for key, value in fields.items():
            lines.append(f"--{boundary}\r\n".encode("utf-8"))
            lines.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
            lines.append(f"{value}\r\n".encode("utf-8"))
        lines.append(f"--{boundary}--\r\n".encode("utf-8"))
        return b"".join(lines), boundary

    def _to_int(self, value: Any) -> int | None:
        if value in (None, "", False):
            return None
        text = self._clean(str(value)).replace(" ", "").replace(",", ".")
        match = re.search(r"-?\d+(?:\.\d+)?", text)
        if not match:
            return None
        try:
            return int(float(match.group(0)))
        except ValueError:
            return None

    def _build_opener(self, cookies_json: dict | list | None = None):
        jar = CookieJar()
        self._load_cookies(jar, cookies_json)
        opener = build_opener(HTTPCookieProcessor(jar))
        opener.cookie_jar = jar
        opener.addheaders = [
            ("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"),
            ("Accept-Language", "ru-RU,ru;q=0.9,en;q=0.8"),
        ]
        return opener

    def _request(
        self,
        opener,
        url: str,
        *,
        method: str = "GET",
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[str, str, int]:
        request = Request(url=url, data=data, headers=headers or {}, method=method)
        try:
            response = opener.open(request, timeout=self.timeout_seconds)
            body = response.read().decode("utf-8", errors="ignore")
            return body, response.geturl(), getattr(response, "status", 200)
        except HTTPError as exc:
            return exc.read().decode("utf-8", errors="ignore"), exc.geturl(), exc.code
        except URLError:
            return "", url, 0

    def _load_cookies(self, jar: CookieJar, cookies_json: dict | list | None) -> None:
        if not cookies_json:
            return

        if isinstance(cookies_json, list):
            items = [item for item in cookies_json if isinstance(item, dict)]
        elif isinstance(cookies_json, dict):
            if "name" in cookies_json and "value" in cookies_json:
                items = [cookies_json]
            else:
                items = [{"name": key, "value": value} for key, value in cookies_json.items()]
        else:
            items = []

        for item in items:
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            domain = str(item.get("domain") or "kwork.ru")
            path = str(item.get("path") or "/")
            expires = item.get("expires")
            if isinstance(expires, str) and expires.isdigit():
                expires = int(expires)
            if not isinstance(expires, int):
                expires = None

            jar.set_cookie(
                Cookie(
                    version=0,
                    name=name,
                    value=str(item.get("value") or ""),
                    port=None,
                    port_specified=False,
                    domain=domain,
                    domain_specified=bool(domain),
                    domain_initial_dot=domain.startswith("."),
                    path=path,
                    path_specified=True,
                    secure=bool(item.get("secure", False)),
                    expires=expires,
                    discard=expires is None,
                    comment=None,
                    comment_url=None,
                    rest={"HttpOnly": item.get("httpOnly", False)},
                    rfc2109=False,
                )
            )

    def _cookiejar_to_json(self, jar: CookieJar) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for cookie in jar:
            result.append(
                {
                    "name": cookie.name,
                    "value": cookie.value,
                    "domain": cookie.domain,
                    "path": cookie.path,
                    "secure": cookie.secure,
                    "expires": cookie.expires,
                    "httpOnly": bool(cookie._rest.get("HttpOnly")),
                }
            )
        return result
