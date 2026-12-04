"""PR-10 L2 integration invariants & L4 adversarial security tests using unified factories."""
from __future__ import annotations

import zipfile
from pathlib import Path
from PIL import Image
import pytest

from rtools import archives, config, pipeline, rpa
from tests.factories import make_renpy_apk, make_renpy_dist, make_renpy_project


@pytest.mark.integration
def test_l2_real_project_pipeline_invariants(tmp_path: Path):
    proj = make_renpy_project(tmp_path)
    orig_bg = (proj / "game" / "images" / "bg_room.png").read_bytes()

    opts = config.OptimizeOptions(preset="balanced")
    res = pipeline.run_project(str(proj), opts, str(tmp_path / "work"), str(tmp_path / "out"))
    # Source project untouched invariant
    assert (proj / "game" / "images" / "bg_room.png").read_bytes() == orig_bg
    # Output image decodable invariant
    work_game = Path(res["working_dir"]) / "game"
    imgs = list((work_game / "images").glob("bg_room.*"))
    assert len(imgs) == 1
    with Image.open(imgs[0]) as im:
        im.verify()


@pytest.mark.security
@pytest.mark.parametrize("bad_entry", [
    "../escape.txt",
    "/etc/passwd",
    "a/../../escape.txt",
    "C:\\Windows\\win.ini",
])
def test_l4_adversarial_zip_slip_matrix(tmp_path: Path, bad_entry: str):
    zp = tmp_path / "bad.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("safe/ok.txt", b"ok")
        zf.writestr(bad_entry, b"pwn")
    out = tmp_path / "extracted"
    archives.extract_archive(str(zp), str(out))
    assert (out / "safe" / "ok.txt").read_bytes() == b"ok"
    assert not (tmp_path / "escape.txt").exists()


@pytest.mark.unit
def test_factories_produce_valid_dist_and_apk(tmp_path: Path):
    dist = make_renpy_dist(tmp_path)
    with rpa.RpaArchive(str(dist / "game" / "archive.rpa")) as arc:
        assert "images/bg_room.png" in arc.names()
    apk_p = make_renpy_apk(tmp_path)
    assert apk_p.is_file() and zipfile.is_zipfile(apk_p)
