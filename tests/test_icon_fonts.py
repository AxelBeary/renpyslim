"""图标/符号字体兼容回归（《青芽季遇》tabler-icons 现场）。

覆盖：
1. `.rpy` 字符串转义（\\uXXXX / \\UXXXXXXXX / \\xXX）还原进字符集与标签归属；
2. 图标字体（大量 PUA/兼容表意符）默认跳过子集化，displayable 的 font 属性
   引用 + 转义图标 + 无 `.rpyc` 输入时输出字体仍保留图标码位；
3. `renpyslim.toml` exclude 与 `--no-font-subset` 两种明确跳过方式；
4. 瘦身后 PUA/图标码位被删、保留字形骤减时给出明确告警，图标字体不再
   报“缺普通字母/标点”的误导性警告。
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest

from rtools import charset, font_guard, pipeline
from rtools.config import CharsetOptions, OptimizeOptions
from rtools.refs import RefIndex

ICON_CP_LIST = [
    0xE000, 0xE001, 0xE002, 0xEAE4, 0xF93F, 0xF0F3, 0xEEE0, 0xEA99,
    0xED51, 0xEA19, 0xE010, 0xE011, 0xE012, 0xE013, 0xE014, 0xE015,
]


def _make_ttf(path: Path, chars, *, points: int = 120) -> None:
    """生成 >256KB 的最小 TrueType 字体（字形为近圆多边形，体积可控）。"""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    fb = FontBuilder(1000, isTTF=True)
    chars = list(dict.fromkeys(chars))
    names = ["uni%04X" % ord(c) for c in chars]
    fb.setupGlyphOrder([".notdef"] + names)
    fb.setupCharacterMap({ord(c): n for c, n in zip(chars, names)})

    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    for i, n in enumerate(names):
        pen = TTGlyphPen(None)
        r = 300 + (i % 17) * 8
        for k in range(points):
            a = 2 * math.pi * k / points
            x = 500 + r * math.cos(a)
            y = 500 + r * math.sin(a)
            if k == 0:
                pen.moveTo((round(x), round(y)))
            else:
                pen.lineTo((round(x), round(y)))
        pen.closePath()
        glyphs[n] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (600, 0) for n in [".notdef"] + names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "RToolsIconTest", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200,
                usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))


@pytest.fixture(scope="module")
def icon_font(tmp_path_factory) -> Path:
    """图标/符号字体夹具：约 1200 个图标码位（含 U+F93F / U+EAE4），>256KB。"""
    chars = [chr(c) for c in range(0xE000, 0xE000 + 1200)]
    for cp in (0xEAE4, 0xF93F):
        if chr(cp) not in chars:
            chars.append(chr(cp))
    p = tmp_path_factory.mktemp("iconfont") / "tabler-icons.ttf"
    _make_ttf(p, chars)
    assert p.stat().st_size >= 256 * 1024
    return p


@pytest.fixture(scope="module")
def text_font(tmp_path_factory) -> Path:
    """普通正文+少量图标码位的文本字体：ASCII + 大量汉字 + 6 个 PUA，>256KB。"""
    chars = ([chr(c) for c in range(0x20, 0x7F)]
             + [chr(c) for c in range(0x4E00, 0x4E00 + 1200)]
             + ["你", "好"]
             + [chr(c) for c in range(0xE010, 0xE016)])
    p = tmp_path_factory.mktemp("textfont") / "text.ttf"
    _make_ttf(p, chars)
    assert p.stat().st_size >= 256 * 1024
    return p


def _make_project(tmp_path, name, font_src, font_rel, script_text, *,
                  toml_text: str | None = None) -> Path:
    proj = tmp_path / name
    game = proj / "game"
    font_dst = game / font_rel
    font_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(font_src), str(font_dst))
    (game / "script.rpy").write_text(script_text, encoding="utf-8")
    if toml_text is not None:
        (proj / "renpyslim.toml").write_text(toml_text, encoding="utf-8")
    return proj


def _run_project(proj: Path, tmp_path: Path, monkeypatch, **kwargs) -> dict:
    """跑工程优化；关掉外部 SDK 查找，避免本机 SDK 影响用例。"""
    monkeypatch.setattr(pipeline.packager, "find_sdk", lambda explicit=None: None)
    opts = OptimizeOptions(preset="balanced", do_images=False, do_audio=False,
                           use_cache=False, **kwargs)
    return pipeline.run_project(
        str(proj), opts, str(tmp_path / "work"), str(tmp_path / "out"))


def _cmap(path: Path) -> set[int]:
    from fontTools.ttLib import TTFont
    f = TTFont(str(path), fontNumber=0, lazy=True)
    try:
        return set((f.getBestCmap() or {}).keys())
    finally:
        f.close()


# ---------------------------------------------------------------------------
# 1. 转义字符扫描
# ---------------------------------------------------------------------------

def test_script_escapes_enter_charset_and_font_tags(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "script.rpy").write_text(
        'label start:\n'
        '    $ a = "\\uf93f"\n'
        '    $ b = "\\U0001F600"\n'
        '    $ c = "\\ueae4"\n'
        '    $ d = r"\\ue001"\n'
        '    $ e = "\\\\ue002"\n'
        '    $ f = f"\\ue003{x}"\n'
        '    e "{font=fonts/tag.ttf}\\uf93f{/font}"\n',
        encoding="utf-8")
    chars, _ = charset.extract_charset(str(game), CharsetOptions())
    assert "\uf93f" in chars          # \\uf93f 还原
    assert "\ueae4" in chars          # \\ueae4 还原
    assert "\U0001f600" in chars       # \\UXXXXXXXX 还原
    assert "\ue003" in chars          # f-string 里的转义照样还原
    assert "\ue001" not in chars      # 原始串不还原
    assert "\ue002" not in chars      # 转义的反斜杠不还原
    tag_map = charset.collect_font_tag_chars(str(game))
    assert "\uf93f" in tag_map["fonts/tag.ttf"]


def test_dist_and_sources_decoding(tmp_path):
    dist = tmp_path / "dist" / "game"
    dist.mkdir(parents=True)
    script = dist / "script.rpy"
    script.write_text(
        'label start:\n    $ icon = "\\uf93f"\n    $ icon2 = "\\ueae4"\n',
        encoding="utf-8")
    chars, _ = charset.extract_charset_dist(str(dist), CharsetOptions())
    assert "\uf93f" in chars and "\ueae4" in chars
    chars2, _ = charset.extract_charset_sources([str(script)], CharsetOptions())
    assert "\uf93f" in chars2 and "\ueae4" in chars2


def test_apk_charset_extraction_decodes_rpy_escapes(tmp_path):
    import zlib
    from rtools import apk
    root = tmp_path / "apkwork"
    root.mkdir()
    (root / "script.rpy").write_text(
        'label start:\n    $ icon = "\\uf93f"\n    $ pua = "\\ueae4"\n',
        encoding="utf-8")
    (root / "compiled.rpyc").write_bytes(zlib.compress("存档".encode("utf-8")))
    chars = apk._extract_charset_from_apk(root, CharsetOptions())
    assert "\uf93f" in chars and "\ueae4" in chars and "存" in chars


# ---------------------------------------------------------------------------
# 2. 图标字体保护与显式跳过
# ---------------------------------------------------------------------------

def test_icon_font_preserved_with_font_attr_escape_and_no_rpyc(
        tmp_path, icon_font, monkeypatch):
    proj = _make_project(
        tmp_path, "IconGame", icon_font, "fonts/tabler-icons.ttf",
        'screen mail():\n'
        '    text ("\\ueae4" if opened else "\\uf93f") font "tabler-icons.ttf" size 32\n')
    assert not list((proj / "game").rglob("*.rpyc"))
    res = _run_project(proj, tmp_path, monkeypatch)
    wd = Path(res["working_dir"])
    out_font = wd / "game" / "fonts" / "tabler-icons.ttf"
    assert out_font.read_bytes() == (proj / "game" / "fonts" / "tabler-icons.ttf").read_bytes()
    cmap = _cmap(out_font)
    assert 0xF93F in cmap and 0xEAE4 in cmap and 0xE000 in cmap
    assert res["font_slim_modes"]["fonts/tabler-icons.ttf"] == "preserved"
    audit = res["font_glyph_audit"]["fonts/tabler-icons.ttf"]
    assert audit["mode"] == "preserved" and audit["reason"] == "icon_glyphs"
    assert audit["glyphs_after"] == audit["glyphs_before"]
    assert audit["icon_glyphs_after"] == audit["icon_glyphs_before"] > 0
    assert any("图标/符号字体" in w and "跳过字体瘦身" in w
               for w in res["warnings"])
    # 图标字体不得再报“缺普通字母/标点”的误导性警告
    assert "fonts/tabler-icons.ttf" not in res["missing_glyphs"]
    assert not any("tabler-icons.ttf" in w and "没有的字" in w
                   for w in res["warnings"])
    # 转义图标真实进入扫描字符集（字符清单里可见）
    charlist = Path(res["charlist"]).read_text(encoding="utf-8")
    assert "\uf93f" in charlist and "\ueae4" in charlist
    # 引用计数确实认得 displayable 的 font 属性写法
    ref_index = RefIndex(str(proj / "game"))
    assert ref_index.font_attr_ref_count("fonts/tabler-icons.ttf") >= 1


def test_displayable_font_attr_font_is_recognised(tmp_path, text_font):
    """cmap 看不出图标（普通字母为主）但只经 displayable font 属性引用
    且几乎不覆盖游戏文本时，也按图标/符号字体保护。"""
    game = tmp_path / "game"
    (game / "fonts").mkdir(parents=True)
    shutil.copyfile(str(text_font), str(game / "fonts" / "text.ttf"))
    (game / "script.rpy").write_text(
        'screen s():\n    text "hi" font "text.ttf"\n'
        '    "' + "".join(chr(0x6000 + i) for i in range(3000)) + '"\n',
        encoding="utf-8")
    idx = RefIndex(str(game))
    chars, _ = charset.extract_charset(str(game), CharsetOptions())
    is_icon, reason, prof = font_guard.classify_font(
        str(game / "fonts" / "text.ttf"), rel="fonts/text.ttf",
        ref_index=idx, scanned_chars=chars)
    assert prof and prof["total"] > 0
    assert is_icon is True and reason == "displayable_font_attr"
    # 没有 displayable 引用时（只有 gui 变量定义）不误判成图标字体
    (game / "script.rpy").write_text(
        'define gui.text_font = "fonts/text.ttf"\n'
        '    "' + "".join(chr(0x6000 + i) for i in range(3000)) + '"\n',
        encoding="utf-8")
    idx2 = RefIndex(str(game))
    is_icon2, reason2, _ = font_guard.classify_font(
        str(game / "fonts" / "text.ttf"), rel="fonts/text.ttf",
        ref_index=idx2, scanned_chars=chars)
    assert is_icon2 is False and reason2 == ""


def test_toml_exclude_skips_font_subset(tmp_path, text_font, monkeypatch):
    script = ('define gui.text_font = "fonts/text.ttf"\n'
              'label start:\n    "你好 ABC"\n')
    proj = _make_project(
        tmp_path, "ExcludeGame", text_font, "fonts/text.ttf", script,
        toml_text='exclude = ["fonts/text.ttf"]\n')
    res = _run_project(proj, tmp_path, monkeypatch)
    wd = Path(res["working_dir"])
    out_font = wd / "game" / "fonts" / "text.ttf"
    assert out_font.read_bytes() == (proj / "game" / "fonts" / "text.ttf").read_bytes()
    audit = res["font_glyph_audit"]["fonts/text.ttf"]
    assert audit["mode"] == "excluded" and audit["reason"] == "project_exclude"
    assert res["font_slim_modes"]["fonts/text.ttf"] == "excluded"


def test_cli_no_font_subset_skips_all_fonts(tmp_path, text_font, monkeypatch, capsys):
    script = ('define gui.text_font = "fonts/text.ttf"\n'
              'label start:\n    "你好 ABC"\n')
    proj = _make_project(tmp_path, "NoSubsetGame", text_font, "fonts/text.ttf", script)
    import cli
    monkeypatch.setattr(pipeline.packager, "find_sdk", lambda explicit=None: None)
    code = cli.main([
        "optimize", str(proj), "--mode", "project", "--preset", "balanced",
        "--no-cache", "--no-font-subset",
        "--work-root", str(tmp_path / "work"),
        "--output", str(tmp_path / "out"),
    ])
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["ok"] is True
    res = data["result"]
    wd = Path(res["working_dir"])
    out_font = wd / "game" / "fonts" / "text.ttf"
    assert out_font.read_bytes() == (proj / "game" / "fonts" / "text.ttf").read_bytes()
    audit = res["font_glyph_audit"]["fonts/text.ttf"]
    assert audit["mode"] == "preserved" and audit["reason"] == "no_font_subset"
    assert res["font_slim_modes"]["fonts/text.ttf"] == "preserved"
    assert any("--no-font-subset" in w for w in res["warnings"])


# ---------------------------------------------------------------------------
# 3. 诊断：PUA/图标码位被删与字形骤减必须明确报出
# ---------------------------------------------------------------------------

def test_subset_audit_warnings_for_icon_drop_and_drastic_reduction():
    warns = font_guard.subset_result_warnings("fonts/x.ttf", {
        "glyphs_before": 5000, "glyphs_after": 7,
        "icon_glyphs_before": 4800, "icon_glyphs_after": 0,
        "pua_glyphs_before": 3000, "pua_glyphs_after": 0,
    })
    assert any("图标/私用区码位" in w and "PUA 原有 3000 个，保留 0 个" in w
               for w in warns)
    assert any("保留字形数大幅减少" in w and "5000 -> 7" in w for w in warns)
    # 正常瘦身（图标 0、保留比例正常）不应告警
    assert font_guard.subset_result_warnings("fonts/ok.ttf", {
        "glyphs_before": 44853, "glyphs_after": 4000,
        "icon_glyphs_before": 0, "icon_glyphs_after": 0,
        "pua_glyphs_before": 0, "pua_glyphs_after": 0,
    }) == []


def test_pipeline_warns_when_subset_deletes_pua_glyphs(
        tmp_path, text_font, monkeypatch):
    script = ('define gui.text_font = "fonts/text.ttf"\n'
              'label start:\n    "你好 ABC"\n')
    proj = _make_project(tmp_path, "PuaLostGame", text_font, "fonts/text.ttf", script)
    res = _run_project(proj, tmp_path, monkeypatch)
    wd = Path(res["working_dir"])
    out_font = wd / "game" / "fonts" / "text.ttf"
    assert out_font.stat().st_size < (proj / "game" / "fonts" / "text.ttf").stat().st_size
    audit = res["font_glyph_audit"]["fonts/text.ttf"]
    assert audit["reason"] == "subset"
    assert audit["pua_glyphs_before"] == 6
    assert audit["pua_glyphs_after"] == 0
    assert audit["glyphs_after"] < audit["glyphs_before"]
    assert any("图标/私用区码位" in w and "text.ttf" in w
               for w in res["warnings"])
    cmap = _cmap(out_font)
    assert 0xE010 not in cmap and 0xE015 not in cmap


def test_font_tool_warns_when_icon_glyphs_removed(tmp_path, text_font):
    from rtools import font_tool
    sources = tmp_path / "sources.txt"
    sources.write_text("你好 ABC", encoding="utf-8")
    res = font_tool.run_font_slim(
        str(text_font), [str(sources)], output_dir=str(tmp_path / "out"))
    assert any("图标/私用区码位" in w for w in res["warnings"])
    out = Path(res["outputs"][0]["out"])
    cmap = _cmap(out)
    assert 0xE010 not in cmap and 0xE015 not in cmap


@pytest.mark.parametrize("mode", ["project", "dist"])
@pytest.mark.parametrize("smaller_error", [True, False])
def test_no_savings_is_a_skip_only_for_valid_subsets(
        tmp_path, text_font, monkeypatch, mode, smaller_error):
    proj = _make_project(tmp_path, "FontGame", text_font, "text.ttf", 'define gui.text_font = "text.ttf"')

    def subset(*args):
        raise (pipeline.FontNotSmaller if smaller_error else ValueError)("test")

    monkeypatch.setattr(pipeline, "subset_font", subset)
    if mode == "project":
        result = _run_project(proj, tmp_path, monkeypatch)
    else:
        result = pipeline.run_dist(str(proj), OptimizeOptions(preset="balanced"),
                                   str(tmp_path / "work"), str(tmp_path / "out"))
    assert result["skipped"]["font"] == int(smaller_error)
    assert result["failed"]["font"] == int(not smaller_error)
    audit = next(iter(result["font_glyph_audit"].values()))
    assert audit["reason"] == ("not_smaller" if smaller_error else "failed")
    assert (Path(result["working_dir"]) / "game/text.ttf").read_bytes() == text_font.read_bytes()
