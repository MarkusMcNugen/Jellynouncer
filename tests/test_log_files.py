"""The logs API reads plain log file names from the log directory and nothing else."""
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
