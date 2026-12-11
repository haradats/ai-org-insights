"""In-memory HTTP client for provider tests."""

from __future__ import annotations


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request_json(self, method, url, *, headers, params=None, json_body=None):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "params": list(params or []),
                "json": json_body,
            }
        )
        result = self.handler(self.calls[-1])
        if isinstance(result, Exception):
            raise result
        return result
