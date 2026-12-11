"""2026-12-10 KSRE 实测暴露的两条口径，各自钉一条回归。

1. **预估必须按默认档算**：成品模式没有可改写的脚本引用，换格式只能靠实验项
   「成品强行转 WebP」的运行时重映射；旧版对大图一律按 60% 估，KSRE 预估 24%、
   保守档实跑 5.9%，差 4 倍。
2. **目录输入必须交付**：旧版只有压缩包输入才回包，目录输入把成品留在
   `_rtools_work/xxx-working-...` 里，输出目录只有报告，用户会以为没干活。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from rtools import analyzer
from rtools.models import AssetInfo, AssetKind
from tests.factories import make_renpy_dist


def _img(rel: str, size: int) -> AssetInfo:
    return AssetInfo(path=f"C:/fake/{rel}", rel=rel,
                     kind=AssetKind.IMAGE, size=size)


def test_dist_png_estimate_follows_default_preset():
    """成品模式：同名重压的实测比例（PNG 15%），不是转 WebP 的 60%。"""
    a = _img("bg/big.png", 10 * 1024 * 1024)
    entry = analyzer.analyze([a], "C:/fake", "dist").entries[0]
    assert entry.est_saving == int(a.size * 0.15)
    assert "成品强行转 WebP" in entry.issues[0].suggestion


def test_dist_jpg_estimate_follows_default_preset():
    a = _img("bg/big.jpg", 10 * 1024 * 1024)
    entry = analyzer.analyze([a], "C:/fake", "dist").entries[0]
    assert entry.est_saving == int(a.size * 0.08)


def test_project_estimate_keeps_conversion_upside():
    """工程模式有源码可改写引用，转 WebP 是常规路径，预估仍按 60%。"""
    a = _img("bg/big.png", 10 * 1024 * 1024)
    entry = analyzer.analyze([a], "C:/fake", "project").entries[0]
    assert entry.est_saving == int(a.size * 0.6)


def test_dist_folder_input_is_delivered_to_output(tmp_path):
    """目录输入：成品必须出现在输出目录，且结果里的路径指向它。"""
    from rtools.config import OptimizeOptions
    from rtools.pipeline import run_dist_smart

    dist = make_renpy_dist(tmp_path, "MyGame")
    out = tmp_path / "out"
    res = run_dist_smart(str(dist), OptimizeOptions(),
                         str(tmp_path / "work"), str(out))

    delivered = Path(res["working_dir"])
    assert delivered.parent == out
    assert delivered.name == "MyGame"
    assert (delivered / "game").is_dir()
    assert res["archive_output"] == str(delivered)
    # 原件没被动过（默认不 in_place）
    assert (dist / "game").is_dir()


def test_folder_redelivery_reuses_same_directory(tmp_path):
    """同名目录再跑一次：原地复用，不产生 MyGame-2 这种漂移。"""
    from rtools.config import OptimizeOptions
    from rtools.pipeline import run_dist_smart

    dist = make_renpy_dist(tmp_path, "MyGame")
    out = tmp_path / "out"
    work = str(tmp_path / "work")
    first = Path(run_dist_smart(str(dist), OptimizeOptions(), work, str(out))["working_dir"])
    second = Path(run_dist_smart(str(dist), OptimizeOptions(), work, str(out))["working_dir"])
    assert first == second
    assert [p.name for p in out.iterdir() if p.is_dir() and p.name.startswith("MyGame")] == ["MyGame"]

def test_video_suggestion_points_at_experimental_switch():
    """视频默认档不动，提示必须指向真实存在的实验项（旧文案说「二期功能」，已过时）。"""
    a = AssetInfo(path="C:/fake/v.mp4", rel="v.mp4",
                  kind=AssetKind.VIDEO, size=16 * 1024 * 1024)
    entry = analyzer.analyze([a], "C:/fake", "dist").entries[0]
    assert entry.est_saving is None
    assert "压缩视频" in entry.issues[0].suggestion

def test_remap_without_sources_warns_instead_of_silently_doing_nothing(tmp_path):
    """开了『成品强行转 WebP』但一张也转不了时，必须明说原因，不能只报「已注入脚本」。"""
    from rtools.config import OptimizeOptions
    from rtools.pipeline import run_dist

    dist = make_renpy_dist(tmp_path, "PackedGame")      # 图全在 RPA 里，且没有 .rpy 源码
    (dist / "game" / "script_version.txt").write_text("(8, 5, 3)", encoding="utf-8")
    res = run_dist(str(dist), OptimizeOptions(experimental_remap=True),
                   str(tmp_path / "work"), str(tmp_path / "out"))

    assert any("一张也没转" in w for w in res["warnings"]), res["warnings"]
    assert res["remapped"] == 0

def test_refindex_prefilter_keeps_find_results(tmp_path):
    """find() 的 C 级子串预筛不能改判：命中与否必须与直接扫脚本一致。"""
    from rtools.refs import RefIndex

    game = tmp_path / "game"
    game.mkdir()
    (game / "images").mkdir()
    for name in ("a.png", "b.png", "c.png"):
        (game / "images" / name).write_bytes(b"x")
    (game / "script.rpy").write_text('image bg = "images/a.png"' + chr(10),
                                      encoding="utf-8")
    (game / "other.rpy").write_text('define x = "images/b.png"' + chr(10),
                                      encoding="utf-8")

    idx = RefIndex(str(game))
    assert idx.find("images/a.png") == [("script.rpy", 1)]
    assert idx.find("images/b.png") == [("other.rpy", 1)]
    assert idx.find("images/c.png") == []      # 没被引用
    # 预筛副本与逐文件文本一致
    assert idx.find("images/a.png") == [("script.rpy", 1)]

def test_conversion_bigger_than_original_warns(tmp_path, monkeypatch):
    """转 WebP 反而更大（保守档的常态）时必须告警，让用户知道换格式白干。"""
    import os

    from PIL import Image
    from rtools import pipeline
    from rtools.config import OptimizeOptions

    dist = make_renpy_dist(tmp_path, "ConvGame", with_rpa=False)
    # 噪声图：保证文件超过 preset.min_size_kb 门槛（梯度小图只有几百字节）
    img = dist / "game" / "images" / "bg_room.png"
    Image.frombytes("RGB", (512, 512), os.urandom(512 * 512 * 3)).save(img)
    (dist / "game" / "script.rpy").write_text(
        'image bg = "images/bg_room.png"' + chr(10), encoding="utf-8")
    monkeypatch.setattr(pipeline, "optimize_image",
                        lambda *a, **k: {"status": "skipped",
                                         "old_size": 100, "new_size": 120})

    res = pipeline.run_dist(str(dist), OptimizeOptions(preset="conservative"),
                            str(tmp_path / "w"), str(tmp_path / "o"))
    assert any("比原文件还大" in w for w in res["warnings"]), res["warnings"]
    assert any("均衡" in w for w in res["warnings"])

def test_no_static_image_refs_warns(tmp_path):
    """有源码、开了转换却一张没转成（脚本动态拼名）时必须说明，别让人以为转了。"""
    import os

    from PIL import Image
    from rtools import pipeline
    from rtools.config import OptimizeOptions

    dist = make_renpy_dist(tmp_path, "DynGame", with_rpa=False)
    img = dist / "game" / "images" / "bg_room.png"
    Image.frombytes("RGB", (512, 512), os.urandom(512 * 512 * 3)).save(img)
    # 脚本只写「用名字拼路径」，没有任何静态图片名
    (dist / "game" / "script.rpy").write_text(
        'label start:' + chr(10) + '    $ pic = "bg_" + "room" + ".png"' + chr(10),
        encoding="utf-8")

    res = pipeline.run_dist(str(dist), OptimizeOptions(preset="balanced"),
                            str(tmp_path / "w"), str(tmp_path / "o"))
    assert any("没有转换任何图片" in w for w in res["warnings"]), res["warnings"]

def test_max_image_dim_downscales_dist_images(tmp_path):
    """分辨率上限：只缩不放、同名写回（封包内资源也能降到），并计入节省。"""
    import os

    from PIL import Image
    from rtools import pipeline
    from rtools.config import OptimizeOptions

    dist = make_renpy_dist(tmp_path, "BigGame", with_rpa=False)
    img = dist / "game" / "images" / "bg_room.png"
    Image.frombytes("RGB", (2400, 1600), os.urandom(2400 * 1600 * 3)).save(img)

    res = pipeline.run_dist(str(dist),
                            OptimizeOptions(preset="balanced", max_image_dim=800),
                            str(tmp_path / "w"), str(tmp_path / "o"))
    out_img = Path(res["working_dir"]) / "game" / "images" / "bg_room.png"
    with Image.open(out_img) as im:
        assert max(im.size) <= 800
    assert res["saved_bytes"] > 0

def test_mkv_same_container_allowed(tmp_path, monkeypatch):
    """mkv 是游戏本来就在用的容器：同容器重编不新增兼容风险，不应被判『不支持』。"""
    import rtools.video_optimizer as vo
    monkeypatch.setattr(vo, "probe_video_codec", lambda p: "vp9")
    monkeypatch.setattr(vo, "find_ffmpeg", lambda: None)
    src = tmp_path / "v.mkv"
    src.write_bytes(b"x")
    with pytest.raises(RuntimeError, match="FFmpeg"):
        vo.compress_video(str(src), str(src))


def test_mkv_unsafe_codec_refused(tmp_path, monkeypatch):
    """mkv 里放 hevc：没有安全编码器，保守拒绝并说明原因。"""
    import rtools.video_optimizer as vo
    monkeypatch.setattr(vo, "probe_video_codec", lambda p: "hevc")
    monkeypatch.setattr(vo, "find_ffmpeg", lambda: "fake-ffmpeg")
    src = tmp_path / "v.mkv"
    src.write_bytes(b"x")
    res = vo.compress_video(str(src), str(src))
    assert res["status"] == "skipped"   # OptimizeResult 只在 ok 时为真
    assert "保留原文件" in res["reason"]

def test_remap_converts_images_inside_rpa(tmp_path):
    """封包内的图也要能换格式：重建时改名替换，旧条目剔除、新名字入包。"""
    import os

    from PIL import Image
    from rtools import pipeline, rpa as rpa_mod
    from rtools.config import OptimizeOptions

    dist = make_renpy_dist(tmp_path, "RpaGame")      # 图在 archive.rpa 里，无 .rpy 源码
    (dist / "game" / "script_version.txt").write_text("(8, 5, 3)", encoding="utf-8")
    # 换一张够大的噪声图进封包：梯度小图转 WebP 反而更大，会被判 skipped
    big = tmp_path / "big.png"
    Image.frombytes("RGB", (900, 900), os.urandom(900 * 900 * 3)).save(big)
    w = rpa_mod.RpaWriter(str(dist / "game" / "archive.rpa"))
    w.add("images/bg_room.png", big.read_bytes())
    w.close()

    res = pipeline.run_dist(str(dist),
                            OptimizeOptions(preset="aggressive",
                                            experimental_remap=True),
                            str(tmp_path / "w"), str(tmp_path / "o"))
    out = Path(res["working_dir"])
    assert (out / "game" / "rtools_remap.rpy").is_file()
    arc = rpa_mod.RpaArchive(str(out / "game" / "archive.rpa"))
    try:
        names = set(arc.names())
    finally:
        arc.close()
    assert "images/bg_room.webp" in names
    assert "images/bg_room.png" not in names

def test_downscale_and_convert_chain_on_one_image(tmp_path):
    """同一张图先降采样、再转 WebP：两刀都要记进清单（曾经的二选一）。"""
    import json
    import os

    from PIL import Image
    from rtools import pipeline, rpa as rpa_mod
    from rtools.config import OptimizeOptions

    dist = make_renpy_dist(tmp_path, "ChainGame")
    (dist / "game" / "script_version.txt").write_text("(8, 5, 3)", encoding="utf-8")
    big = tmp_path / "big.png"
    Image.frombytes("RGB", (1600, 1200), os.urandom(1600 * 1200 * 3)).save(big)
    w = rpa_mod.RpaWriter(str(dist / "game" / "archive.rpa"))
    w.add("images/bg_room.png", big.read_bytes())
    w.close()

    res = pipeline.run_dist(
        str(dist),
        OptimizeOptions(preset="aggressive", max_image_dim=800,
                        experimental_remap=True),
        str(tmp_path / "w"), str(tmp_path / "o"))

    ch = json.loads(Path(res["changelog"]).read_text(encoding="utf-8"))
    actions = [r["action"] for r in ch["records"]]
    assert "downscale" in actions, actions
    assert "convert" in actions, actions
    arc = rpa_mod.RpaArchive(str(Path(res["working_dir"]) / "game" / "archive.rpa"))
    try:
        names = set(arc.names())
    finally:
        arc.close()
    assert "images/bg_room.webp" in names

def test_project_mode_downscales_when_conversion_off(tmp_path):
    """工程模式关掉「PNG 转 WebP」后，分辨率上限照样生效（同名写回）。"""
    import os

    from PIL import Image
    from rtools import pipeline
    from rtools.config import OptimizeOptions
    from tests.factories import make_renpy_project

    proj = make_renpy_project(tmp_path, "Proj")
    img = proj / "game" / "images" / "bg_room.png"
    Image.frombytes("RGB", (2400, 1600), os.urandom(2400 * 1600 * 3)).save(img)

    res = pipeline.run_project(
        str(proj),
        OptimizeOptions(preset="balanced", max_image_dim=800,
                        convert_png_webp=False),
        str(tmp_path / "w"), str(tmp_path / "o"))
    out_img = Path(res["working_dir"]) / "game" / "images" / "bg_room.png"
    with Image.open(out_img) as im:
        assert max(im.size) <= 800
    assert res["saved_bytes"] > 0

def test_downscale_inside_rpa_without_remap(tmp_path):
    """没有源码、也不开 remap 时，封包内的图仍能降采样（同名写回 + 重建封包）。"""
    import os

    from PIL import Image
    from rtools import pipeline, rpa as rpa_mod
    from rtools.config import OptimizeOptions

    dist = make_renpy_dist(tmp_path, "RpaDim")
    big = tmp_path / "big.png"
    Image.frombytes("RGB", (2400, 1600), os.urandom(2400 * 1600 * 3)).save(big)
    w = rpa_mod.RpaWriter(str(dist / "game" / "archive.rpa"))
    w.add("images/bg_room.png", big.read_bytes())
    w.close()

    res = pipeline.run_dist(str(dist),
                            OptimizeOptions(preset="balanced", max_image_dim=800),
                            str(tmp_path / "w"), str(tmp_path / "o"))
    assert res["saved_bytes"] > 0
    arc = rpa_mod.RpaArchive(str(Path(res["working_dir"]) / "game" / "archive.rpa"))
    try:
        data = arc.read("images/bg_room.png")
    finally:
        arc.close()
    im = Image.open(__import__("io").BytesIO(data))
    assert max(im.size) <= 800

def test_analyze_estimate_accounts_for_image_cap():
    """analyze 带上分辨率上限后，预估要反映「缩到 N 能省多少」。"""
    a = AssetInfo(path="C:/fake/bg.png", rel="bg.png", kind=AssetKind.IMAGE,
                  size=4 * 1024 * 1024, width=2400, height=1600)
    entry = analyzer.analyze([a], "C:/fake", "dist", max_image_dim=800).entries[0]
    # 长边 2400 → 800，像素剩 1/9，估省约 8/9
    assert entry.est_saving >= int(a.size * 0.8)


def test_analyze_estimate_accounts_for_video_switch():
    """开了「压缩视频」才给视频预估（实测约省 25%）。"""
    a = AssetInfo(path="C:/fake/v.mkv", rel="v.mkv", kind=AssetKind.VIDEO,
                  size=3 * 1024 * 1024)
    off = analyzer.analyze([a], "C:/fake", "dist").entries[0]
    on = analyzer.analyze([a], "C:/fake", "dist", videos=True).entries[0]
    assert off.est_saving is None
    assert on.est_saving == int(a.size * 0.25)
