"""Prints the shipped-template manifest: for each templates/*.j2, the SHA-256 of every version of it in this
repository's history, read with LF line endings, as JSON.

At startup Jellynouncer replaces a template that still matches one of these hashes (one the user never
edited) with the version this release ships. Run from the repository root after changing a template, and
save the output as jellynouncer/shipped_template_hashes.json; tests/test_template_refresh.py fails while a
shipped template is missing from it.

Usage: python tools/template_hashes.py
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jellynouncer.template_files import shipped_template_digest


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def main() -> int:
    manifest = {}
    for path in sorted(Path("templates").glob("*.j2")):
        relative = path.as_posix()
        commits = git("log", "--format=%H", "--", relative).decode().split()
        hashes = {shipped_template_digest(git("show", f"{commit}:{relative}")) for commit in commits}
        hashes.add(shipped_template_digest(path.read_bytes()))
        manifest[path.name] = sorted(hashes)
    json.dump(manifest, sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
