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
from jellynouncer.template_files import (
    change_name, create_template_environment, restore_default_template, template_path,
)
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
ITEM_TYPES = ["Movie", "Episode", "Series", "Season", "Audio", "MusicAlbum", "MusicArtist", "Photo", "Book",
              "AudioBook", "MusicVideo"]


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


@pytest.mark.parametrize("name", ["new_item.j2", "new_item-compact.j2", "new_item-full.j2"])
@pytest.mark.parametrize("item_type,title", [("Book", "📚 Dune"), ("AudioBook", "🎧 Project Hail Mary"),
                                             ("MusicVideo", "🎞️ Thriller")])
def test_a_new_book_audiobook_or_music_video_has_a_title_of_its_own_kind(name, item_type, title):
    payload = render_shipped(name, common_variables("new_item", sample_item(item_type)))

    assert payload["embeds"][0]["title"].endswith(title)


@pytest.mark.parametrize("item_type,by", [("Book", "by Frank Herbert"), ("AudioBook", "by Andy Weir"),
                                          ("MusicVideo", "by Michael Jackson")])
def test_a_new_book_audiobook_or_music_video_names_its_author_or_artist(item_type, by):
    payload = render_shipped("new_item.j2", common_variables("new_item", sample_item(item_type)))

    assert by in payload["embeds"][0]["description"]


@pytest.mark.parametrize("name", ["new_item-compact.j2", "new_item-full.j2"])
@pytest.mark.parametrize("item_type,by", [("Book", "by Frank Herbert"), ("AudioBook", "by Andy Weir")])
def test_every_variant_names_a_books_author(name, item_type, by):
    payload = render_shipped(name, common_variables("new_item", sample_item(item_type)))

    assert by in payload["embeds"][0]["description"]


def fields_of(name, item_type, **overrides):
    """A shipped template's fields, value by name, rendered for a new item of item_type."""
    payload = render_shipped(name, common_variables("new_item", sample_item(item_type, **overrides)))
    return {field["name"]: field["value"] for field in payload["embeds"][0].get("fields", [])}


@pytest.mark.parametrize("name", ["new_item.j2", "new_item-full.j2"])
def test_a_book_shows_its_publisher_and_no_running_time(name):
    fields = fields_of(name, "Book")

    assert fields["🏢 Publisher"] == "Chilton Books"
    assert [field_name for field_name in fields if "Runtime" in field_name or "Length" in field_name] == []


@pytest.mark.parametrize("name", ["new_item.j2", "new_item-full.j2"])
def test_an_audiobook_shows_its_length_and_its_publisher(name):
    fields = fields_of(name, "AudioBook")

    assert (fields["🎧 Length"], fields["🏢 Publisher"]) == ("16h 12m", "Audible Studios")
    assert "⏱️ Runtime" not in fields


@pytest.mark.parametrize("name", ["new_item.j2", "new_item-full.j2"])
def test_a_running_time_shows_from_one_minute_up(name):
    assert fields_of(name, "MusicVideo")["⏱️ Runtime"] == "13 min"
    assert "⏱️ Runtime" not in fields_of(name, "MusicVideo", runtime_ticks=10000000)


@pytest.mark.parametrize("name,kept", [("new_item.j2", 1000), ("new_item-full.j2", 2000)])
def test_a_book_keeps_more_of_its_description_than_a_movie(name, kept):
    blurb = ("The spice must flow. " * 100)[:kept]
    film = sample_item("Movie", overview=blurb)
    del film["tmdb"], film["omdb"]

    book_text = render_shipped(name, common_variables("new_item", sample_item("Book", overview=blurb)))
    film_text = render_shipped(name, common_variables("new_item", film))

    assert book_text["embeds"][0]["description"].endswith(blurb)
    assert film_text["embeds"][0]["description"].endswith("...")


@pytest.mark.parametrize("name", ["new_items_by_type.j2", "new_items_by_event.j2", "new_items_grouped.j2"])
def test_grouped_messages_name_a_books_author(name):
    payload = render_shipped(name, group_context("new_item", [sample_item("Book"), sample_item("AudioBook")]))

    embed = payload["embeds"][0]
    text = " ".join([embed.get("description", "")] + [field["value"] for field in embed.get("fields", [])])
    assert "Frank Herbert" in text and "Andy Weir" in text


def test_a_group_of_books_lists_each_ones_publisher_and_an_audiobooks_length():
    payload = render_shipped("new_items_by_type.j2", group_context("new_item", [sample_item("Book"),
                                                                                sample_item("AudioBook")]))

    values = [field["value"] for field in payload["embeds"][0]["fields"]]
    assert "Chilton Books" in values[0] and "16h 12m" in values[1]


def status_post(is_online, **context):
    """The server status message for a context, and its text: the description and each field's name and value."""
    embed = render_shipped("server_status.j2", server_status_context(is_online, **context))["embeds"][0]
    lines = [embed["description"]] + [field["name"] + " " + field["value"] for field in embed.get("fields", [])]
    return embed, "\n".join(lines)


def test_an_offline_post_gives_its_error_once_and_leaves_the_time_to_discord():
    embed, text = status_post(False, error_type="ConnectionError", error_details="Connection refused at jellyfin:8096")

    assert text.count("Connection refused") == 1 and "ConnectionError" not in text
    assert embed["timestamp"][:16].replace("T", " ") not in text
    assert "Disconnected" not in text and "Connection lost" not in text


def test_a_post_for_a_server_back_online_gives_its_downtime_once_and_no_time():
    embed, text = status_post(True, downtime_duration="12 minutes")

    assert text.count("12 minutes") == 1
    assert embed["timestamp"][:16].replace("T", " ") not in text


@pytest.mark.parametrize("name", ["upgraded_item.j2", "upgraded_item-full.j2"])
@pytest.mark.parametrize("change_types,ending", [(["hdr_status"], ": HDR upgraded"),
                                                 (["resolution"], ": resolution upgraded"),
                                                 (["resolution", "audio_codec"], " upgraded")])
def test_an_upgrade_title_names_its_one_change_in_plain_words(name, change_types, ending):
    changes = [{"type": change_type, "old_value": "a", "new_value": "b"} for change_type in change_types]

    title = render_shipped(name, common_variables("upgraded_item", sample_item("Movie"), changes))["embeds"][0]["title"]

    assert title.endswith(ending)
    assert title.count(":") == (2 if len(change_types) == 1 else 1)


@pytest.mark.parametrize("name", ["upgraded_item.j2", "upgraded_item-full.j2", "upgraded_item-compact.j2"])
def test_upgrade_fields_name_each_change_in_plain_words(name):
    payload = render_shipped(name, common_variables("upgraded_item", sample_item("Movie"), SAMPLE_CHANGES))

    field_names = [field["name"] for field in payload["embeds"][0]["fields"]]
    assert "📐 Resolution" in field_names[0] or "🔄 Resolution" == field_names[0]
    assert not any("_" in field_name or "Upgrade" in field_name for field_name in field_names)


def test_a_change_type_has_a_plain_name_and_an_acronym_keeps_its_capitals():
    assert [change_name(change_type) for change_type in ("hdr_status", "audio_channels", "audio_language")] == [
        "HDR", "Audio channels", "Audio language"]
    assert [change_name(change_type, mid_sentence=True) for change_type in ("hdr_status", "video_codec")] == [
        "HDR", "video codec"]


def test_grouped_messages_name_each_kind_in_plain_words():
    payload = render_shipped("new_items_by_event.j2", group_context(
        "new_item", [sample_item("AudioBook"), sample_item("MusicVideo"), sample_item("MusicAlbum")]))

    assert [field["name"] for field in payload["embeds"][0]["fields"]] == [
        "Audiobook: Project Hail Mary", "Music video: Thriller", "Album: A Night at the Opera"]


@pytest.mark.parametrize("name", ["upgraded_items_by_event.j2", "upgraded_items_by_type.j2",
                                  "upgraded_items_grouped.j2"])
def test_upgrade_batches_show_each_change(name):
    payload = render_shipped(name, group_context("upgraded_item", [sample_item("Movie")]))

    values = " ".join(field["value"] for field in payload["embeds"][0]["fields"])
    assert "1080p → **4K**" in values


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
