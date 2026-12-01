"""HTTPS responses carry HSTS while ssl.hsts_enabled is on, for ssl.hsts_max_age seconds, and not otherwise; HTTP
responses never do; and HSTS is off by default."""
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from starlette.responses import Response

from jellynouncer import web_api
from jellynouncer.config_models import SSLConfig
from jellynouncer.security_middleware import SecurityHeadersMiddleware


async def response_headers(scheme: str):
    """The headers SecurityHeadersMiddleware, as the web interface sets it up, puts on a response over scheme."""
    [entry] = [entry for entry in web_api.app.user_middleware if entry.cls is SecurityHeadersMiddleware]
    middleware = SecurityHeadersMiddleware(None, **entry.kwargs)
    scope = {"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": [], "scheme": scheme,
             "server": ("jellynouncer", 9000), "client": ("192.168.1.5", 5000)}

    async def call_next(request):
        return Response("ok")

    return (await middleware.dispatch(Request(scope), call_next)).headers


@pytest.mark.parametrize("enabled, max_age, expected", [(True, 600, "max-age=600"), (True, 0, "max-age=0"),
                                                         (False, 600, None)])
async def test_https_responses_carry_hsts_as_the_ssl_settings_say(monkeypatch, enabled, max_age, expected):
    monkeypatch.setattr(web_api.web_service, "config",
                        SimpleNamespace(ssl=SimpleNamespace(hsts_enabled=enabled, hsts_max_age=max_age)))

    headers = await response_headers("https")

    assert headers.get("strict-transport-security") == expected


async def test_http_responses_never_carry_hsts(monkeypatch):
    monkeypatch.setattr(web_api.web_service, "config",
                        SimpleNamespace(ssl=SimpleNamespace(hsts_enabled=True, hsts_max_age=600)))

    headers = await response_headers("http")

    assert "strict-transport-security" not in headers


async def test_before_the_configuration_loads_no_response_carries_hsts(monkeypatch):
    monkeypatch.setattr(web_api.web_service, "config", None)

    headers = await response_headers("https")

    assert "strict-transport-security" not in headers


def test_hsts_is_off_by_default():
    assert SSLConfig().hsts_enabled is False
