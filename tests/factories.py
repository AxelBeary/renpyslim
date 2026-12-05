"""统一合成测试 Fixture 工厂：按需生成合法的微型 Ren'Py 工程、成品、RPA、APK 与假 SDK。"""
from __future__ import annotations

import os
import zipfile
from pathlib import Path
from PIL import Image

from rtools import rpa


def fs_is_case_sensitive(path: Path) -> bool:
    """探测该目录所在文件系统是否区分大小写。

    POSIX 不等于大小写敏感：macOS 默认的 APFS 就是不区分大小写的，
    于是 a/CG.txt 与 a/cg.txt 会落到同一个文件上。凡是"两个变体并存"
    的用例都得先问这一句，而不是拿 os.name 当判据。
    """
    probe = path / "RpsCaseProbe.tmp"
    probe.write_text("x", encoding="utf-8")
    try:
        return not (path / "rpscaseprobe.tmp").exists()
    finally:
        probe.unlink(missing_ok=True)


def make_tiny_png(path: Path, size: tuple[int, int] = (256, 256), *, mode: str = "RGB") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.linear_gradient("L").resize(size).convert(mode)
    im.save(path, "PNG", optimize=False)
    return path


def make_renpy_project(
    tmp_path: Path,
    name: str = "DemoGame",
    *,
    with_media: bool = True,
    renpy_version: str = "(8, 3, 2)",
) -> Path:
    proj = tmp_path / name
    game = proj / "game"
    (game / "images").mkdir(parents=True, exist_ok=True)
    (game / "script_version.txt").write_text(renpy_version, encoding="utf-8")
    (game / "script.rpy").write_text(
        'image bg room = "images/bg_room.png"\n'
        'label start:\n'
        '    scene bg room\n'
        '    "你好，世界！Hello RenPySlim."\n',
        encoding="utf-8",
    )
    if with_media:
        make_tiny_png(game / "images" / "bg_room.png", (320, 180))
    return proj


def make_renpy_dist(
    tmp_path: Path,
    name: str = "DemoGame-pc",
    *,
    with_rpa: bool = True,
    unix_exec: bool = True,
) -> Path:
    dist = tmp_path / name
    game = dist / "game"
    game.mkdir(parents=True, exist_ok=True)
    launcher = dist / f"{name}.sh"
    launcher.write_text("#!/bin/sh\necho launch\n", encoding="utf-8")
    if unix_exec and os.name != "nt":
        os.chmod(launcher, 0o755)
    if with_rpa:
        img = make_tiny_png(tmp_path / "_tmp_bg.png", (256, 256))
        w = rpa.RpaWriter(str(game / "archive.rpa"))
        w.add("images/bg_room.png", img.read_bytes())
        w.close()
    else:
        make_tiny_png(game / "images" / "bg_room.png", (256, 256))
    return dist


def make_renpy_apk(tmp_path: Path, name: str = "demo.apk") -> Path:
    apk_path = tmp_path / name
    img = make_tiny_png(tmp_path / "_tmp_apk_bg.png", (256, 256))
    with zipfile.ZipFile(apk_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("AndroidManifest.xml", b"\x03\x00\x08\x00")
        zf.writestr("assets/x-game/x-script_version.txt", b"(8, 3, 2)")
        zf.writestr("assets/x-game/x-images/x-bg.png", img.read_bytes())
    return apk_path
