"""PR-08 tests: AST/pickletools hybrid scanner, Live2D/Spine texture protection, Remap v2 chained callbacks."""
from __future__ import annotations

import json
import pickle
import zlib
from pathlib import Path

from rtools import ast_scanner, remap


def test_live2d_and_spine_textures_are_protected(tmp_path: Path):
    game = tmp_path / "game"
    l2d = game / "live2d" / "hero"
    l2d.mkdir(parents=True)
    (l2d / "tex_00.png").write_bytes(b"png")
    (l2d / "hero.model3.json").write_text(
        json.dumps({"FileReferences": {"Textures": ["tex_00.png"]}}),
        encoding="utf-8",
    )
    sp = game / "spine"
    sp.mkdir(parents=True)
    (sp / "boss.png").write_bytes(b"png")
    (sp / "boss.atlas").write_text("\nboss.png\nsize: 1024,1024\nformat: RGBA8888\n", encoding="utf-8")

    prot = ast_scanner.find_protected_external_textures(game)
    assert "live2d/hero/tex_00.png" in prot
    assert "spine/boss.png" in prot


def test_extract_rpyc_strings_safe_zero_exec():
    # Craft a zlib-compressed pickle payload containing strings (never executed!)
    raw = zlib.compress(pickle.dumps(["images/bg_01.png", "voice/line_001.ogg"], protocol=2))
    found = ast_scanner.extract_rpyc_strings_safe(raw)
    assert "images/bg_01.png" in found
    assert "voice/line_001.ogg" in found


def test_scan_script_patterns_detects_dynamic_templates_and_ignores_comments(tmp_path: Path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "script.rpy").write_text(
        '# config.auto_voice = "ignored/{id}.ogg"\n'
        'define config.auto_voice = "voice/{id}.ogg"\n'
        'screen s:\n'
        '    imagebutton auto "gui/btn_%s.png"\n',
        encoding="utf-8",
    )
    res = ast_scanner.scan_script_patterns(game)
    assert res["auto_voice"] == ["voice/{id}.ogg"]
    assert res["auto_templates"] == ["gui/btn_%s.png"]


def test_remap_v2_external_json_and_chained_callbacks():
    rpy, js = remap.build_remap_v2_files(
        {"images/bg.png": "images/bg.webp"},
        dir_rules={"voice/": {".ogg": ".opus"}},
    )
    data = json.loads(js)
    assert data["schema"] == 2
    assert data["exact"]["images/bg.png"] == "images/bg.webp"
    assert data["dir_rules"]["voice/"][".ogg"] == ".opus"
    assert "init -999 python:" in rpy
    assert "init 999 python:" in rpy
    assert "RENPYSLIM_DISABLE_REMAP" in rpy
    assert len(rpy) < 3072
