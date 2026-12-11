from ai_org_insights.errors import ProviderHttpError
from ai_org_insights.http import HttpClient


def test_retries_server_errors_then_succeeds():
    attempts = {"count": 0}

    def transport(method, url, **kwargs):
        del method, url, kwargs
        attempts["count"] += 1
        if attempts["count"] < 3:
            return 500, {"error": "unavailable"}
        return 200, {"ok": True}

    slept = []
    client = HttpClient(transport=transport, sleep=slept.append, retries=4)
    assert client.request_json("GET", "https://example.test/v1", headers={}) == {"ok": True}
    assert attempts["count"] == 3
    assert slept == [1, 2]


def test_client_error_is_not_retried():
    attempts = {"count": 0}

    def transport(method, url, **kwargs):
        del method, url, kwargs
        attempts["count"] += 1
        return 400, {"error": "bad group_by"}

    client = HttpClient(transport=transport, sleep=lambda _seconds: None, retries=4)
    try:
        client.request_json("GET", "https://example.test/v1", headers={})
    except ProviderHttpError as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("expected ProviderHttpError")
    assert attempts["count"] == 1
