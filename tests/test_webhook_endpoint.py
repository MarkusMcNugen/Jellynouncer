"""A webhook body that is not a webhook object (not JSON, a JSON array, an object missing its required fields) is
refused with a 400, not answered with a 500."""
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from jellynouncer import webhook_api


def webhook_request(body):
    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/webhook", "headers": [],
                    "client": ("192.0.2.10", 40000)}, receive)


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'{"Name": "No ItemId"}', b"\xff\xfe"])
async def test_a_body_that_is_not_a_webhook_object_is_refused_with_400(web_db, monkeypatch, body):
    monkeypatch.setattr(webhook_api, "webhook_auth_db", web_db)
    monkeypatch.setattr(webhook_api, "webhook_service", SimpleNamespace(logger=logging.getLogger("webhook-test")))

    with pytest.raises(HTTPException) as refused:
        await webhook_api.receive_webhook(webhook_request(body))

    assert refused.value.status_code == 400
