"""The launcher stops both services and exits 1 when one dies on its own, shuts down without an error when a stop
signal ended a service, and takes the log directory from LOG_DIR wherever it runs."""
import logging
import signal

import pytest

import main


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


def test_log_dir_is_used_outside_the_container_too(monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))

    assert main.log_directory() == str(tmp_path)
