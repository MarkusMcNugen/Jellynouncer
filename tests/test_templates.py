"""Template storage and rendering: names stay inside the template directory, and rendering is sandboxed."""
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2.exceptions import SecurityError

from jellynouncer.config_models import DiscordConfig
from jellynouncer.discord_services import DiscordNotifier
from jellynouncer.template_files import create_template_environment, restore_default_template, template_path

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


async def test_validate_all_templates_reports_every_shipped_template():
    notifier = DiscordNotifier(DiscordConfig())
    notifier.template_dir = str(SHIPPED_TEMPLATES)
    notifier.jinja_env = create_template_environment(SHIPPED_TEMPLATES)

    results = await notifier.validate_all_templates()

    assert sorted(results) == sorted(path.name for path in SHIPPED_TEMPLATES.glob("*.j2"))
    for name in ("new_item.j2", "new_item-compact.j2", "upgraded_item-compact.j2"):
        assert results[name]["status"].startswith("✅"), (name, results[name])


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
