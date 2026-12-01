"""The rate limiter and fail2ban key requests by the client address uvicorn resolved, which takes forwarding headers
from trusted proxies only; both services start uvicorn with those proxies; and the web app's security headers carry
its HSTS, while it is on, and its Content-Security-Policy."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import main
from jellynouncer import web_api
from jellynouncer.security_middleware import (DEFAULT_TRUSTED_PROXIES, Fail2BanMiddleware, RateLimitMiddleware,
                                               SecurityHeadersMiddleware, trusted_proxies)

INTERNET_CLIENT = ("203.0.113.7", 50000)
LAN_PROXY = ("192.168.1.10", 50000)


@pytest.fixture
async def middleware_tasks():
    """Cancels the cleanup loops the middlewares start, which run until cancelled."""
    yield
    tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def call(app, path, client, method="GET", headers=(), scheme="http"):
    """Sends one request to an ASGI app through uvicorn's proxy header handling, as uvicorn serves it, and returns
    the status, the response headers and the body."""
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": scheme,
        "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "client": client,
        "server": ("testserver", 443 if scheme == "https" else 80),
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers],
    }
    sent = []
    request_read = False
    response_done = asyncio.Event()

    async def receive():
        nonlocal request_read
        if not request_read:
            request_read = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await response_done.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            response_done.set()

    await ProxyHeadersMiddleware(app, trusted_hosts=trusted_proxies())(scope, receive, send)
    start = next(message for message in sent if message["type"] == "http.response.start")
    body = b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body")
    return start["status"], {name.decode(): value.decode() for name, value in start["headers"]}, body


async def test_a_forged_forwarding_header_does_not_reset_the_rate_limit(middleware_tasks):
    app = FastAPI()

    @app.get("/api/items")
    async def items():
        return {}

    app.add_middleware(RateLimitMiddleware, default_limit=2, window_seconds=60)

    statuses = [(await call(app, "/api/items", INTERNET_CLIENT, headers=[("X-Forwarded-For", f"198.51.100.{n}")]))[0]
                for n in range(3)]

    assert statuses == [200, 200, 429]


async def test_failed_sign_ins_ban_the_client_whatever_address_it_claims(tmp_path, middleware_tasks):
    app = FastAPI()

    @app.post("/api/auth/login")
    async def login():
        return JSONResponse({"detail": "Incorrect username or password"}, status_code=401)

    app.add_middleware(Fail2BanMiddleware, max_attempts=3, db_path=str(tmp_path / "fail2ban.db"))

    statuses = [(await call(app, "/api/auth/login", INTERNET_CLIENT, method="POST",
                            headers=[("X-Forwarded-For", f"198.51.100.{n}")]))[0] for n in range(4)]

    assert statuses == [401, 401, 401, 403]


async def test_the_ban_database_is_placed_where_the_path_points_when_the_first_request_arrives(tmp_path,
                                                                                                middleware_tasks):
    place = {}
    app = FastAPI()

    @app.get("/api/items")
    async def items():
        return {}

    app.add_middleware(Fail2BanMiddleware, db_path=lambda: place["path"])
    app.middleware_stack = app.build_middleware_stack()
    place["path"] = str(tmp_path / "data" / "fail2ban.db")

    status, _, _ = await call(app, "/api/items", INTERNET_CLIENT)

    assert status == 200
    assert (tmp_path / "data" / "fail2ban.db").is_file()


def test_the_web_app_keeps_its_ban_database_in_the_data_directory(monkeypatch, tmp_path):
    [entry] = [entry for entry in web_api.app.user_middleware if entry.cls is Fail2BanMiddleware]
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path))))

    assert entry.kwargs["db_path"]() == str(tmp_path / "fail2ban.db")


async def test_a_private_network_proxy_passes_on_the_address_it_was_reached_from():
    app = FastAPI()

    @app.get("/client")
    async def client(request: Request):
        return {"host": request.client.host}

    _, _, body = await call(app, "/client", LAN_PROXY, headers=[("X-Forwarded-For", "198.51.100.1, 203.0.113.9")])

    assert json.loads(body) == {"host": "203.0.113.9"}


def test_forwarded_allow_ips_replaces_the_default_proxies(monkeypatch):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    assert trusted_proxies() == DEFAULT_TRUSTED_PROXIES

    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.9.9.9")
    assert trusted_proxies() == "10.9.9.9"


def test_both_services_start_uvicorn_with_the_trusted_proxies(monkeypatch):
    runs = []
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    monkeypatch.delenv("JELLYNOUNCER_SUBPROCESS", raising=False)
    monkeypatch.setattr("uvicorn.run", lambda app, **options: runs.append((app, options)))
    monkeypatch.setattr("jellynouncer.utils.setup_logging", lambda *args: None)
    monkeypatch.setattr("jellynouncer.utils.setup_web_logging", lambda *args: None)
    monkeypatch.setattr(web_api, "listener_settings", lambda: {"port": 1985})

    launcher = main.ServiceLauncher()
    launcher.start_webhook_service()
    launcher.start_web_service()

    assert [(app, options["proxy_headers"], options["forwarded_allow_ips"]) for app, options in runs] == [
        ("jellynouncer.webhook_api:app", True, DEFAULT_TRUSTED_PROXIES),
        ("jellynouncer.web_api:app", True, DEFAULT_TRUSTED_PROXIES),
    ]


async def test_hsts_covers_this_host_only_and_the_policy_keeps_scripts_and_requests_on_the_page_origin(monkeypatch):
    monkeypatch.setattr(web_api.web_service, "config",
                        SimpleNamespace(ssl=SimpleNamespace(hsts_enabled=True, hsts_max_age=31536000)))
    app = FastAPI()

    @app.get("/")
    async def page():
        return {}

    app.add_middleware(SecurityHeadersMiddleware, hsts_header=web_api.hsts_header)

    _, headers, _ = await call(app, "/", INTERNET_CLIENT, scheme="https")

    policy = dict(directive.strip().split(" ", 1) for directive in headers["content-security-policy"].split(";"))
    assert headers["strict-transport-security"] == "max-age=31536000"
    assert headers["x-xss-protection"] == "0"
    assert (policy["script-src"], policy["connect-src"]) == ("'self'", "'self'")


def test_the_web_app_sends_the_default_policy_and_serves_no_interactive_docs():
    [security_headers] = [entry for entry in web_api.app.user_middleware if entry.cls is SecurityHeadersMiddleware]

    assert security_headers.kwargs["csp_policy"] is None
    assert (web_api.app.docs_url, web_api.app.redoc_url) == (None, None)
