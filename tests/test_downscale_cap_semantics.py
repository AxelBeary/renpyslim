"""D36/D37：在交付物上核对长边、处理顺序和实际字节差额。"""
import io
import json
import random
from pathlib import Path

import pytest
from PIL import Image

from rtools import cache, pipeline, rpa
from rtools.config import OptimizeOptions
from rtools.image_optimizer import safe_downscale_image
from tests.factories import make_renpy_project


def _noise(size):
    pixels = random.Random(37).randbytes(size[0] * size[1] * 3)
    return Image.frombytes("RGB", size, pixels)


def _optimize(run, source, dest, **options):
    result = run(str(source), OptimizeOptions(do_audio=False, do_fonts=False, **options),
                 str(dest / "work"), str(dest / "out"))
    log = json.loads(Path(result["changelog"]).read_text(encoding="utf-8"))
    assert log["saved_bytes"] == result["saved_bytes"]
    return Path(result["working_dir"]), log


def test_jpeg_growth_requires_explicit_cap(tmp_path):
    src = tmp_path / "bg.jpg"
    _noise((128, 96)).save(src, quality=5, subsampling=2)
    original = src.read_bytes()
    assert safe_downscale_image(src, 120, quality=95)["reason"] == "not_smaller"
    assert src.read_bytes() == original
    result = safe_downscale_image(src, 120, quality=95, enforce_limit=True)
    assert result["ok"] and src.stat().st_size > len(original)
    with Image.open(src) as im:
        assert im.size == (120, 90)


@pytest.mark.parametrize("action", ["convert", "quantize"])
def test_project_cap_precedes_encoding_and_cached_output(tmp_path, monkeypatch, action):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(pipeline.packager, "find_sdk", lambda *args: None)
    source = make_renpy_project(tmp_path)
    image = source / "game/images/bg_room.png"
    _noise((256, 192)).save(image)
    output = Path("game/images/bg_room.webp" if action == "convert" else "game/images/bg_room.png")
    # 先缓存原尺寸产物，再跑两次上限，分别验冷缓存与命中。
    for index, cap in enumerate((0, 224, 224)):
        working, log = _optimize(pipeline.run_project, source, tmp_path / str(index),
                                 max_image_dim=cap, png_quant=action == "quantize")
        final = working / output
        with Image.open(final) as im:
            assert im.size == ((224, 168) if cap else (256, 192))
        records = [r for r in log["records"] if r["action"] in ("downscale", action)]
        assert [r["action"] for r in records] == (["downscale", action] if cap else [action])
        assert ("缓存命中" in records[-1]["detail"]) == (index == 2)
        assert log["saved_bytes"] == image.stat().st_size - final.stat().st_size
        if action == "convert":
            assert "images/bg_room.webp" in (working / "game/script.rpy").read_text(encoding="utf-8")


@pytest.mark.parametrize("run", [pipeline.run_project, pipeline.run_dist])
def test_cap_on_sub_kib_image(tmp_path, monkeypatch, run):
    monkeypatch.setattr(pipeline.packager, "find_sdk", lambda *args: None)
    source = make_renpy_project(tmp_path)
    image = source / "game/images/bg_room.png"
    assert image.stat().st_size < 1024
    working, log = _optimize(run, source, tmp_path, max_image_dim=160, use_cache=False)
    final = working / "game/images/bg_room.png"
    with Image.open(final) as im:
        assert im.size == (160, 90)
    assert [r["action"] for r in log["records"]].count("downscale") == 1
    assert log["saved_bytes"] == image.stat().st_size - final.stat().st_size


def test_rpa_keeps_capped_image_when_archive_grows(tmp_path):
    source = tmp_path / "dist"
    game = source / "game"
    game.mkdir(parents=True)
    data = io.BytesIO()
    _noise((128, 96)).save(data, format="JPEG", quality=5, subsampling=2)
    archive = game / "archive.rpa"
    writer = rpa.RpaWriter(str(archive), key=37)
    writer.add("bg.jpg", data.getvalue())
    writer.close()
    engine_images = [Path(folder) / "builtin.jpg" for folder in ("renpy", "lib", "assets/x-renpy")]
    for rel in engine_images:
        (source / rel).parent.mkdir(parents=True)
        (source / rel).write_bytes(data.getvalue())
    working, log = _optimize(pipeline.run_dist, source, tmp_path, max_image_dim=120, use_cache=False)
    for rel in engine_images:
        assert (working / rel).read_bytes() == data.getvalue()
    final = working / "game/archive.rpa"
    with rpa.RpaArchive(str(final)) as arc, Image.open(io.BytesIO(arc.read("bg.jpg"))) as im:
        assert im.size == (120, 90)
    assert log["saved_bytes"] == archive.stat().st_size - final.stat().st_size < 0
    actions = [r["action"] for r in log["records"]]
    assert actions.count("downscale") == actions.count("rpa_rebuild") == 1
