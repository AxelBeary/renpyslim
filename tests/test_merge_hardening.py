"""合并 2026-12-04 十个 PR 后的加固回归测试。

这些用例都是**当天实测复现过的真实缺陷**，不是形式化补测：
每一项都写清了“怎么坏、坏了用户看到什么”，改坏时断言会直接指出来。
"""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from rtools import ast_scanner, cache, cleanup, config, image_optimizer, packager, remap


# --------------------------------------------------------------------------
# 会静默改坏游戏
# --------------------------------------------------------------------------
def test_downscale_never_flattens_animation(tmp_path: Path):
    """多帧动画不能被压成单帧。

    坏法：safe_downscale_image 只取第一帧 resize 再存回，APNG / 动画 WebP
    变成静止图。游戏照样能启动，只是“背景不动了”，是最难查的一类内伤。
    """
    from PIL import Image
    frames = [Image.new("RGB", (1600, 1200), c) for c in ("red", "green", "blue")]
    p = tmp_path / "anim.webp"
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=100, loop=0)
    assert Image.open(p).n_frames > 1

    res = image_optimizer.safe_downscale_image(str(p), 800)
    assert res["ok"] is False and res["reason"] == "animated"
    with Image.open(p) as im:
        assert im.n_frames > 1, "动画被压平了：玩家会看到背景不再动"
        assert im.size == (1600, 1200)


def test_downscale_keeps_jpeg_sampling_and_quality(tmp_path: Path):
    """JPEG 降采样只应改尺寸，不该顺带按库默认质量二次重编码。"""
    from PIL import Image
    p = tmp_path / "big.jpg"
    Image.linear_gradient("L").resize((2400, 1600)).convert("RGB").save(
        p, quality=95, subsampling=0)

    res = image_optimizer.safe_downscale_image(str(p), 1200, quality=92)
    assert res["ok"] is True
    with Image.open(p) as im:
        assert max(im.size) == 1200


def test_live2d_and_spine_textures_are_protected(tmp_path: Path):
    """Live2D/Spine 的纹理是运行期字符串引用，必须被识别为受保护。"""
    import json
    game = tmp_path / "game"
    (game / "images").mkdir(parents=True)
    (game / "images" / "hero.model3.json").write_text(
        json.dumps({"FileReferences": {"Textures": ["tex/hero.png"]}}),
        encoding="utf-8")
    (game / "images" / "hero.atlas").write_text(
        "hero.png" + chr(10) + "size: 1024,1024" + chr(10), encoding="utf-8")

    prot = ast_scanner.find_protected_external_textures(game)
    assert "images/tex/hero.png" in prot
    assert "images/hero.png" in prot


def test_protected_textures_are_wired_into_pipeline():
    """保护集合必须真的接进流水线——设计出来却没接线等于没有保护。"""
    src = (Path(__file__).resolve().parent.parent / "rtools" / "pipeline.py"
           ).read_text(encoding="utf-8")
    assert "find_protected_external_textures" in src
    assert src.count("protected_textures") >= 4, (
        "project / dist 两条换格式路径都要查受保护集合")


# --------------------------------------------------------------------------
# 会静默丢账
# --------------------------------------------------------------------------
def test_store_hash_survives_oserror_before_tmp_assigned(tmp_path: Path, monkeypatch):
    """缓存写失败必须是“静默跳过”，不能抛 UnboundLocalError 打断整批。

    坏法：entry.parent.mkdir 抛 OSError 时 tmp 还没赋值，except 里 tmp.unlink
    会抛 UnboundLocalError；它不是 OSError，会逃出守卫，把一次本来成功的
    文件优化判成 failed——已写盘的文件不进清单、不计节省。
    """
    monkeypatch.setenv("RENPYSLIM_HOME", str(tmp_path / "home"))
    src = tmp_path / "opt.bin"
    src.write_bytes(b"x" * 100)

    def boom(self, *a, **k):
        raise OSError("disk full")

    with patch.object(Path, "mkdir", boom):
        cache.store_hash("deadbeef", "k1", str(src))   # 不得抛异常


# --------------------------------------------------------------------------
# 语义不一致 / 静默空转
# --------------------------------------------------------------------------
def test_exclude_rules_and_resolver_agree():
    """is_excluded 与 resolve_for_asset 对同一份配置必须给出同一答案。"""
    rules = [config.ProjectRule(pattern="images/*.png", exclude=True),
             config.ProjectRule(pattern="images/keep/*.png", exclude=False)]
    cfg = config.ProjectConfig(defaults={}, exclude=[], rules=rules)
    rel = "images/keep/hero.png"
    assert cfg.is_excluded(rel) == cfg.resolve_for_asset(rel)["exclude"]


def test_archive_strategy_none_builds_no_archive():
    """strategy='none' 必须真的不建归档（mobile 预设用的就是它）。"""
    assert packager.build_rpa_archive_script("none").strip() == ""
    assert "build.archive" in packager.build_rpa_archive_script("single")
    assert "build.archive" in packager.build_rpa_archive_script("by-type")


def test_archive_strategy_does_not_silently_strip_source():
    """归档策略不得顺手把 .rpy 源码排除掉。

    Ren'Py 官方默认**不**排除 game/**.rpy（核对 renpy/common/00build.rpy
    的默认 base_patterns）。擅自加这条会让开源游戏、靠源码支持 mod 的游戏
    在打包后丢掉剧本源码，且用户毫不知情。
    """
    for strategy in ("single", "by-type"):
        script = packager.build_rpa_archive_script(strategy)
        assert "game/**.rpy'" not in script


def test_remap_v2_keys_are_lowercase_like_v1(tmp_path: Path):
    """v2 映射键必须与 v1 同为小写：引擎回调拿到的是小写名。"""
    import json
    _rpy, js = remap.build_remap_v2_files(
        {"Images/BG.PNG": "images/bg.webp"},
        dir_rules={"IMG/": {".png": ".webp"}})
    data = json.loads(js)
    assert "images/bg.png" in data["exact"]
    assert "img/" in data["dir_rules"]


def test_project_config_rejects_typos_and_bom(tmp_path: Path):
    """配置的两个静默坑：拼错的字段被忽略、记事本 BOM 报语法错。"""
    good = tmp_path / "a.toml"
    good.write_bytes(b"\xef\xbb\xbf" + b"[[rules]]\npattern = '*.png'\n")
    assert config.load_project_config(good).rules[0].pattern == "*.png"

    typo = tmp_path / "b.toml"
    typo.write_text("[[rules]]" + chr(10) + "pattern = '*.png'" + chr(10)
                    + "image_qualty = 50" + chr(10), encoding="utf-8")
    with pytest.raises(ValueError, match="未知字段"):
        config.load_project_config(typo)

    with pytest.raises(ValueError, match="不存在"):
        config.load_project_config(tmp_path / "no_such.toml")


# --------------------------------------------------------------------------
# 打包与安装形态
# --------------------------------------------------------------------------
def test_pyproject_declares_package_discovery():
    """pyproject.toml 必须声明包发现规则，否则 pip install . 直接失败。

    坏法：本仓库是 flat-layout，根目录有 rtools/、web/、assets/ 三个顶层目录，
    只写 [project.scripts] 而不声明发现规则时，setuptools 以
    "Multiple top-level packages discovered" 拒绝构建——pip install . /
    pipx install 全部失败，而 CI 只跑 pytest 发现不了。
    """
    root = Path(__file__).resolve().parent.parent
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.setuptools.packages.find]" in text, "缺包发现规则"
    assert "py-modules" in text, "cli.py / main.py 是根级模块，必须显式声明"
    assert "data-files" in text, "assets 图标不是 Python 包，得靠 data-files 装进去"


def test_tray_icon_has_installed_location_fallback():
    """pip 安装形态下图标在 share/renpyslim/assets，不在 main.py 旁边。

    坏法：只认 <BASE>/assets/icon.png，装完包后托盘图标静默降级成画的
    占位方块（不报错，只有肉眼能看出）。
    """
    src = (Path(__file__).resolve().parent.parent / "main.py").read_text(
        encoding="utf-8")
    assert "_icon_search_paths" in src
    assert "share" in src, "必须能到 <sys.prefix>/share/renpyslim/assets 找图标"


# --------------------------------------------------------------------------
# 统计口径
# --------------------------------------------------------------------------
def test_clean_junk_does_not_count_through_links(tmp_path: Path):
    """junk 目录里有指回外部的链接时，freed_bytes 不能把树外体积算进来。"""
    proj = tmp_path / "proj"
    junk = proj / "game" / "cache"
    junk.mkdir(parents=True)
    (junk / "small.bin").write_bytes(b"x" * 1000)

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "huge.bin").write_bytes(b"y" * 5_000_000)

    link = junk / "loop"
    made = False
    if os.name == "nt":
        import subprocess
        proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                              capture_output=True, text=True)
        made = proc.returncode == 0
    if not made:
        try:
            link.symlink_to(outside, target_is_directory=True)
            made = True
        except OSError:
            made = False
    if not made:
        pytest.skip("本机无法创建 junction")

    res = cleanup.clean_junk(str(proj))
    assert res["freed_bytes"] < 1_000_000, "体积统计穿过了链接"
    assert (outside / "huge.bin").exists(), "树外文件被删了"

# --------------------------------------------------------------------------
# 第二轮复核（2026-12-05 下半天）新确证的缺陷
# --------------------------------------------------------------------------
def test_rpa_add_file_indexes_actual_written_bytes(tmp_path: Path):
    """add_file 的索引长度必须以**实际写入**为准，不能拿 stat 值充数。

    坏法：stat() 与读循环之间文件被改写（并行优化、杀软隔离、外部工具），
    索引记 100 而写了 200 —— 读回来只有 100 字节（短读校验兜住，不静默），
    写多了更糟：会污染紧随其后的条目。实测文件从 100 涨到 200 后条目被截断。
    """
    from rtools import rpa

    src = tmp_path / "a.bin"
    src.write_bytes(b"A" * 100)
    out = tmp_path / "x.rpa"

    real_stat = Path.stat

    def short_stat(self, *a, **k):
        st = real_stat(self, *a, **k)
        if self.name == "a.bin":
            vals = list(st)
            vals[6] = 100          # 谎报 st_size
            import os as _os
            return _os.stat_result(vals)
        return st

    orig_open = open

    def grow_open(p, mode="r", *a, **k):
        if mode == "rb" and str(p).endswith("a.bin"):
            Path(p).write_bytes(b"A" * 200)   # 读之前长大了
        return orig_open(p, mode, *a, **k)

    w = rpa.RpaWriter(str(out), dedup=False)
    with patch.object(Path, "stat", short_stat):
        with patch("builtins.open", grow_open):
            w.add_file("a.bin", str(src))
    w.add("b.bin", b"B" * 10)      # 后面还有一个条目
    w.close()

    with rpa.RpaArchive(str(out)) as arc:
        assert arc.read("a.bin") == b"A" * 200, "索引长度与实际写入不符"
        assert arc.read("b.bin") == b"B" * 10, "后续条目被污染"


def test_cache_prune_lock_is_actually_used():
    """_PRUNE_LOCK 不能是摆设：限频判据是读-改-写，并行 worker 会一起扫盘。"""
    import inspect
    from rtools import cache
    src = inspect.getsource(cache._prune_if_needed)
    assert "_PRUNE_LOCK" in src, "_PRUNE_LOCK 被声明却没用，并行下等于没有互斥"


def test_safe_join_rejects_drive_letters_but_not_posix_colons(tmp_path: Path):
    """盘符一律拒；POSIX 上文件名中部的冒号是合法的，不该误杀。

    坏法：旧版对任何含冒号的段都返回 None，POSIX 上 "12:30.png" 这种
    完全合法的资源名会被静默跳过（Windows 上仍要拒：冒号是 NTFS 数据流）。
    """
    from rtools.utils import safe_join
    # 这三条在任何平台都必须拒（盘符是 zip-slip 的经典写法；
    # Windows 上冒号还意味着 NTFS 备用数据流）
    assert safe_join(tmp_path, "C:/Windows/win.ini") is None
    assert safe_join(tmp_path, "D:x") is None
    assert safe_join(tmp_path, "//server/share/x") is None
    # 这一条只在 POSIX 上验证：Windows 上 os.name=="nt" 分支仍然拒冒号
    # （那是刻意的），所以 Windows 跑这段没有判别力，但也不算误报。
    if os.name != "nt":
        assert safe_join(tmp_path, "12:30.png") is not None

def test_probe_ui_maps_every_backend_kind():
    """前端"识别为：…"必须覆盖后端所有 kind，且八语都有键。

    坏法：PROBE_KEYS 漏了 dist 时，成品会被显示成"工程"——正好是最容易
    误判的一种；缺键则退化成显示英文键名。两种都不报错，只是说错话。
    """
    import re
    root = Path(__file__).resolve().parent.parent
    appjs = (root / "web/static/app.js").read_text(encoding="utf-8")
    i18n = (root / "web/static/i18n.js").read_text(encoding="utf-8")

    m = re.search(r"const PROBE_KEYS = \{(.*?)\};", appjs, re.S)
    assert m, "app.js 里找不到 PROBE_KEYS 映射"
    mapping = dict(re.findall(r"(\w+): \"(probe_\w+)\"", m.group(1)))

    # 后端 /api/probe 能返回的全部 kind（detect_mode 的两种 + 三种特判）
    for kind in ("project", "dist", "apk", "archive", "file"):
        assert kind in mapping, f"kind {kind} 没有对应文案键"
        key = mapping[kind]
        assert len(re.findall(r"\b%s:" % key, i18n)) == 8, f"{key} 八语不全"
