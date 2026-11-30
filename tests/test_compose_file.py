"""The compose file publishes the container ports the services listen on, whatever host ports the PORT,
WEB_PORT and SSL_PORT variables choose."""
import re
from pathlib import Path

import yaml

COMPOSE_FILE = Path(__file__).resolve().parent.parent / "docker-compose.yml"


def interpolate(value: str, variables: dict) -> str:
    """Substitutes ${NAME:-default} the way docker compose does for a .env holding variables."""
    return re.sub(r"\$\{(\w+):-([^}]*)\}", lambda match: variables.get(match.group(1), match.group(2)), value)


def test_changed_host_ports_still_reach_the_webhook_service():
    service = yaml.safe_load(COMPOSE_FILE.read_text())["services"]["jellynouncer"]
    variables = {"PORT": "2984", "WEB_PORT": "2985", "SSL_PORT": "2900"}

    container_ports = {interpolate(mapping, variables).rsplit(":", 1)[1] for mapping in service["ports"]}
    environment = dict(interpolate(entry, variables).split("=", 1) for entry in service["environment"])

    # The webhook service listens on PORT when the container has it, else on the image's 1984
    assert environment.get("PORT", "1984") in container_ports
    assert environment.get("HOST", "0.0.0.0") == "0.0.0.0"
