"""Client log entries are written as one log line each, whatever text the browser sends, to the page log alone, and a
report larger than a page sends is refused."""
import logging

import pytest
from pydantic import ValidationError

from jellynouncer import utils, web_api


def entry(message="m", **fields):
    return web_api.ClientLogEntry(timestamp="t", level="ERROR", sessionId="abcdef123456", url="/x", message=message,
                                  **fields)


async def test_a_client_message_cannot_forge_extra_log_lines():
    client_logger = utils.get_client_logger()
    messages = []
    handler = logging.Handler(logging.DEBUG)
    handler.emit = lambda record: messages.append(record.getMessage())
    client_logger.addHandler(handler)
    forged = entry("real\n[2026-11-30 12:00:00][ERROR][main] forged\r\nmore")
    try:
        await web_api.receive_client_logs(web_api.ClientLogBatch(logs=[forged], sessionId="abcdef123456", timestamp="t"))
    finally:
        client_logger.removeHandler(handler)

    entries = [message for message in messages if message.startswith("[CLIENT]")]
    assert len(entries) == 1
    assert "\n" not in entries[0] and "\r" not in entries[0]
    assert "forged" in entries[0]


def test_the_page_log_is_a_file_of_its_own_that_no_other_log_gets(tmp_path):
    before = list(utils.get_client_logger().handlers)
    client_logger = utils.setup_client_logging(logging.INFO, tmp_path, logging.Formatter("%(message)s"))
    added = [handler for handler in client_logger.handlers if handler not in before]
    try:
        client_logger.info("[CLIENT] a page's line")
        for handler in added:
            handler.flush()

        assert [(type(handler), handler.baseFilename) for handler in added] == [
            (logging.handlers.RotatingFileHandler, str(tmp_path / utils.CLIENT_LOG_FILE))]
        assert (tmp_path / utils.CLIENT_LOG_FILE).read_text(encoding="utf-8") == "[CLIENT] a page's line\n"
        assert client_logger.propagate is False
    finally:
        for handler in added:
            client_logger.removeHandler(handler)
            handler.close()


def test_a_report_holds_at_most_a_hundred_entries():
    web_api.ClientLogBatch(logs=[entry()] * 100, sessionId="s", timestamp="t")

    with pytest.raises(ValidationError):
        web_api.ClientLogBatch(logs=[entry()] * 101, sessionId="s", timestamp="t")


def test_an_entry_holds_at_most_8_kib_serialized():
    entry("m" * 8000)

    with pytest.raises(ValidationError):
        entry("m" * 8200)
    with pytest.raises(ValidationError):
        entry("m", metadata={"stack": "s" * 8200})
