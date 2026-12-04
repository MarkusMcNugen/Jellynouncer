"""The rate limiter and fail2ban key requests by the client address uvicorn resolved, which takes forwarding headers
from trusted proxies only; both services start uvicorn with those proxies; the web app's security headers carry
its HSTS, while it is on, and its Content-Security-Policy; and its trusted hosts are only hosts named."""
import asyncio
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import aiosqlite
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import main
from jellynouncer import web_api, webhook_api
from jellynouncer.security_middleware import (DEFAULT_TRUSTED_PROXIES, LOCAL_ONLY_REASON, WEBHOOK_CSP_POLICY,
                                               BodyLimitMiddleware, Fail2BanMiddleware, LocalUntilSignInMiddleware,
                                               RateLimitMiddleware, SecurityHeadersMiddleware, trusted_proxies)

INTERNET_CLIENT = ("203.0.113.7", 50000)
LAN_DEVICE = ("192.168.1.10", 50000)
LAN_DEVICE_IPV6 = ("fd12:3456:789a::5", 50000)
# A reverse proxy on a Docker bridge network beside the container
DOCKER_PROXY = ("172.18.0.5", 50000)
UNTRUSTED_CLIENTS = pytest.mark.parametrize("client", [INTERNET_CLIENT, LAN_DEVICE, LAN_DEVICE_IPV6],
                                            ids=["internet", "lan", "lan-ipv6"])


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


@UNTRUSTED_CLIENTS
async def test_a_forged_forwarding_header_does_not_reset_the_rate_limit(client, middleware_tasks):
    app = FastAPI()

    @app.get("/api/items")
    async def items():
        return {}

    app.add_middleware(RateLimitMiddleware, default_limit=2, window_seconds=60)

    statuses = [(await call(app, "/api/items", client, headers=[("X-Forwarded-For", f"198.51.100.{n}")]))[0]
                for n in range(3)]

    assert statuses == [200, 200, 429]


def sign_in_app():
    """An app with a route that counts against the default limit and a sign-in route with a limit of its own."""
    app = FastAPI()

    @app.get("/api/items")
    async def items():
        return {}

    @app.post("/api/auth/login")
    async def login():
        return {}

    app.add_middleware(RateLimitMiddleware, default_limit=300, window_seconds=60)
    return app


async def test_browsing_does_not_use_up_a_clients_sign_ins(middleware_tasks):
    app = sign_in_app()

    browsing = [(await call(app, "/api/items", INTERNET_CLIENT))[0] for _ in range(20)]
    sign_in, _, _ = await call(app, "/api/auth/login", INTERNET_CLIENT, method="POST")

    assert (browsing, sign_in) == ([200] * 20, 200)


async def test_a_route_with_a_limit_of_its_own_stops_at_that_limit(middleware_tasks):
    app = sign_in_app()

    statuses = [(await call(app, "/api/auth/login", INTERNET_CLIENT, method="POST"))[0] for _ in range(11)]
    browsing, _, _ = await call(app, "/api/items", INTERNET_CLIENT)

    assert (statuses, browsing) == ([200] * 10 + [429], 200)


@UNTRUSTED_CLIENTS
async def test_failed_sign_ins_ban_the_client_whatever_address_it_claims(client, tmp_path, middleware_tasks):
    app = FastAPI()

    @app.post("/api/auth/login")
    async def login():
        return JSONResponse({"detail": "Incorrect username or password"}, status_code=401)

    app.add_middleware(Fail2BanMiddleware, max_attempts=3, db_path=str(tmp_path / "fail2ban.db"))

    statuses = [(await call(app, "/api/auth/login", client, method="POST",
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


async def test_the_ban_database_keeps_refused_sign_ins_for_thirty_days_and_bans_until_they_end(tmp_path,
                                                                                              middleware_tasks):
    bans = Fail2BanMiddleware(FastAPI(), db_path=str(tmp_path / "fail2ban.db"))
    await bans._init_db()
    now = datetime.now(timezone.utc)
    async with aiosqlite.connect(bans.db_path) as db:
        await db.executemany("INSERT INTO failed_attempts (ip_address, endpoint, timestamp) "
                             "VALUES (?, '/api/auth/login', datetime('now', ?))",
                             [("198.51.100.1", "-31 days"), ("198.51.100.2", "-29 days")])
        await db.executemany("INSERT INTO ip_bans (ip_address, ban_end) VALUES (?, ?)",
                             [("198.51.100.3", (now - timedelta(minutes=1)).isoformat()),
                              ("198.51.100.4", (now + timedelta(minutes=1)).isoformat())])
        await db.commit()

    await bans._prune_database(now)

    async with aiosqlite.connect(bans.db_path) as db:
        attempts = await (await db.execute("SELECT ip_address FROM failed_attempts")).fetchall()
        banned = await (await db.execute("SELECT ip_address FROM ip_bans")).fetchall()
    assert (attempts, banned) == ([("198.51.100.2",)], [("198.51.100.4",)])


async def test_the_ban_database_keeps_the_start_of_a_long_user_agent(tmp_path, middleware_tasks):
    app = FastAPI()

    @app.post("/api/auth/login")
    async def login():
        return JSONResponse({"detail": "Incorrect username or password"}, status_code=401)

    app.add_middleware(Fail2BanMiddleware, db_path=str(tmp_path / "fail2ban.db"))

    await call(app, "/api/auth/login", INTERNET_CLIENT, method="POST", headers=[("User-Agent", "a" * 5000)])

    async with aiosqlite.connect(tmp_path / "fail2ban.db") as db:
        stored = await (await db.execute("SELECT user_agent FROM failed_attempts")).fetchall()
    assert stored == [("a" * 256,)]


def test_the_web_app_keeps_its_ban_database_in_the_data_directory(monkeypatch, tmp_path):
    [entry] = [entry for entry in web_api.app.user_middleware if entry.cls is Fail2BanMiddleware]
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path))))

    assert entry.kwargs["db_path"]() == str(tmp_path / "fail2ban.db")


def client_address_app():
    """An app that answers with the client address it was given."""
    app = FastAPI()

    @app.get("/client")
    async def client(request: Request):
        return {"host": request.client.host}

    return app


async def test_a_proxy_on_a_docker_network_passes_on_the_address_it_was_reached_from():
    _, _, body = await call(client_address_app(), "/client", DOCKER_PROXY,
                            headers=[("X-Forwarded-For", "198.51.100.1, 203.0.113.9")])

    assert json.loads(body) == {"host": "203.0.113.9"}


@pytest.mark.parametrize("client", [LAN_DEVICE, LAN_DEVICE_IPV6], ids=["lan", "lan-ipv6"])
async def test_a_device_on_the_lan_keeps_its_own_address_whatever_it_claims(client):
    _, _, body = await call(client_address_app(), "/client", client, headers=[("X-Forwarded-For", "203.0.113.9")])

    assert json.loads(body) == {"host": client[0]}


async def test_a_proxy_at_a_lan_address_is_trusted_once_forwarded_allow_ips_names_it(monkeypatch):
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", LAN_DEVICE[0])

    _, _, body = await call(client_address_app(), "/client", LAN_DEVICE, headers=[("X-Forwarded-For", "203.0.113.9")])

    assert json.loads(body) == {"host": "203.0.113.9"}


def test_forwarded_allow_ips_replaces_the_default_proxies(monkeypatch):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    assert trusted_proxies() == DEFAULT_TRUSTED_PROXIES

    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.9.9.9")
    assert trusted_proxies() == "10.9.9.9"


def test_both_services_start_uvicorn_with_the_trusted_proxies_and_no_server_header(monkeypatch):
    runs = []
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    monkeypatch.delenv("JELLYNOUNCER_SUBPROCESS", raising=False)
    monkeypatch.setattr("uvicorn.run", lambda app, **options: runs.append((app, options)))
    monkeypatch.setattr("jellynouncer.utils.setup_logging", lambda *args: None)
    monkeypatch.setattr("jellynouncer.utils.setup_web_logging", lambda *args, **options: None)
    monkeypatch.setattr(web_api, "listener_settings", lambda: {"port": 1985})

    level, directory = main.logging_settings()
    main.start_webhook_service(level, directory)
    main.start_web_service(level, directory)

    assert [(app, options["proxy_headers"], options["forwarded_allow_ips"], options["server_header"])
            for app, options in runs] == [
        ("jellynouncer.webhook_api:app", True, DEFAULT_TRUSTED_PROXIES, False),
        ("jellynouncer.web_api:app", True, DEFAULT_TRUSTED_PROXIES, False),
    ]


async def test_hsts_covers_this_host_only_and_the_policy_keeps_scripts_styles_fonts_and_requests_on_the_page_origin(
        monkeypatch):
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
    assert (policy["script-src"], policy["style-src"], policy["font-src"], policy["connect-src"]) == (
        "'self'", "'self' 'unsafe-inline'", "'self' data:", "'self'")


async def test_another_sites_window_cannot_reach_a_page_nor_load_what_it_answers():
    app = FastAPI()

    @app.get("/")
    async def page():
        return {}

    app.add_middleware(SecurityHeadersMiddleware)

    _, headers, _ = await call(app, "/", INTERNET_CLIENT)

    assert (headers["cross-origin-opener-policy"], headers["cross-origin-resource-policy"],
            headers["x-permitted-cross-domain-policies"]) == ("same-origin", "same-origin", "none")
    assert "cross-origin-embedder-policy" not in headers


def test_the_webhook_service_serves_no_interactive_docs_or_schema_and_lets_a_browser_run_nothing():
    [headers] = [entry for entry in webhook_api.app.user_middleware if entry.cls is SecurityHeadersMiddleware]

    assert (webhook_api.app.docs_url, webhook_api.app.redoc_url, webhook_api.app.openapi_url) == (None, None, None)
    assert headers.kwargs["csp_policy"] == WEBHOOK_CSP_POLICY
    assert WEBHOOK_CSP_POLICY.startswith("default-src 'none'")


def test_the_web_interface_serves_no_notes_from_its_public_folder():
    public = Path(__file__).resolve().parents[1] / "web" / "public"

    assert [path.name for path in public.iterdir() if path.suffix in (".md", ".txt")] == []


def test_the_bundle_report_is_written_outside_the_served_files():
    config = (Path(__file__).resolve().parents[1] / "web" / "vite.config.js").read_text(encoding="utf-8")

    [report] = re.findall(r"filename: '([^']+)'", config)
    assert not report.startswith(("dist/", "./dist/"))


def test_the_page_loads_nothing_from_another_site():
    page = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")

    assert re.findall(r"(?:href|src)=\"(https?://[^\"]+)\"", page) == []


async def test_api_answers_are_never_cached_and_pages_are_checked_again():
    app = FastAPI()

    @app.get("/api/config")
    async def config():
        return {}

    @app.get("/page")
    async def page():
        return HTMLResponse("<p>page</p>")

    @app.get("/api/own")
    async def own():
        return JSONResponse({}, headers={"Cache-Control": "max-age=60"})

    app.add_middleware(SecurityHeadersMiddleware)

    caching = [(await call(app, path, INTERNET_CLIENT))[1].get("cache-control")
               for path in ("/api/config", "/page", "/api/own")]

    assert caching == ["no-store", "no-cache", "max-age=60"]


def test_the_web_app_sends_the_default_policy_and_serves_no_interactive_docs():
    [security_headers] = [entry for entry in web_api.app.user_middleware if entry.cls is SecurityHeadersMiddleware]

    assert security_headers.kwargs["csp_policy"] is None
    assert (web_api.app.docs_url, web_api.app.redoc_url) == (None, None)


@pytest.mark.parametrize("origins, allowed, credentials", [
    ("*", ["*"], False),
    ("https://a.example, https://b.example", ["https://a.example", "https://b.example"], True),
    (None, ["http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:3000", "http://127.0.0.1:5173"], True),
])
def test_a_wildcard_origin_never_carries_credentials(monkeypatch, origins, allowed, credentials):
    if origins is None:
        monkeypatch.delenv("JELLYNOUNCER_ALLOWED_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("JELLYNOUNCER_ALLOWED_ORIGINS", origins)

    options = web_api.cors_options()

    assert (options["allow_origins"], options["allow_credentials"]) == (allowed, credentials)


@pytest.mark.parametrize("production, hosts, trusted", [
    (None, "jellynouncer.example.com", []),
    ("1", None, []),
    ("1", " , ", []),
    ("1", "jellynouncer.example.com, 192.0.2.10", ["jellynouncer.example.com", "192.0.2.10"]),
])
def test_the_trusted_hosts_are_the_hosts_named_while_production_is_set(monkeypatch, production, hosts, trusted):
    for name, value in (("JELLYNOUNCER_PRODUCTION", production), ("JELLYNOUNCER_ALLOWED_HOSTS", hosts)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)

    assert web_api.trusted_hosts() == trusted


# An address public on the internet; the documentation ranges INTERNET_CLIENT uses are not
PUBLIC_CLIENT = ("8.8.8.8", 50000)


def local_only_app(sign_in):
    """An app behind LocalUntilSignInMiddleware with an API route, a page and the health route, whose sign-in setting
    reads as sign_in, or raises it when it is an exception."""
    app = FastAPI()

    @app.get("/api/items")
    async def items():
        return {"items": []}

    @app.get("/api/health")
    async def health():
        return {"status": "healthy"}

    @app.get("/page")
    async def page():
        return HTMLResponse("<p>page</p>")

    async def sign_in_on():
        if isinstance(sign_in, Exception):
            raise sign_in
        return sign_in

    app.add_middleware(LocalUntilSignInMiddleware, sign_in_on=sign_in_on)
    return app


async def test_a_public_client_is_refused_while_sign_in_is_off():
    app = local_only_app(False)

    api_status, _, api_body = await call(app, "/api/items", PUBLIC_CLIENT)
    page_status, page_headers, page_body = await call(app, "/page", PUBLIC_CLIENT)

    assert (api_status, json.loads(api_body)) == (403, {"detail": LOCAL_ONLY_REASON})
    assert (page_status, page_headers["content-type"].split(";")[0]) == (403, "text/html")
    assert b"Sign-in is off" in page_body


@pytest.mark.parametrize("host", ["127.0.0.1", "192.168.1.10", "10.0.0.5", "172.18.0.5", "100.101.102.103",
                                  "fd12:3456:789a::5", "::1", "fe80::1", "::ffff:192.168.1.10", "testclient"])
async def test_a_client_that_is_not_public_is_answered_while_sign_in_is_off(host):
    status, _, _ = await call(local_only_app(False), "/api/items", (host, 50000))

    assert status == 200


async def test_a_public_client_is_answered_once_sign_in_is_on():
    status, _, _ = await call(local_only_app(True), "/api/items", PUBLIC_CLIENT)

    assert status == 200


async def test_the_health_route_is_answered_to_anyone():
    status, _, _ = await call(local_only_app(False), "/api/health", PUBLIC_CLIENT)

    assert status == 200


async def test_a_public_client_is_refused_when_the_sign_in_setting_cannot_be_read():
    app = local_only_app(sqlite3.OperationalError("database is locked"))

    status, _, _ = await call(app, "/api/items", PUBLIC_CLIENT)

    assert status == 403


async def test_sign_in_counts_as_on_only_when_the_security_settings_say_so(monkeypatch):
    seen = []
    for enabled in (True, False):
        async def settings(enabled=enabled):
            return {"auth_enabled": enabled, "require_webhook_auth": False}

        monkeypatch.setattr(web_api.web_service, "web_db", SimpleNamespace(get_security_settings=settings))
        seen.append(await web_api.sign_in_is_on())
    monkeypatch.setattr(web_api.web_service, "web_db", None)
    seen.append(await web_api.sign_in_is_on())

    assert seen == [True, False, False]


def test_the_web_app_answers_only_local_clients_until_sign_in_is_on_inside_the_security_middleware():
    innermost = web_api.app.user_middleware[-1]

    assert (innermost.cls, innermost.kwargs["sign_in_on"]) == (LocalUntilSignInMiddleware, web_api.sign_in_is_on)


def body_app():
    """An app behind a 1,000-byte body limit that answers with how many body bytes it read, and records that it ran."""
    app = FastAPI()
    app.state.ran = False

    @app.post("/echo")
    async def echo(request: Request):
        request.app.state.ran = True
        return {"bytes": len(await request.body())}

    @app.get("/echo")
    async def read():
        return {"bytes": 0}

    app.add_middleware(BodyLimitMiddleware, limit=1000)
    return app


async def send_body(app, chunks, declared=None, method="POST"):
    """Sends one request to /echo whose body arrives in chunks, with a Content-Length when declared is given, and
    returns the status, the response body and how many chunks were taken."""
    headers = [(b"content-type", b"application/json")]
    if declared is not None:
        headers.append((b"content-length", str(declared).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": "/echo", "raw_path": b"/echo", "query_string": b"", "root_path": "", "client": INTERNET_CLIENT,
             "server": ("testserver", 80), "headers": headers}
    taken = 0
    sent = []
    response_done = asyncio.Event()

    async def receive():
        nonlocal taken
        if taken < len(chunks):
            taken += 1
            return {"type": "http.request", "body": chunks[taken - 1], "more_body": taken < len(chunks)}
        await response_done.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            response_done.set()

    await app(scope, receive, send)
    start = next(message for message in sent if message["type"] == "http.response.start")
    body = b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body")
    return start["status"], body, taken


async def test_a_declared_body_over_the_limit_is_refused_before_the_application_reads_any_of_it():
    app = body_app()

    status, body, taken = await send_body(app, [b"x" * 2000], declared=2000)

    assert (status, taken, app.state.ran) == (413, 0, False)
    assert json.loads(body) == {"detail": "The request body is larger than 1000 bytes"}


async def test_a_streamed_body_is_refused_as_soon_as_it_passes_the_limit():
    app = body_app()

    status, _, taken = await send_body(app, [b"x" * 400] * 5)

    assert (status, taken, app.state.ran) == (413, 3, False)


@pytest.mark.parametrize("chunks, declared", [([b"x" * 300] * 3, None), ([b"x" * 1000], 1000)],
                         ids=["streamed", "declared"])
async def test_a_body_within_the_limit_reaches_the_application_whole(chunks, declared):
    status, body, _ = await send_body(body_app(), chunks, declared=declared)

    assert (status, json.loads(body)) == (200, {"bytes": sum(map(len, chunks))})


async def test_a_request_without_a_body_passes_the_limit():
    status, _, _ = await send_body(body_app(), [b""], method="GET")

    assert status == 200


def test_both_services_refuse_a_body_over_the_limit_before_any_other_middleware_reads_it():
    assert web_api.app.user_middleware[0].cls is BodyLimitMiddleware
    assert webhook_api.app.user_middleware[0].cls is BodyLimitMiddleware
