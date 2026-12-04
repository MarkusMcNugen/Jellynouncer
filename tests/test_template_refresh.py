"""Bringing unedited templates up to the shipped versions, and picking up template edits without a restart."""
import hashlib
import json
from pathlib import Path

from jellynouncer.template_files import (SHIPPED_TEMPLATE_HASHES, create_template_environment, refresh_unmodified_templates,
                                         shipped_template_digest)

SHIPPED_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def manifest(path, entries):
    path.write_text(json.dumps({name: [hashlib.sha256(content).hexdigest() for content in versions]
                                for name, versions in entries.items()}), encoding="utf-8")
    return path


async def test_the_template_list_marks_only_shipped_templates_as_built_in(tmp_path, monkeypatch):
    from jellynouncer import web_api
    (tmp_path / "new_item.j2").write_text("{}", encoding="utf-8")
    (tmp_path / "my_own.j2").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(web_api.web_service, "templates_dir", lambda: tmp_path)

    listed = {template["name"]: template["is_default"] for template in await web_api.web_service.get_templates()}

    assert listed == {"new_item": True, "my_own": False}


def test_every_shipped_template_is_in_the_manifest():
    shipped_hashes = json.loads(SHIPPED_TEMPLATE_HASHES.read_text(encoding="utf-8"))
    for path in SHIPPED_TEMPLATES.glob("*.j2"):
        assert shipped_template_digest(path.read_bytes()) in shipped_hashes.get(path.name, []), (
            f"{path.name} changed: regenerate jellynouncer/shipped_template_hashes.json with tools/template_hashes.py")


def test_an_unedited_old_template_is_replaced_and_an_edited_one_kept(tmp_path):
    defaults, templates = tmp_path / "defaults", tmp_path / "templates"
    defaults.mkdir()
    templates.mkdir()
    (defaults / "new_item.j2").write_bytes(b"new release")
    (defaults / "upgraded_item.j2").write_bytes(b"new release")
    (templates / "new_item.j2").write_bytes(b"old release")
    (templates / "upgraded_item.j2").write_bytes(b"old release, edited by the user")
    (templates / "custom_mine.j2").write_bytes(b"custom")
    hashes = manifest(tmp_path / "hashes.json", {"new_item.j2": [b"old release"], "upgraded_item.j2": [b"old release"]})

    replaced = refresh_unmodified_templates(templates, defaults, hashes)

    assert replaced == ["new_item.j2"]
    assert (templates / "new_item.j2").read_bytes() == b"new release"
    assert (templates / "upgraded_item.j2").read_bytes() == b"old release, edited by the user"
    assert (templates / "custom_mine.j2").read_bytes() == b"custom"


def test_a_shipped_version_saved_with_crlf_endings_is_replaced_and_a_current_one_is_left_as_it_is(tmp_path):
    defaults, templates = tmp_path / "defaults", tmp_path / "templates"
    defaults.mkdir()
    templates.mkdir()
    (defaults / "new_item.j2").write_bytes(b"new\nrelease\n")
    (defaults / "upgraded_item.j2").write_bytes(b"new\nrelease\n")
    (templates / "new_item.j2").write_bytes(b"old\r\nrelease\r\n")
    (templates / "upgraded_item.j2").write_bytes(b"new\r\nrelease\r\n")
    hashes = manifest(tmp_path / "hashes.json", {"new_item.j2": [b"old\nrelease\n"],
                                                 "upgraded_item.j2": [b"old\nrelease\n", b"new\nrelease\n"]})

    replaced = refresh_unmodified_templates(templates, defaults, hashes)

    assert replaced == ["new_item.j2"]
    assert (templates / "new_item.j2").read_bytes() == b"new\nrelease\n"
    assert (templates / "upgraded_item.j2").read_bytes() == b"new\r\nrelease\r\n"


def test_nothing_happens_without_a_defaults_directory(tmp_path):
    assert refresh_unmodified_templates(tmp_path, tmp_path / "missing", SHIPPED_TEMPLATE_HASHES) == []


def test_a_template_saved_on_disk_is_used_on_its_next_render(tmp_path):
    template = tmp_path / "t.j2"
    template.write_text("first", encoding="utf-8")
    environment = create_template_environment(tmp_path)
    assert environment.get_template("t.j2").render() == "first"

    template.write_text("second", encoding="utf-8")
    stat = template.stat()
    import os
    os.utime(template, (stat.st_atime, stat.st_mtime + 5))

    assert environment.get_template("t.j2").render() == "second"
