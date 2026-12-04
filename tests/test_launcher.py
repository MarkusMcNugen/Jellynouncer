"""The launcher stops both services and exits 1 when one dies on its own, shuts down without an error when a stop
signal ended a service, starts each service in a process a stop signal ends by its default action, from arguments
every start method can pickle, and starts the webhook service on the port its configuration names."""
import json
import logging
import pickle
import signal
from pathlib import Path

import pytest

import main
from jellynouncer import webhook_api

ROOT = Path(__file__).resolve().parent.parent
ENV_OVERRIDES = ("JELLYFIN_SERVER_URL", "JELLYFIN_API_KEY", "JELLYFIN_USER_ID", "JELLYFIN_PUBLIC_URL",
                 "DISCORD_WEBHOOK_URL", "PORT")


@pytest.fixture
def config_with_port(tmp_path, monkeypatch):
    """A configuration file that validates, with server.port 2984, and no environment overrides set."""
    for name in ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    settings = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    settings["jellyfin"].update(server_url="http://jellyfin:8096", api_key="0123456789abcdef" * 2,
                                user_id="fedcba9876543210" * 2)
    settings["discord"]["webhooks"]["default"]["url"] = "https://discord.com/api/webhooks/1/general"
    settings["templates"]["directory"] = str(ROOT / "templates")
    settings["server"]["port"] = 2984
    path = tmp_path / "config.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    return str(path)


def test_the_webhook_service_listens_on_the_configured_port(config_with_port, monkeypatch):
    assert webhook_api.listener_port(config_with_port) == 2984

    monkeypatch.setenv("PORT", "3984")
    assert webhook_api.listener_port(config_with_port) == 3984


def test_the_webhook_service_listens_on_1984_without_a_configuration(config_with_port, tmp_path):
    assert webhook_api.listener_port(str(tmp_path / "missing.json")) == 1984


class FakeProcess:
    def __init__(self, exitcode=None):
        self.exitcode = exitcode

    def is_alive(self):
        return self.exitcode is None


def launcher(webhook_exit, web_exit=None):
    service = main.ServiceLauncher()
    service.webhook_process, service.web_process = FakeProcess(webhook_exit), FakeProcess(web_exit)
    service.logger = logging.getLogger("launcher-test")
    service.shutdowns = 0

    def shutdown():
        service.shutdowns += 1
        service.running = False

    service.shutdown = shutdown
    return service


def test_a_service_that_dies_on_its_own_stops_the_launcher_with_exit_code_1():
    service = launcher(webhook_exit=1)

    with pytest.raises(SystemExit) as stopped:
        service.supervise()

    assert (stopped.value.code, service.shutdowns) == (1, 1)


def test_a_service_ended_by_a_stop_signal_is_a_shutdown_not_a_crash():
    service = launcher(webhook_exit=-signal.SIGTERM)

    service.supervise()

    assert service.shutdowns == 1


def test_a_service_process_stops_by_the_signal_alone_before_its_service_starts(monkeypatch):
    calls = []
    monkeypatch.setattr(main.signal, "signal", lambda signum, handler: calls.append((signum, handler)))
    monkeypatch.setitem(main.SERVICES, "webhook", lambda level, directory: calls.append(("webhook", level, directory)))

    main.run_as_service_process("webhook", "INFO", "/app/logs")

    assert calls == [(signal.SIGTERM, signal.SIG_DFL), (signal.SIGINT, signal.SIG_DFL),
                     ("webhook", "INFO", "/app/logs")]


def test_both_services_start_in_processes_that_stop_by_the_signal_alone(config_with_port, monkeypatch):
    started = []

    class RecordingProcess:
        def __init__(self, target, args=()):
            self.target, self.args = target, args

        def start(self):
            started.append((self.target, self.args))

    load = main.ConfigurationValidator.load_and_validate_config
    monkeypatch.setenv("JELLYNOUNCER_RUN_MODE", "all")
    monkeypatch.setattr(main.ConfigurationValidator, "load_and_validate_config",
                        lambda self: load(self, config_with_port))
    monkeypatch.setattr(main, "setup_logging", lambda *args, **options: None)
    monkeypatch.setattr(main, "log_jellynouncer_startup", lambda: None)
    # The upgrade backup is not run, so no event loop replaces the one this test's thread has
    monkeypatch.setattr(main.asyncio, "run", lambda coroutine: coroutine.close())
    monkeypatch.setattr(main.signal, "signal", lambda signum, handler: None)
    monkeypatch.setattr(main, "Process", RecordingProcess)
    monkeypatch.setattr(main.ServiceLauncher, "supervise", lambda self: None)

    main.ServiceLauncher().run()

    assert [(target, args[0]) for target, args in started] == [(main.run_as_service_process, "webhook"),
                                                                (main.run_as_service_process, "web")]
    # forkserver, Linux's default start method, and spawn pickle the target and its arguments for the new process
    for target, args in started:
        assert pickle.loads(pickle.dumps((target, args))) == (target, args)
