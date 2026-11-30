"""Every web API route checks authentication except the ones that must work without a signed-in user: signing in,
refreshing a token, signing out, first-run setup, the auth status, the health check and browser error reports. Every
webhook service route needs a webhook API key except the webhook, which checks its own, the health check and the
retired debug route."""
from fastapi.routing import APIRoute

from jellynouncer import web_api, webhook_api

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
WEBHOOK_SERVICE_OPEN = {
    ("POST", "/webhook"),
    ("POST", "/webhook/debug"),
    ("GET", "/health"),
    ("OPTIONS", "/health"),
}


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


def test_only_the_webhook_and_health_routes_of_the_webhook_service_skip_the_api_key():
    unchecked = {
        (method, route.path)
        for route in webhook_api.app.routes
        if isinstance(route, APIRoute) and webhook_api.require_api_key not in set(dependency_calls(route.dependant))
        for method in route.methods
    }

    assert unchecked == WEBHOOK_SERVICE_OPEN
