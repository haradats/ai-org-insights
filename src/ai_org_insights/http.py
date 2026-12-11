"""Small JSON HTTP client with retries. Tests inject a transport."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import requests

from ai_org_insights.errors import ProviderHttpError

Transport = Callable[..., tuple[int, Any]]


class HttpClient:
    def __init__(
        self,
        *,
        timeout: int = 30,
        retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
        transport: Transport | None = None,
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.sleep = sleep
        self.transport = transport or _requests_transport

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: list[tuple[str, str]] | None = None,
        json_body: Any = None,
    ) -> Any:
        attempt = 0
        last_error: Exception | None = None
        while attempt < self.retries:
            attempt += 1
            try:
                status, payload = self.transport(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json_body=json_body,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self.retries:
                    break
                self.sleep(2 ** (attempt - 1))
                continue
            if status == 429 or 500 <= status < 600:
                last_error = ProviderHttpError(
                    _http_message(method, url, status, payload),
                    status_code=status,
                )
                if attempt >= self.retries:
                    break
                self.sleep(2 ** (attempt - 1))
                continue
            if status >= 400:
                raise ProviderHttpError(
                    _http_message(method, url, status, payload),
                    status_code=status,
                )
            if not isinstance(payload, (dict, list)):
                raise ProviderHttpError(
                    f"expected JSON object from {method} {url}",
                    status_code=status,
                )
            return payload
        if isinstance(last_error, ProviderHttpError):
            raise last_error
        raise ProviderHttpError(f"{method} {url} failed: {last_error}")


def _requests_transport(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    params: list[tuple[str, str]] | None,
    json_body: Any,
    timeout: int,
) -> tuple[int, Any]:
    response = requests.request(
        method,
        url,
        headers=headers,
        params=params,
        json=json_body,
        timeout=timeout,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = response.text[:300]
    return response.status_code, payload


def _http_message(method: str, url: str, status: int, payload: Any) -> str:
    body = payload if isinstance(payload, str) else str(payload)
    body = body.replace("\n", " ")[:300]
    return f"HTTP {status} for {method} {url}: {body}"
