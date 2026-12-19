"""Zips the built program folder for a release: python make_zip.py <zip> <dist folder> <top folder name>.

Files whose names are already valid 8.3 names with a "~" (icons/USG-90~2.png) go in first.
Windows gives a long name such as USG-90~10.png a short alias like USG-90~1.PNG, and
USG-90~11.png gets USG-90~2.PNG. If those were unpacked first, USG-90~2.png would then open
the file behind that alias and write over USG-90~11.png. Expand-Archive stops there, and
Python's zipfile (which the updater uses) overwrites it without an error. Unpacked
afterwards, the long names get aliases that don't clash. (Icon names have no "~" any more,
see weapons.icon_file; this order stays for any file that has one.)
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

SHORT = re.compile(r"[^.]{1,8}(\.[^.]{0,3})?")


def short_name_first(rel: str) -> tuple:
    name = rel.rsplit("/", 1)[-1]
    return (not ("~" in name and SHORT.fullmatch(name)), rel.lower())


def make_zip(zip_path: Path, dist: Path, top: str) -> list[str]:
    root = dist / top
    rels = sorted((p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()), key=short_name_first)
    empty = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir() and not any(p.iterdir()))
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in empty:
            z.writestr(f"{top}/{rel}/", "")
        for rel in rels:
            z.write(root / rel, f"{top}/{rel}")
    return rels


if __name__ == "__main__":
    make_zip(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
