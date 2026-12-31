"""大映射表的成品、APK 交付与重跑回归。"""
import io
import json
from pathlib import Path
import random
import zipfile

import pytest
from PIL import Image

from rtools import apk, decompile, pipeline, remap, rpa
from rtools.config import OptimizeOptions
from rtools.models import Progress


def _png():
    out = io.BytesIO()
    Image.frombytes("RGB", (256, 256), random.Random(3).randbytes(256 * 256 * 3)).save(out, "PNG")
    return out.getvalue()


def _run(root, tmp_path):
    options = OptimizeOptions(preset="balanced", experimental_remap=True, use_cache=False)
    result = pipeline.run_dist(str(root), options, str(tmp_path / "w"), str(tmp_path / "out"))
    return Path(result["working_dir"]), result


def _game(tmp_path):
    game = tmp_path / "dist" / "game"
    game.mkdir(parents=True)
    (game / "script_version.txt").write_text("(8, 5, 0)", encoding="utf-8")
    (game / "bg.png").write_bytes(_png())
    return game


def test_upgrade_inline_and_merge_external_twice(tmp_path):
    game = _game(tmp_path)
    old = {f"img/{i}.png": f"img/{i}.webp" for i in range(remap.REMAP_V2_THRESHOLD - 1)}
    script, data = remap.build_remap_files(old, external_allowed=True)
    assert data is None
    (game / remap.REMAP_SCRIPT_NAME).write_text(script, encoding="utf-8")
    root, result = _run(game.parent, tmp_path / "first")
    assert result["remapped"] == 1
    merged = {**old, "bg.png": "bg.webp"}
    assert remap.read_installed_mapping(root / "game") == (merged, True)
    assert (root / "game" / remap.REMAP_SCRIPT_NAME).stat().st_size < 3072
    (root / "game" / "next.png").write_bytes(_png())
    second, _ = _run(root, tmp_path / "second")
    assert remap.read_installed_mapping(second / "game") == (
        {**merged, "next.png": "next.webp"}, True)
    assert (game / "bg.png").is_file()
    assert not (game / remap.REMAP_V2_DATA_NAME).exists()


@pytest.mark.parametrize("bad", [None, "{", '{"schema":3}', '{"schema":2,"exact":[],"dir_rules":{}}'])
def test_broken_external_table_stops_before_conversion(tmp_path, bad):
    game = _game(tmp_path)
    (game / remap.REMAP_SCRIPT_NAME).write_text(remap.build_remap_v2_files({})[0], encoding="utf-8")
    if bad is not None:
        (game / remap.REMAP_V2_DATA_NAME).write_text(bad, encoding="utf-8")
    root, result = _run(game.parent, tmp_path)
    assert result["remapped"] == 0
    assert (root / "game" / "bg.png").exists()
    assert any("旧映射解析失败" in w for w in result["warnings"])


@pytest.mark.parametrize("packed", [False, True])
def test_respect_foreign_json(tmp_path, monkeypatch, packed):
    game = _game(tmp_path)
    monkeypatch.setattr(remap, "REMAP_V2_THRESHOLD", 1)
    if packed:
        writer = rpa.RpaWriter(str(game / "assets.rpa"))
        writer.add(remap.REMAP_V2_DATA_NAME, b"original")
        writer.close()
    else:
        (game / remap.REMAP_V2_DATA_NAME).write_bytes(b"original")
    root, _ = _run(game.parent, tmp_path)
    assert remap.read_installed_mapping(root / "game") == ({"bg.png": "bg.webp"}, False)
    target = root / "game" / remap.REMAP_V2_DATA_NAME
    if packed:
        assert not target.exists()
    else:
        assert target.read_bytes() == b"original"


@pytest.mark.parametrize("compile_ok,collision", [(True, False), (False, False), (True, True)])
def test_apk_data_requires_compiled_script(tmp_path, monkeypatch, compile_ok, collision):
    path = tmp_path / "game.apk"
    src = apk.game_rel_to_apk_entry("bg.png")
    data = apk.game_rel_to_apk_entry(remap.REMAP_V2_DATA_NAME)
    script = apk.game_rel_to_apk_entry(remap.REMAP_SCRIPT_NAME + "c")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(src, _png())
        z.writestr(apk.game_rel_to_apk_entry("script_version.txt"), "(8, 5, 0)")
        if collision:
            z.writestr(data, b"original")
    monkeypatch.setattr(remap, "REMAP_V2_THRESHOLD", 1)
    monkeypatch.setattr(apk.sdk_mod, "find_launcher", lambda sdk: "fake")
    monkeypatch.setattr(apk, "find_build_tools", lambda sdk: (None, None))
    seen = []

    def compile_script(text, sdk):
        seen.append(text)
        return b"compiled" if compile_ok else None

    monkeypatch.setattr(apk, "compile_remap_rpyc", compile_script)
    result = apk.slim_apk(str(path), "balanced", sdk=str(tmp_path), remap_convert=True)
    assert len(seen) == 1
    with zipfile.ZipFile(result["output"]) as z:
        assert (script in z.namelist()) == compile_ok
        assert (src in z.namelist()) != compile_ok
        assert (apk.game_rel_to_apk_entry("bg.webp") in z.namelist()) == compile_ok
        if collision:
            assert z.read(data) == b"original"
            assert "bg.png" in seen[0]
        elif compile_ok:
            assert json.loads(z.read(data))["exact"] == {"bg.png": "bg.webp"}
        else:
            assert data not in z.namelist()


def test_decompile_reports_packed_and_loose(tmp_path, monkeypatch):
    game = _game(tmp_path)
    writer = rpa.RpaWriter(str(game / "scripts.rpa"))
    writer.add("a.rpyc", b"dummy")
    writer.close()
    stats = iter([dict(decompiled=1, skipped=2, failed=[]),
                  dict(decompiled=2, skipped=3, failed=["a.rpyc"])])
    monkeypatch.setattr(decompile, "decompile_scripts", lambda path, **kwargs: next(stats))
    events = {}
    result = pipeline.run_dist(
        str(game.parent), OptimizeOptions(experimental_decompile=True, do_images=False),
        str(tmp_path / "work"), str(tmp_path / "out"),
        Progress(lambda stage, msg, code, params: events.update({code: params})))
    assert events["decompile_done"] == {"ok": 3, "skipped": 5, "failed": 1}
    assert any("1 个脚本反编译失败" in w for w in result["warnings"])


@pytest.mark.parametrize("use_remap", [True, False])
def test_only_deliver_rewritten_scripts(tmp_path, monkeypatch, use_remap):
    game = _game(tmp_path)
    (game / "keep.rpy").write_bytes(b"# original")
    (game / "unused.rpyc").write_bytes(b"compiled")
    writer = rpa.RpaWriter(str(game / "scripts.rpa"))
    writer.add("tl/de/common.rpyc", b"dummy")
    writer.add("images.rpyc", b"dummy")
    writer.close()

    def generate(root, *, created=None):
        found = list(Path(root).rglob("*.rpyc"))
        for item in found:
            script = item.with_suffix(".rpy")
            script.write_bytes(b'image bg = "bg.png"' if item.stem == "images" else b"# unused")
            if created is not None:
                created.add(script)
        return dict(decompiled=len(found), skipped=0, failed=[])

    monkeypatch.setattr(decompile, "decompile_scripts", generate)
    monkeypatch.setattr(pipeline.packager, "find_sdk", lambda explicit=None: None)
    result = pipeline.run_dist(
        str(game.parent), OptimizeOptions(experimental_decompile=True,
                                         experimental_remap=use_remap, use_cache=False),
        str(tmp_path / "work"), str(tmp_path / "out"))
    out = Path(result["working_dir"]) / "game"
    assert (out / "keep.rpy").read_bytes() == b"# original"
    assert (out / "unused.rpyc").read_bytes() == b"compiled"
    assert not (out / "unused.rpy").exists()
    assert not (out / "tl/de/common.rpy").exists()
    assert (out / "bg.webp").is_file()
    if use_remap:
        assert not (out / "images.rpy").exists()
        assert result["remapped"] == 1
    else:
        assert (out / "images.rpy").read_bytes() == b'image bg = "bg.webp"'
