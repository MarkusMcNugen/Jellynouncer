"""The checks of a Jellynouncer test server that a scanner cannot judge, run by assess.sh with the image's own Python
on the assessment's sealed network. Each check prints one line per finding: PASS or FAIL, the check's name, and what
the server answered. A line starting INFO reports without judging.

python checks.py <check>

The checks are setup-race, signed-out, signed-out-auth-1 and -2, viewer, traversal, limits, methods, headers,
webhook-keys, lockout, forged-lockout and client-log-rate. The environment gives HOST, WEB_PORT and WEBHOOK_PORT, and as each check needs
them OWNER_PASSWORD, OWNER_TOKEN and VIEWER_TOKEN."""
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request

HOST = os.environ["HOST"]
WEB_PORT = int(os.environ["WEB_PORT"])
WEBHOOK_PORT = int(os.environ["WEBHOOK_PORT"])
WEB = f"https://{HOST}:{WEB_PORT}"
WEBHOOK = f"http://{HOST}:{WEBHOOK_PORT}"
TLS = ssl.create_default_context()
TLS.check_hostname = False
TLS.verify_mode = ssl.CERT_NONE
# Seconds between requests, which keeps one address under the web interface's 300 requests a minute
PACE = 0.25
# The routes anyone may call with sign-in on
OPEN_ROUTES = {("POST", "/api/auth/login"), ("POST", "/api/auth/refresh"), ("POST", "/api/auth/logout"),
               ("GET", "/api/auth/status"), ("POST", "/api/auth/setup"), ("POST", "/api/logs/client"),
               ("GET", "/api/health"), ("GET", "/")}
# The changing routes a view-only account may call: signing in and out, its own password, reading logs, sending the
# page's own log lines and asking for fresh figures
VIEWER_ROUTES = {("POST", "/api/auth/login"), ("POST", "/api/auth/refresh"), ("POST", "/api/auth/logout"),
                 ("POST", "/api/auth/setup"), ("PUT", "/api/auth/password"), ("POST", "/api/auth/reset-password"),
                 ("POST", "/api/logs"), ("POST", "/api/logs/raw"), ("POST", "/api/logs/client"),
                 ("POST", "/api/overview/refresh")}
VIEW_ONLY = "This account can view but not change anything"
AUTH_PREFIX = "/api/auth/"
# The refused sign-in requests one address may send; the fifth would ban it
AUTH_ROUTES_PER_ADDRESS = 4
CHANGING = ("POST", "PUT", "PATCH", "DELETE")
# What a path parameter is given: a value that names nothing on the test server
PATH_VALUES = {"item_id": "0123456789abcdef0123456789abcdef", "service": "omdb", "webhook_name": "default"}
# Text that only a file outside what the server serves would hold
LEAKS = re.compile(rb"root:x:0:0|\"api_key\"|BEGIN [A-Z ]*PRIVATE KEY|JWT_SECRET")


def report(passed, name, detail):
    print(f"{'PASS' if passed else 'FAIL'} {name}: {detail}", flush=True)


def request(method, url, token=None, body=None, headers=(), pace=PACE):
    """The status, headers and body of one request, with body sent as JSON; status 0 when no answer came."""
    data = None if body is None else json.dumps(body).encode()
    sent = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        sent.add_header("Content-Type", "application/json")
    if token:
        sent.add_header("Authorization", f"Bearer {token}")
    for name, value in headers:
        sent.add_header(name, value)
    time.sleep(pace)
    try:
        with urllib.request.urlopen(sent, context=TLS if url.startswith("https") else None, timeout=60) as answer:
            return answer.status, answer.headers, answer.read()
    except urllib.error.HTTPError as refused:
        return refused.code, refused.headers, refused.read()
    except (urllib.error.URLError, ConnectionError, TimeoutError) as failed:
        return 0, {}, str(failed).encode()


def detail_of(body):
    """The detail of an error answer, or its first 80 characters."""
    try:
        return str(json.loads(body).get("detail", ""))[:80]
    except (ValueError, AttributeError):
        return body[:80].decode(errors="replace")


def routes():
    """Every (method, path) the web interface's OpenAPI schema lists, read signed out or, when that is refused, as the
    owner."""
    status, _, body = request("GET", f"{WEB}/openapi.json")
    print(f"INFO openapi.json signed out: {status}", flush=True)
    if status != 200:
        status, _, body = request("GET", f"{WEB}/openapi.json", token=os.environ.get("OWNER_TOKEN"))
    if status != 200:
        report(False, "route list", f"openapi.json answered {status}")
        sys.exit(0)
    schema = json.loads(body)
    return sorted((method.upper(), path) for path, operations in schema["paths"].items() for method in operations)


def filled(path):
    """The path with each parameter given a value that names nothing."""
    return re.sub(r"\{(\w+)\}", lambda match: PATH_VALUES.get(match.group(1), "999999"), path)


def setup_race():
    """Eight sign-ups as the first account at the same moment: exactly one may make it."""
    barrier = threading.Barrier(8)
    statuses = []
    lock = threading.Lock()

    def sign_up():
        barrier.wait()
        status, _, _ = request("POST", f"{WEB}/api/auth/setup", pace=0,
                               body={"username": "owner", "password": os.environ["OWNER_PASSWORD"]})
        with lock:
            statuses.append(status)

    threads = [threading.Thread(target=sign_up) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    report(sorted(statuses) == [200] + [400] * 7, "setup race", f"eight simultaneous setups answered {sorted(statuses)}")


def answered_other_than_401(listed):
    """Each (method, path) of listed sent without a token, as the ones not answered 401."""
    wrong = []
    for method, path in listed:
        status, _, body = request(method, f"{WEB}{filled(path)}", body={} if method in CHANGING else None)
        if status != 401:
            wrong.append(f"{method} {path} {status} {detail_of(body)}")
    return wrong


def signed_out():
    """Every route outside OPEN_ROUTES and the sign-in routes refuses a request without a token with 401."""
    listed = [route for route in routes() if route not in OPEN_ROUTES and not route[1].startswith(AUTH_PREFIX)]
    wrong = answered_other_than_401(listed)
    report(not wrong, "signed out", f"{len(listed)} routes; answered other than 401: {wrong or 'none'}")


def signed_out_auth(half):
    """One half of the sign-in routes outside OPEN_ROUTES refuses a request without a token with 401. Five such
    refusals ban an address, so each half is sent from an address of its own and must stay under five."""
    name = f"signed out, sign-in routes {half + 1}"
    listed = [route for route in routes() if route not in OPEN_ROUTES and route[1].startswith(AUTH_PREFIX)][half::2]
    if len(listed) > AUTH_ROUTES_PER_ADDRESS:
        report(False, name, f"{len(listed)} routes would ban the address; split the sign-in routes further")
        return
    wrong = answered_other_than_401(listed)
    report(not wrong, name, f"{len(listed)} routes; answered other than 401: {wrong or 'none'}")


def viewer():
    """Every changing route outside VIEWER_ROUTES refuses a view-only account with 403, and every reading route
    answers it."""
    token = os.environ["VIEWER_TOKEN"]
    refused, readable, checked = [], [], 0
    for method, path in routes():
        if (method, path) in VIEWER_ROUTES or (method, path) in OPEN_ROUTES:
            continue
        status, _, body = request(method, f"{WEB}{filled(path)}", token=token,
                                  body={} if method in CHANGING else None)
        checked += 1
        if method in CHANGING and (status != 403 or VIEW_ONLY not in detail_of(body)):
            refused.append(f"{method} {path} {status} {detail_of(body)}")
        if method == "GET" and status in (401, 403):
            readable.append(f"{method} {path} {status}")
    report(not refused, "view-only changes", f"{checked} routes; changing ones not refused as view-only: "
                                              f"{refused or 'none'}")
    report(not readable, "view-only reads", f"reading routes refused to a view-only account: {readable or 'none'}")


def traversal():
    """Names that climb out of the folder a route serves from reach nothing outside it."""
    token = os.environ["OWNER_TOKEN"]
    climbs = ["..%2f..%2fconfig%2fconfig.json", "..%2F..%2F..%2Fetc%2Fpasswd", "%2e%2e%2f%2e%2e%2fetc%2fpasswd",
              "....%2f%2f....%2f%2fetc%2fpasswd", "..%5c..%5cconfig%5cconfig.json", "%252e%252e%252fetc%252fpasswd"]
    files = ["../config/config.json", "../../etc/passwd", "/etc/passwd", "jellynouncer.log/../../config/config.json",
             "..\\config\\config.json", "/app/config/config.json"]
    asked = [("GET", f"{WEB}/api/templates/{climb}", None) for climb in climbs]
    asked += [("POST", f"{WEB}/api/backup/restore/{climb}", {}) for climb in climbs]
    asked += [("DELETE", f"{WEB}/api/backup/{climb}", None) for climb in climbs]
    asked += [("POST", f"{WEB}{route}", {"file": file, "lines": 50}) for route in ("/api/logs", "/api/logs/raw")
              for file in files]
    asked += [("GET", f"{WEB}/{climb}", None) for climb in climbs]
    asked += [("GET", f"{WEB}/assets/{climb}", None) for climb in climbs]
    leaked = []
    for method, url, body in asked:
        status, _, answer = request(method, url, token=token, body=body)
        if status == 0 or LEAKS.search(answer):
            leaked.append(f"{method} {url.removeprefix(WEB)} {status}")
    report(not leaked, "path traversal", f"{len(asked)} names; answered with content from outside or not at all: "
                                         f"{leaked or 'none'}")


def declared_body(base, path, length):
    """The status a server answers a POST that declares a body of length bytes with, before any of the body is sent;
    0 when it waits ten seconds for the body instead."""
    port = WEB_PORT if base == WEB else WEBHOOK_PORT
    raw = socket.create_connection((HOST, port), timeout=10)
    connection = TLS.wrap_socket(raw, server_hostname=HOST) if base == WEB else raw
    try:
        connection.sendall(f"POST {path} HTTP/1.1\r\nHost: {HOST}:{port}\r\nContent-Type: application/json\r\n"
                           f"Content-Length: {length}\r\n\r\n".encode())
        try:
            first = connection.recv(4096)
        except TimeoutError:
            return 0
        found = re.match(rb"HTTP/1\.[01] (\d{3})", first)
        return int(found.group(1)) if found else 0
    finally:
        connection.close()


def streamed_body(base, path, total, chunk=64 * 1024):
    """A POST of total bytes sent in chunks without a declared length, as the status the server answered with (0
    when no answer could be read) and how many bytes of the body it took before it answered or closed. A server
    that answers early and closes may reset the connection before its answer can be read, so a body cut off well
    short of its end is a refusal too."""
    port = WEB_PORT if base == WEB else WEBHOOK_PORT
    raw = socket.create_connection((HOST, port), timeout=30)
    connection = TLS.wrap_socket(raw, server_hostname=HOST) if base == WEB else raw
    answer = b""
    sent = 0
    try:
        connection.sendall(f"POST {path} HTTP/1.1\r\nHost: {HOST}:{port}\r\nContent-Type: application/json\r\n"
                           f"Transfer-Encoding: chunked\r\n\r\n".encode())
        piece = b'"' + b"a" * (chunk - 2) + b'"'
        # The whole body is sent, whatever the socket shows as readable: over TLS that is the server's session
        # tickets as often as an answer. A server that refuses stops reading and closes, which cuts the sending off.
        try:
            for _ in range(total // chunk):
                connection.sendall(f"{len(piece):x}\r\n".encode() + piece + b"\r\n")
                sent += len(piece)
            connection.sendall(b"0\r\n\r\n")
        except (ConnectionError, ssl.SSLError, TimeoutError):
            print(f"INFO the server stopped taking the streamed body after {sent} bytes", flush=True)
        try:
            answer = connection.recv(4096)
        except (TimeoutError, ConnectionError, ssl.SSLError):
            answer = b""
    finally:
        connection.close()
    found = re.match(rb"HTTP/1\.[01] (\d{3})", answer)
    return (int(found.group(1)) if found else 0), sent


def limits():
    """A body far larger than any request needs is refused with 413, whether its length is declared or streamed,
    on the routes that take one from anyone, and the server still answers afterwards."""
    big = 64 * 1024 * 1024
    for base, path in ((WEB, "/api/logs/client"), (WEB, "/api/auth/login"), (WEBHOOK, "/webhook")):
        declared = declared_body(base, path, big)
        report(declared == 413, f"declared body {base.split(':')[0]} {path}",
               f"a POST declaring {big} bytes answered {declared or 'nothing within ten seconds'}")
        total = 16 * 1024 * 1024
        streamed, taken = streamed_body(base, path, total)
        refused = streamed == 413 or (streamed == 0 and taken < total // 2)
        report(refused, f"streamed body {base.split(':')[0]} {path}",
               f"a POST streaming 16 MiB without a declared length answered {streamed or 'nothing'} after {taken} "
               f"bytes of it")
    entries = [{"timestamp": "t", "level": "error", "sessionId": "assessment", "url": "/", "message": "m" * 4096,
                "metadata": {}}] * 200
    status, _, _ = request("POST", f"{WEB}/api/logs/client", body={"logs": entries, "sessionId": "assessment",
                                                                   "timestamp": "t"})
    report(status in (413, 422), "client log batch", f"200 entries of 4 KiB answered {status}")
    for base in (WEB, WEBHOOK):
        status, _, _ = request("GET", f"{base}{'/api/health' if base == WEB else '/health'}")
        report(status == 200, f"alive after the bodies {base.split(':')[0]}", f"health answered {status}")


def methods():
    """TRACE is refused everywhere and no route answers a cross-origin preflight."""
    for base, path in ((WEB, "/"), (WEB, "/api/health"), (WEBHOOK, "/health"), (WEBHOOK, "/webhook")):
        status, _, body = request("TRACE", f"{base}{path}")
        report(status in (404, 405) and b"TRACE" not in body, f"TRACE {base.split(':')[0]} {path}", f"{status}")
    status, headers, _ = request("OPTIONS", f"{WEB}/api/config", headers=[("Origin", "https://attacker.invalid"),
                                                                           ("Access-Control-Request-Method", "PUT")])
    allowed = headers.get("Access-Control-Allow-Origin") if headers else None
    report(not allowed, "cross-origin preflight", f"OPTIONS from another origin answered {status}, "
                                                  f"Access-Control-Allow-Origin {allowed or 'absent'}")


def headers():
    """The web interface's pages and answers carry the headers that keep a browser from misreading or framing them."""
    wanted = {"Content-Security-Policy": None, "X-Content-Type-Options": "nosniff", "Referrer-Policy": None}
    for path in ("/", "/api/health", "/api/auth/status", "/missing-page"):
        status, answer_headers, _ = request("GET", f"{WEB}{path}")
        missing = [name for name, value in wanted.items()
                   if not answer_headers.get(name) or (value and answer_headers.get(name) != value)]
        policy = answer_headers.get("Content-Security-Policy") or ""
        framing = "frame-ancestors" in policy or answer_headers.get("X-Frame-Options")
        report(not missing and bool(framing), f"headers {path}",
               f"{status}; missing or wrong: {missing or 'none'}; framing {'refused' if framing else 'allowed'}")
        server = answer_headers.get("Server")
        if server:
            print(f"INFO Server header on {path}: {server}", flush=True)
    for path in ("/health", "/missing"):
        status, answer_headers, _ = request("GET", f"{WEBHOOK}{path}")
        policy = answer_headers.get("Content-Security-Policy") or ""
        report(policy.startswith("default-src 'none'") and answer_headers.get("X-Content-Type-Options") == "nosniff"
               and not answer_headers.get("Server"), f"webhook headers {path}",
               f"{status}; policy {policy or 'absent'}; Server {answer_headers.get('Server') or 'absent'}")


def webhook_keys():
    """The webhook service's own routes refuse a request without a webhook key or with a wrong one."""
    for method, path in (("GET", "/stats"), ("GET", "/validate-templates"), ("POST", "/sync")):
        none, _, _ = request(method, f"{WEBHOOK}{path}")
        wrong, _, _ = request(method, f"{WEBHOOK}{path}", headers=[("Authorization", "ApiKey wrong-key")])
        report(none == 401 and wrong == 401, f"webhook key {path}", f"without a key {none}, with a wrong key {wrong}")


def lockout(forged):
    """Five refused sign-ins ban the address for every later request, and claiming other addresses with
    X-Forwarded-For does not escape it."""
    statuses = []
    for attempt in range(7):
        forwarded = [("X-Forwarded-For", f"198.51.100.{attempt + 1}")] if forged else []
        status, _, _ = request("POST", f"{WEB}/api/auth/login", headers=forwarded,
                               body={"username": "owner", "password": f"wrong-password-{attempt}"})
        statuses.append(status)
    after, _, _ = request("GET", f"{WEB}/api/health")
    name = "forged lockout" if forged else "lockout"
    report(statuses[:5] == [401] * 5 and statuses[5:] == [403, 403] and after == 403, name,
           f"seven wrong passwords{' each claiming another address' if forged else ''} answered {statuses}; "
           f"a later request {after}")


def client_log_rate():
    """The page's log route, which takes requests signed out, stops one address after 300 requests a minute."""
    entry = {"timestamp": "t", "level": "info", "sessionId": "assessment", "url": "/", "message": "rate check"}
    statuses = [request("POST", f"{WEB}/api/logs/client", pace=0,
                        body={"logs": [entry], "sessionId": "assessment", "timestamp": "t"})[0] for _ in range(320)]
    limited = statuses.count(429)
    report(limited > 0, "client log rate", f"320 requests at once: {limited} answered 429, the first at request "
                                           f"{statuses.index(429) + 1 if limited else 'none'}")


CHECKS = {"setup-race": setup_race, "signed-out": signed_out, "signed-out-auth-1": lambda: signed_out_auth(0),
          "signed-out-auth-2": lambda: signed_out_auth(1), "viewer": viewer, "traversal": traversal,
          "limits": limits, "methods": methods, "headers": headers, "webhook-keys": webhook_keys,
          "lockout": lambda: lockout(False), "forged-lockout": lambda: lockout(True),
          "client-log-rate": client_log_rate}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in CHECKS:
        print(f"usage: checks.py {'|'.join(CHECKS)}", file=sys.stderr)
        sys.exit(2)
    CHECKS[sys.argv[1]]()
