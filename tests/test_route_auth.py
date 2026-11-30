"""Every web API route checks authentication except the ones that must work without a signed-in user: signing in,
refreshing a token, signing out, first-run setup, the auth status, the health check and browser error reports."""
from fastapi.routing import APIRoute

from jellynouncer import web_api

PUBLIC = {
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/setup"),
    ("GET", "/api/auth/status"),
    ("GET", "/api/health"),
    ("POST", "/api/logs/client"),
}
CHECKS = {web_api.check_auth_required, web_api.check_webhook_key_auth, web_api.get_current_user}


def dependency_calls(dependant):
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from dependency_calls(dependency)


def test_only_the_public_routes_skip_the_authentication_check():
    unchecked = {
        (method, route.path)
        for route in web_api.app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api")
        and not CHECKS & set(dependency_calls(route.dependant))
        for method in route.methods
    }

    assert unchecked == PUBLIC
