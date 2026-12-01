"""The compose file publishes the container ports the services listen on, whatever host ports the PORT,
WEB_PORT and SSL_PORT variables choose; the image leaves config.json's server settings to config.json; and the
image's health check passes for the services the run mode starts, over HTTPS as well as HTTP."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT / "docker-compose.yml"
DOCKERFILE = ROOT / "Dockerfile"


def interpolate(value: str, variables: dict) -> str:
    """Substitutes ${NAME:-default} the way docker compose does for a .env holding variables."""
    return re.sub(r"\$\{(\w+):-([^}]*)\}", lambda match: variables.get(match.group(1), match.group(2)), value)


def instruction(name: str) -> str:
    """The Dockerfile instruction of that name, its continuation lines joined."""
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    return next(line for line in text.splitlines() if line.startswith(name + " "))


def test_changed_host_ports_still_reach_the_webhook_service():
    service = yaml.safe_load(COMPOSE_FILE.read_text())["services"]["jellynouncer"]
    variables = {"PORT": "2984", "WEB_PORT": "2985", "SSL_PORT": "2900"}

    container_ports = {interpolate(mapping, variables).rsplit(":", 1)[1] for mapping in service["ports"]}
    environment = dict(interpolate(entry, variables).split("=", 1) for entry in service["environment"])

    # The webhook service listens on PORT when the container has it, else on the image's 1984
    assert environment.get("PORT", "1984") in container_ports


def test_the_image_and_the_compose_file_leave_the_server_settings_to_config_json():
    service = yaml.safe_load(COMPOSE_FILE.read_text())["services"]["jellynouncer"]
    compose_variables = {interpolate(entry, {}).split("=", 1)[0] for entry in service["environment"]}
    image_variables = set(re.findall(r"(\w+)=", instruction("ENV")))

    assert not (compose_variables | image_variables) & {"PORT", "HOST", "LOG_LEVEL", "JELLYNOUNCER_RUN_MODE"}


def test_the_entrypoint_finds_the_default_configuration_where_the_image_puts_it():
    entrypoint = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    looked_for = re.search(r'DEFAULT_CONFIG_FILE="\$\{DEFAULTS_DIR\}/([^"]+)"', entrypoint).group(1)
    copied_to = re.search(r"COPY [^\n]*\bconfig/ /app/defaults/(\S+)", DOCKERFILE.read_text(encoding="utf-8")).group(1)

    assert looked_for == copied_to.rstrip("/") + "/config.json"


def test_the_image_makes_no_certificates_folder_the_program_does_not_use():
    # HTTPS files are kept in the data directory's ssl folder
    assert "/app/data/certificates" not in DOCKERFILE.read_text(encoding="utf-8")
    assert "CERTS_DIR" not in (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")


def test_shell_scripts_check_out_with_unix_line_endings():
    attribute = subprocess.run(["git", "check-attr", "eol", "docker-entrypoint.sh"], cwd=ROOT,
                               capture_output=True, text=True).stdout

    assert attribute.strip().endswith("eol: lf")


def test_the_compose_file_keeps_the_image_health_check():
    assert "healthcheck" not in yaml.safe_load(COMPOSE_FILE.read_text())["services"]["jellynouncer"]


@pytest.mark.parametrize("mode, answering, healthy", [
    ("all", {"http://localhost:1984/health", "http://localhost:1985/api/health"}, True),
    ("all", {"http://localhost:1984/health", "https://localhost:9000/api/health"}, True),
    ("all", {"http://localhost:1985/api/health"}, False),
    ("webhook", {"http://localhost:1984/health"}, True),
    ("web", {"https://localhost:9000/api/health"}, True),
    ("web", set(), False),
])
def test_the_health_check_follows_the_run_mode_and_https(mode, answering, healthy):
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no POSIX shell to run the health check with")
    command = instruction("HEALTHCHECK").split(" CMD ", 1)[1]
    # curl answers for the URLs in ANSWERING, its last argument being the URL
    curl = 'curl() { for arg in "$@"; do url=$arg; done; case " $ANSWERING " in *" $url "*) return 0;; esac; return 7; }; '
    environment = {**os.environ, "ANSWERING": " ".join(sorted(answering)), "JELLYNOUNCER_RUN_MODE": mode}

    result = subprocess.run([sh, "-c", curl + command], env=environment)

    assert (result.returncode == 0) == healthy
