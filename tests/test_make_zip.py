"""The release zip (packaging/make_zip.py) unpacks every file as it was, also on a drive where
Windows makes 8.3 short names (USG-90~10.png gets the alias USG-90~1.PNG)."""
from __future__ import annotations

import shutil
import sys
import zipfile

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "packaging"))
from make_zip import make_zip, short_name_first  # noqa: E402


def test_names_that_look_like_short_names_go_first():
    names = ["icons/USG-90.png", "icons/USG-90~10.png", "icons/USG-90~2.png", "icons/PW7A2~10.png",
             "icons/M417-A2~3.png", "_internal/python312.dll", "README.md"]
    assert sorted(names, key=short_name_first) == [
        "icons/PW7A2~10.png", "icons/USG-90~2.png",                       # 8.3 names with a ~
        "_internal/python312.dll", "icons/M417-A2~3.png", "icons/USG-90.png", "icons/USG-90~10.png", "README.md"]


@pytest.mark.parametrize("unpack", ["zipfile", "Expand-Archive"])
def test_every_file_unpacks_as_it_was(tmp_path, unpack):
    """Ten or more icons of a six-letter weapon: USG-90~2.png .. ~9 next to ~10 .. ~13."""
    top = tmp_path / "dist" / "bf6-shorts"
    (top / "icons").mkdir(parents=True)
    (top / "empty").mkdir()
    for n in ["", *(f"~{i}" for i in range(2, 14))]:
        (top / "icons" / f"USG-90{n}.png").write_bytes(f"icon {n}".encode())
    shutil.copytree(REPO / "icons", top / "shipped")                       # and the icons we ship
    z = tmp_path / "r.zip"
    make_zip(z, tmp_path / "dist", "bf6-shorts")
    out = tmp_path / "out"
    if unpack == "zipfile":                                                 # as the updater does
        with zipfile.ZipFile(z) as f:
            f.extractall(out)
    else:
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if not ps or sys.platform != "win32":
            pytest.skip("Windows PowerShell")
        import subprocess
        subprocess.run([ps, "-NoProfile", "-Command", f"Expand-Archive '{z}' '{out}'"], check=True,
                       capture_output=True)
    want = {p.relative_to(top): p.read_bytes() for p in top.rglob("*") if p.is_file()}
    got = {p.relative_to(out / "bf6-shorts"): p.read_bytes() for p in (out / "bf6-shorts").rglob("*") if p.is_file()}
    assert got == want
    assert (out / "bf6-shorts" / "empty").is_dir()
