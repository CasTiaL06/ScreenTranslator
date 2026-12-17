"""Release-version helper used by the Windows build (packaging/build_windows.ps1).

  python tools/stamp_version.py --normalize v0.2.2   -> prints 0.2.2   (strips a leading v, validates)
  python tools/stamp_version.py 0.2.2                -> rewrites __version__ in version.py (working copy only)
  python tools/stamp_version.py --show               -> prints the version currently in version.py

The release version comes from the Git tag, so nobody has to edit version.py by hand. The only check is that the
value can be used in file names and as an installer version; it is NOT compared with the value in the repository.
"""
from __future__ import annotations

import pathlib
import re
import sys

VERSION_FILE = pathlib.Path(__file__).resolve().parent.parent / "version.py"
VERSION_PATTERN = r"^[0-9A-Za-z][0-9A-Za-z._+-]*$"          # keep identical to the 'Resolve version' step of the workflow
_LINE = re.compile(r'^__version__ = ".*"$', re.MULTILINE)


def normalize_version(raw: str) -> str:
    v = (raw or "").strip()
    if v[:1] in ("v", "V"):
        v = v[1:]
    if not re.match(VERSION_PATTERN, v):
        raise ValueError(f"'{raw}' is not usable as a version (allowed: letters, digits, . _ + -)")
    return v


def stamp(version: str, path: pathlib.Path = VERSION_FILE) -> str:
    v = normalize_version(version)
    text = path.read_text("utf-8")
    if not _LINE.search(text):
        raise ValueError(f"no __version__ line found in {path}")
    path.write_text(_LINE.sub(lambda _m: f'__version__ = "{v}"', text, count=1), "utf-8", newline="\n")
    return v


def current(path: pathlib.Path = VERSION_FILE) -> str:
    m = re.search(r'^__version__ = "(.*)"$', path.read_text("utf-8"), re.MULTILINE)
    if not m:
        raise ValueError(f"no __version__ line found in {path}")
    return m.group(1)


def main(argv: list[str]) -> int:
    try:
        if argv[:1] == ["--show"]:
            print(current())
        elif argv[:1] == ["--normalize"] and len(argv) == 2:
            print(normalize_version(argv[1]))
        elif len(argv) == 1 and not argv[0].startswith("--"):
            print(stamp(argv[0]))
        else:
            print(__doc__)
            return 2
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
