"""The container entrypoint never traces its commands: a trace prints expanded environment variables, the API
key and webhook URLs among them, into the container log."""
import re
from pathlib import Path

ENTRYPOINT = Path(__file__).resolve().parent.parent / "docker-entrypoint.sh"


def test_the_entrypoint_never_turns_on_command_tracing():
    script = ENTRYPOINT.read_text(encoding="utf-8")

    assert not re.search(r"^\s*set\s+-[a-z]*x", script, re.MULTILINE)
    assert "xtrace" not in script
