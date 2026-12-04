"""The web API's request logging never writes header values, query values or request bodies."""
import json
import logging

from starlette.requests import Request
from starlette.responses import Response

from jellynouncer import web_api


async def test_request_logging_keeps_secrets_out_of_the_log(caplog):
    body = json.dumps({"section": "jellyfin", "key": "api_key", "value": "jellyfin-key-1234"}).encode()
    scope = {
        "type": "http", "method": "PUT", "path": "/api/config", "query_string": b"current_password=hunter2",
        "headers": [(b"authorization", b"Bearer token-abc"), (b"content-type", b"application/json")],
        "client": ("192.168.1.5", 5000), "server": ("jellynouncer", 1985), "scheme": "http",
    }
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def call_next(request):
        return Response("ok")

    messages = []
    handler = logging.Handler(logging.DEBUG)
    handler.emit = lambda record: messages.append(record.getMessage())
    previous_level = web_api.logger.level
    web_api.logger.addHandler(handler)
    web_api.logger.setLevel(logging.DEBUG)
    try:
        await web_api.log_requests(Request(scope, receive), call_next)
    finally:
        web_api.logger.removeHandler(handler)
        web_api.logger.setLevel(previous_level)

    logged = "\n".join(messages)
    for secret in ("token-abc", "hunter2", "jellyfin-key-1234"):
        assert secret not in logged
    assert "authorization" in logged


async def test_an_answer_carries_its_request_id_but_not_how_long_it_took():
    scope = {"type": "http", "method": "GET", "path": "/api/health", "query_string": b"", "headers": [],
             "client": ("192.168.1.5", 5000), "server": ("jellynouncer", 1985), "scheme": "http"}

    async def receive():
        return {"type": "http.disconnect"}

    async def call_next(request):
        return Response("ok")

    response = await web_api.log_requests(Request(scope, receive), call_next)

    assert len(response.headers["x-request-id"]) == 16
    assert "x-process-time" not in response.headers
