"""Bringing unedited templates up to the shipped versions, and picking up template edits without a restart."""
import hashlib
import json
from pathlib import Path

from jellynouncer.template_files import SHIPPED_TEMPLATE_HASHES, create_template_environment, refresh_unmodified_templates

SHIPPED_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def manifest(path, entries):
    path.write_text(json.dumps({name: [hashlib.sha256(content).hexdigest() for content in versions]
                                for name, versions in entries.items()}), encoding="utf-8")
    return path


def test_every_shipped_template_is_in_the_manifest():
    shipped_hashes = json.loads(SHIPPED_TEMPLATE_HASHES.read_text(encoding="utf-8"))
    for path in SHIPPED_TEMPLATES.glob("*.j2"):
        content = path.read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(content).hexdigest() in shipped_hashes.get(path.name, []), (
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
