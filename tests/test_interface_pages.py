"""The built web interface gets index.html for every page path, so reloading or bookmarking any page works, while
a missing API path, asset or file stays a 404."""
import asyncio

import pytest
from starlette.applications import Starlette

from jellynouncer.web_api import InterfaceFiles

INDEX = b"<html>interface</html>"


async def get(app, path):
    """Sends one GET to an ASGI app as a server does, the request once and then a disconnect when the response is
    complete, and returns the status and the body."""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "headers": [],
             "client": ("127.0.0.1", 5000), "server": ("testserver", 80)}
    sent = []
    request_read = False
    response_complete = asyncio.Event()

    async def receive():
        nonlocal request_read
        if not request_read:
            request_read = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await response_complete.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            response_complete.set()

    await app(scope, receive, send)
    start = next(message for message in sent if message["type"] == "http.response.start")
    return start["status"], b"".join(message.get("body", b"") for message in sent
                                     if message["type"] == "http.response.body")


@pytest.fixture
def app(tmp_path):
    (tmp_path / "index.html").write_bytes(INDEX)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_bytes(b"console.log(1)")
    application = Starlette()
    application.mount("/", InterfaceFiles(directory=str(tmp_path), html=True))
    return application


@pytest.mark.parametrize("path", ["/", "/backups", "/notifications", "/config", "/logs", "/templates"])
async def test_every_page_path_gets_the_interface(app, path):
    assert await get(app, path) == (200, INDEX)


@pytest.mark.parametrize("path", ["/api/nothing", "/assets/missing.js", "/missing.png"])
async def test_a_missing_api_path_asset_or_file_is_not_found(app, path):
    status, _body = await get(app, path)

    assert status == 404


async def test_an_asset_that_exists_is_served(app):
    assert await get(app, "/assets/app.js") == (200, b"console.log(1)")
