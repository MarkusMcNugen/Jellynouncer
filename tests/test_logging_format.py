"""Log lines keep the traceback of an exception logged with exc_info, label their time with the zone's abbreviation
at that moment, and carry no console color codes into a log file, and only the process that owns the shared log file
rotates it; setting up colored logging writes no warning or error. A web component's lines go to the web log and not
the main log, the web interface's process writes every component's lines there once, and every logger is named under
jellynouncer, where the handlers are. setup_logging reconfigures the process's loggers, so each check that sets
logging up runs in a child interpreter."""
import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(script, tmp_path, **env):
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], cwd=ROOT, capture_output=True,
                            text=True, timeout=120, env={**os.environ, **env})
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_a_logged_exception_keeps_its_traceback(tmp_path):
    run("import sys\n"
        "from jellynouncer.utils import setup_logging\n"
        "logger = setup_logging('INFO', sys.argv[1])\n"
        "try:\n"
        "    raise ValueError('the cause')\n"
        "except ValueError:\n"
        "    logger.error('it failed', exc_info=True)\n",
        tmp_path)

    text = (tmp_path / "jellynouncer.log").read_text(encoding="utf-8")
    assert "it failed" in text and "Traceback" in text and "ValueError: the cause" in text


def test_console_colors_in_a_message_stay_out_of_the_log_files(tmp_path):
    run("import sys\n"
        "from jellynouncer.utils import get_web_logger, setup_logging, setup_web_logging\n"
        "setup_logging('INFO', sys.argv[1]).info('\\x1b[38;2;0;255;0mSync Complete: 4 items\\x1b[0m')\n"
        "setup_web_logging('INFO', sys.argv[1])\n"
        "get_web_logger().info('\\x1b[32mweb line\\x1b[0m')\n",
        tmp_path)

    main_log = (tmp_path / "jellynouncer.log").read_text(encoding="utf-8")
    web_log = (tmp_path / "jellynouncer-web.log").read_text(encoding="utf-8")
    assert "] Sync Complete: 4 items" in main_log and "] web line" in web_log, (main_log, web_log)
    assert "\x1b" not in main_log and "\x1b" not in web_log


def test_a_web_component_logs_to_the_web_log_and_not_the_main_log(tmp_path):
    run("import sys\n"
        "from jellynouncer.utils import get_web_logger, setup_logging, setup_web_logging\n"
        "setup_logging('INFO', sys.argv[1])\n"
        "setup_web_logging('INFO', sys.argv[1])\n"
        "logger = get_web_logger('jellynouncer.web_api')\n"
        "logger.info('a request was answered')\n"
        "logger.warning('a request was refused')\n",
        tmp_path)

    main_log = (tmp_path / "jellynouncer.log").read_text(encoding="utf-8")
    web_log = (tmp_path / "jellynouncer-web.log").read_text(encoding="utf-8")
    assert "[INFO][jellynouncer.web_api] a request was answered" in web_log, web_log
    assert "[WARNING][jellynouncer.web_api] a request was refused" in web_log, web_log
    assert "a request was" not in main_log, main_log


def test_the_web_process_writes_every_components_lines_to_the_web_log_once(tmp_path):
    run("import logging, sys\n"
        "from jellynouncer.utils import get_logger, get_web_logger, setup_web_logging\n"
        "made_before = get_logger('jellynouncer.ssl')\n"
        "setup_web_logging('INFO', sys.argv[1], every_component=True)\n"
        "made_before.info('certificate loaded')\n"
        "get_logger('jellynouncer.backup').info('backup made')\n"
        "logging.getLogger('jellynouncer.security').warning('request refused')\n"
        "get_web_logger('jellynouncer.web_api').info('request answered')\n",
        tmp_path)

    web_log = (tmp_path / "jellynouncer-web.log").read_text(encoding="utf-8")
    for line in ("[INFO][jellynouncer.ssl] certificate loaded", "[INFO][jellynouncer.backup] backup made",
                 "[WARNING][jellynouncer.security] request refused", "[INFO][jellynouncer.web_api] request answered"):
        assert web_log.count(line) == 1, (line, web_log)
    assert not (tmp_path / "jellynouncer.log").exists()


# The calls that name a logger, and the other libraries whose loggers are configured here but never written to
LOGGER_FACTORIES = {"get_logger", "get_web_logger", "getLogger"}
OTHER_LIBRARIES = ("uvicorn",)


def test_every_logger_is_named_under_jellynouncer():
    """Only jellynouncer and the loggers under it have handlers: a logger named outside it drops its information
    lines, and its warnings reach standard error without a time, level or component."""
    names = []
    for path in [ROOT / "main.py", *sorted((ROOT / "jellynouncer").rglob("*.py"))]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                    and getattr(node.func, "id", getattr(node.func, "attr", None)) in LOGGER_FACTORIES):
                names.append((path.name, node.args[0].value))

    assert len(names) > 20, names
    assert [(file, name) for file, name in names
            if not name.startswith("jellynouncer") and not name.startswith(OTHER_LIBRARIES)] == []


def test_the_zone_label_follows_daylight_saving_time(tmp_path):
    out = run("from datetime import datetime\n"
              "from jellynouncer.utils import log_timestamp\n"
              "print(log_timestamp(datetime(2026, 1, 15, 12).timestamp()), '|',\n"
              "      log_timestamp(datetime(2026, 7, 15, 12).timestamp()))\n",
              tmp_path, TZ="EST5EDT")

    winter, summer = (part.strip() for part in out.split("|"))
    assert winter.endswith("EST") and summer.endswith("EDT"), out


def test_sync_progress_is_not_written_to_standard_output_without_a_terminal(tmp_path):
    out = run("import logging\n"
              "from jellynouncer.sync_progress import SyncProgressDisplay\n"
              "display = SyncProgressDisplay(total_items=1000, batch_size=500, sync_type='background',\n"
              "                              logger=logging.getLogger('quiet'), console_only=True)\n"
              "display.log_batch_progress(batch_num=1, items_in_batch=500, total_fetched=500, items_processed=500,\n"
              "                           errors=0, new_items=0, updated_items=0)\n",
              tmp_path)

    assert out == ""


def test_importing_the_web_interface_prints_nothing(tmp_path):
    assert run("import jellynouncer.web_api\n", tmp_path) == ""


def test_a_process_that_does_not_own_the_log_file_does_not_rotate_it(tmp_path):
    out = run("import logging, sys\n"
              "from jellynouncer.utils import setup_logging\n"
              "setup_logging('INFO', sys.argv[1], file_owner=False)\n"
              "print(sorted(type(handler).__name__ for handler in logging.getLogger('jellynouncer').handlers))\n",
              tmp_path)

    assert "WatchedFileHandler" in out and "RotatingFileHandler" not in out, out


def test_setting_up_colored_logging_writes_no_warning_or_error(tmp_path):
    run("import sys\n"
        "from jellynouncer.utils import setup_logging\n"
        "setup_logging('DEBUG', sys.argv[1])\n",
        tmp_path, FORCE_COLOR="1", NO_COLOR="")

    text = (tmp_path / "jellynouncer.log").read_text(encoding="utf-8")
    assert "colored by level" in text, text
    assert "][WARNING][" not in text and "][ERROR][" not in text, text
