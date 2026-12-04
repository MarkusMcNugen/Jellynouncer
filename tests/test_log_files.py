"""The logs API reads plain log file names from the log directory and nothing else, its filters keep whole entries,
matched as the Logs page matches them, and neither form of a log carries a line's console color codes."""
import pytest

from jellynouncer import web_api


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    """LOG_DIR naming a temporary directory, before the web interface has loaded a configuration."""
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setattr(web_api.web_service, "config", None)
    (tmp_path / "jellynouncer.log").write_text("[2026-01-01 00:00:00][INFO][main] started\n", encoding="utf-8")
    (tmp_path / "jellynouncer.log.2").write_text("older\n", encoding="utf-8")
    (tmp_path.parent / "config.json").write_text('{"secret": "x"}', encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("name", ["jellynouncer.log", "jellynouncer.log.2"])
def test_log_files_in_the_log_directory_are_found(log_dir, name):
    assert web_api.resolve_log_file(name) == log_dir / name


@pytest.mark.parametrize("name", [
    "../config.json", "../jellynouncer.log", "..\\config.json", "/etc/passwd", "C:\\Windows\\win.ini",
    "subdir/jellynouncer.log", "config.json", ".hidden.log", "", "missing.log",
])
def test_anything_else_is_refused(log_dir, name):
    with pytest.raises(ValueError):
        web_api.resolve_log_file(name)


async def test_raw_log_filters_combine(log_dir):
    (log_dir / "jellynouncer.log").write_text(
        "[t][ERROR][webhook] disk full\n"
        "[t][INFO][webhook] disk check ok\n"
        "[t][ERROR][discord] disk quota\n"
        "[t][ERROR][webhook] timeout\n", encoding="utf-8")
    query = web_api.LogQuery(file="jellynouncer.log", search="disk", level="ERROR", component="webhook")

    result = await web_api.get_raw_logs(query, current_user=None)

    assert result["content"] == "[t][ERROR][webhook] disk full\n"


async def test_a_filtered_raw_log_keeps_each_entry_whole(log_dir):
    """An error's traceback continues its entry on lines of their own; a level filter and a search for text inside
    the traceback both return the entry with it."""
    (log_dir / "jellynouncer.log").write_text(
        "[t][INFO][web] started\n"
        "[t][ERROR][webhook] processing failed\n"
        "Traceback (most recent call last):\n"
        "ValueError: bad\n"
        "[t][INFO][web] next\n", encoding="utf-8")
    entry = "[t][ERROR][webhook] processing failed\nTraceback (most recent call last):\nValueError: bad\n"

    by_level = await web_api.get_raw_logs(web_api.LogQuery(level="ERROR"), current_user=None)
    by_search = await web_api.get_raw_logs(web_api.LogQuery(search="valueerror"), current_user=None)

    assert (by_level["content"], by_search["content"]) == (entry, entry)


async def test_both_log_forms_match_level_and_component_ignoring_case(log_dir):
    (log_dir / "jellynouncer.log").write_text(
        "[t][ERROR][jellynouncer.Webhook] failed\n"
        "[t][INFO][jellynouncer.webhook] ok\n", encoding="utf-8")
    query = web_api.LogQuery(level="error", component="WEBHOOK")

    raw = await web_api.get_raw_logs(query, current_user=None)
    parsed = await web_api.web_service.get_logs(query)

    assert raw["content"] == "[t][ERROR][jellynouncer.Webhook] failed\n"
    assert [entry["message"] for entry in parsed] == ["failed"]


async def test_both_log_forms_leave_out_console_color_codes(log_dir):
    (log_dir / "jellynouncer.log").write_text(
        "[t][INFO][jellynouncer.webhook] \x1b[38;2;0;255;0mSync Complete: 4 items\x1b[0m\n", encoding="utf-8")
    query = web_api.LogQuery(search="complete: 4")

    raw = await web_api.get_raw_logs(query, current_user=None)
    parsed = await web_api.web_service.get_logs(query)

    assert raw["content"] == "[t][INFO][jellynouncer.webhook] Sync Complete: 4 items\n"
    assert [entry["message"] for entry in parsed] == ["Sync Complete: 4 items"]


async def test_raw_logs_refuse_a_path_outside_the_log_directory(log_dir):
    with pytest.raises(web_api.HTTPException) as error:
        await web_api.get_raw_logs(web_api.LogQuery(file="../config.json"), current_user=None)

    assert error.value.status_code == 404


async def test_recent_logs_are_the_last_entries_of_the_web_log(log_dir):
    (log_dir / "jellynouncer-web.log").write_text(
        "".join(f"[2026-01-01 00:00:0{n}][INFO][web] entry {n}\n" for n in range(5)), encoding="utf-8")

    result = await web_api.get_recent_logs(limit=2, level=None, current_user=None)

    assert [entry["message"] for entry in result["logs"]] == ["entry 3", "entry 4"]


async def test_get_logs_refuses_a_path_outside_the_log_directory(log_dir):
    service = object.__new__(web_api.WebInterfaceService)

    with pytest.raises(ValueError):
        await service.get_logs(web_api.LogQuery(file="../config.json"))
