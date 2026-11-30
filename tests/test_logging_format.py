"""Log lines keep the traceback of an exception logged with exc_info, label their time with the zone's abbreviation
at that moment, and only the process that owns the shared log file rotates it. setup_logging reconfigures the
process's loggers, so each check runs in a child interpreter."""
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
