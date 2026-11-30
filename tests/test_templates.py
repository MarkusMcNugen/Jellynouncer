"""Template storage and rendering: names stay inside the template directory, rendering is sandboxed and
JSON-escaped, and every shipped template renders a Discord embed."""
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2.exceptions import SecurityError

from jellynouncer.config_models import DiscordConfig
from jellynouncer.discord_services import DiscordNotifier
from jellynouncer.template_files import create_template_environment, restore_default_template, template_path
from jellynouncer.template_samples import (
    SAMPLE_CHANGES, common_variables, group_context, sample_item, server_status_context,
)

SHIPPED_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def render(directory, source, **values):
    (directory / "t.j2").write_text(source, encoding="utf-8")
    return create_template_environment(directory).get_template("t.j2").render(**values)


@pytest.mark.parametrize("source", [
    "{{ cycler.__init__.__globals__ }}",
    "{{ ''.__class__.__mro__[1].__subclasses__() | length }}",
    "{{ '{0.__class__.__mro__}'.format(item) }}",
])
def test_a_template_cannot_reach_python_internals(tmp_path, source):
    with pytest.raises(SecurityError):
        render(tmp_path, source, item=SimpleNamespace(name="Heat"))


def test_number_formatting_still_works_in_the_sandbox(tmp_path):
    assert render(tmp_path, "{{ '$' ~ '{:,.0f}'.format(budget) }}", budget=68000000) == "$68,000,000"


async def test_validate_all_templates_finds_every_shipped_template_valid():
    notifier = DiscordNotifier(DiscordConfig())
    notifier.template_dir = str(SHIPPED_TEMPLATES)
    notifier.jinja_env = create_template_environment(SHIPPED_TEMPLATES)

    results = await notifier.validate_all_templates()

    assert sorted(results) == sorted(path.name for path in SHIPPED_TEMPLATES.glob("*.j2"))
    assert {name: result for name, result in results.items() if not result["status"].startswith("✅")} == {}


AWKWARD = dict(name='He said "hi" \\ <b>&</b>\nline two', overview='Plot with "quotes"\nand\ta tab',
               series_name="Grey's \"Anatomy\"", season_number=None, episode_number=None, year=None)
ITEM_TYPES = ["Movie", "Episode", "Series", "Season", "Audio", "MusicAlbum", "MusicArtist", "Photo"]


def render_shipped(name, variables):
    rendered = create_template_environment(SHIPPED_TEMPLATES).get_template(name).render(**variables)
    return json.loads(rendered)


def template_variants():
    for path in sorted(SHIPPED_TEMPLATES.glob("*.j2")):
        name = path.name
        if name.startswith("server_status"):
            yield name, "online", server_status_context(True)
            yield name, "offline", server_status_context(False)
            yield name, "recovered", server_status_context(True, downtime_duration="12 minutes")
            yield name, "degraded", server_status_context(True, health_data={"status": "degraded", "components": {}})
            continue
        action = ("upgraded_item" if name.startswith("upgraded") else
                  "deleted_item" if name.startswith("deleted") else "new_item")
        changes = SAMPLE_CHANGES if action == "upgraded_item" else []
        for item_type in ITEM_TYPES:
            awkward = sample_item(item_type, **AWKWARD)
            if "_items_" in name:
                yield name, item_type, group_context(action, [awkward, sample_item(item_type)])
            else:
                yield name, item_type, common_variables(action, awkward, changes)


@pytest.mark.parametrize("name,label,variables", list(template_variants()),
                         ids=lambda value: value if isinstance(value, str) else "")
def test_every_shipped_template_renders_a_discord_embed(name, label, variables):
    payload = render_shipped(name, variables)

    embed = payload["embeds"][0]
    assert embed["title"]
    for field in embed.get("fields", []):
        assert field["name"] and field["value"], field


def test_bare_values_are_json_escaped_not_html_escaped(tmp_path):
    value = AWKWARD["name"]

    payload = json.loads(render(tmp_path, '{"text": "{{ value }}"}', value=value))

    assert payload["text"] == value


def test_tojson_output_is_not_escaped_again(tmp_path):
    value = AWKWARD["name"]

    assert json.loads(render(tmp_path, '{"text": {{ value | tojson }}}', value=value))["text"] == value


def test_an_awkward_movie_name_reaches_the_title_unchanged():
    payload = render_shipped("new_item.j2", common_variables("new_item", sample_item("Movie", **AWKWARD)))

    assert AWKWARD["name"] in payload["embeds"][0]["title"]


@pytest.mark.parametrize("name", ["upgraded_items_by_event.j2", "upgraded_items_by_type.j2",
                                  "upgraded_items_grouped.j2"])
def test_upgrade_batches_show_each_change(name):
    payload = render_shipped(name, group_context("upgraded_item", [sample_item("Movie")]))

    values = " ".join(field["value"] for field in payload["embeds"][0]["fields"])
    assert "1080 → **2160**" in values


@pytest.mark.parametrize("name", ["../config/config", "..\\config", "a/b", "new_item.j2", "", "new item"])
def test_template_path_rejects_names_that_are_not_plain(tmp_path, name):
    with pytest.raises(ValueError):
        template_path(tmp_path, name)


def test_template_path_stays_in_the_directory(tmp_path):
    assert template_path(tmp_path, "custom_new-item_2") == tmp_path / "custom_new-item_2.j2"


def test_restore_default_template_copies_the_shipped_file(tmp_path):
    defaults, templates = tmp_path / "defaults", tmp_path / "templates"
    defaults.mkdir()
    templates.mkdir()
    (defaults / "new_item.j2").write_text("shipped", encoding="utf-8")
    (templates / "new_item.j2").write_text("edited", encoding="utf-8")

    restore_default_template("new_item", templates, defaults)

    assert (templates / "new_item.j2").read_text(encoding="utf-8") == "shipped"


def test_restore_default_template_refuses_an_unknown_name(tmp_path):
    with pytest.raises(ValueError):
        restore_default_template("custom_mine", tmp_path, tmp_path)


async def test_web_service_template_methods_refuse_names_outside_the_directory(tmp_path):
    from jellynouncer.web_api import WebInterfaceService

    templates = tmp_path / "templates"
    templates.mkdir()
    (tmp_path / "secret.j2").write_text("secret", encoding="utf-8")
    service = object.__new__(WebInterfaceService)
    service.config = None
    service.logger = logging.getLogger("tests.templates")
    service.templates_dir = lambda: templates

    with pytest.raises(ValueError):
        await service.get_template_content("../secret")
    with pytest.raises(ValueError):
        await service.save_template("../evil", "{{ 1 }}")
    with pytest.raises(ValueError):
        await service.restore_default_template("../secret")
    assert not (tmp_path / "evil.j2").exists()
    assert not (tmp_path / "custom_..").exists()
