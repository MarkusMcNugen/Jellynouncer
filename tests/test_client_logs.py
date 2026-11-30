"""Client log entries are written as one log line each, whatever text the browser sends."""
import logging

from jellynouncer import web_api


async def test_a_client_message_cannot_forge_extra_log_lines():
    client_logger = web_api.get_web_logger("jellynouncer.web_client")
    messages = []
    handler = logging.Handler(logging.DEBUG)
    handler.emit = lambda record: messages.append(record.getMessage())
    client_logger.addHandler(handler)
    entry = web_api.ClientLogEntry(timestamp="t", level="ERROR", sessionId="abcdef123456", url="/x",
                                   message="real\n[2026-11-30 12:00:00][ERROR][main] forged\r\nmore")
    try:
        await web_api.receive_client_logs(web_api.ClientLogBatch(logs=[entry], sessionId="abcdef123456", timestamp="t"))
    finally:
        client_logger.removeHandler(handler)

    entries = [message for message in messages if message.startswith("[CLIENT]")]
    assert len(entries) == 1
    assert "\n" not in entries[0] and "\r" not in entries[0]
    assert "forged" in entries[0]
