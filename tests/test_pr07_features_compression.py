"""PR-07 tests: renpyslim.toml rules, resolution cap + gui/sprite exemption, Opus gate, RPA by-type, case mismatch audit."""
from __future__ import annotations

from pathlib import Path
from PIL import Image

from rtools import analyzer, audio_optimizer, config, image_optimizer, packager, refs


def test_project_toml_config_rules_and_excludes(tmp_path: Path):
    (tmp_path / "renpyslim.toml").write_text(
        """
[defaults]
preset = "balanced"
exclude = ["game/gui/**"]

[[rules]]
pattern = "images/bg/**"
image_quality = 80
max_image_dim = 1920

[[rules]]
pattern = "audio/voice/**"
audio_codec = "opus"
audio_bitrate_k = 32
audio_channels = 1
""",
        encoding="utf-8",
    )
    pc = config.load_project_config(tmp_path)
    assert pc.is_excluded("game/gui/button.png") is True
    bg = pc.resolve_for_asset("images/bg/school.png")
    assert bg["exclude"] is False and bg["image_quality"] == 80 and bg["max_image_dim"] == 1920
    vo = pc.resolve_for_asset("audio/voice/c01.ogg")
    assert vo["audio_codec"] == "opus" and vo["audio_bitrate_k"] == 32 and vo["audio_channels"] == 1


def test_safe_downscale_image_exempts_gui_and_sprites(tmp_path: Path):
    # Large 2400x1350 opaque RGBA -> should downscale to 1200x675 and strip fake alpha
    big = tmp_path / "bg.png"
    Image.linear_gradient("L").resize((2400, 1350)).convert("RGBA").save(big, "PNG", optimize=False)
    r_gui = image_optimizer.safe_downscale_image(str(big), 1200, rel="gui/frame.png")
    assert r_gui["skipped"] is True and r_gui["reason"] == "gui_exempt"

    r_ok = image_optimizer.safe_downscale_image(str(big), 1200, rel="images/bg.png")
    assert r_ok["ok"] is True and r_ok["new_dim"] == (1200, 675)
    with Image.open(big) as im:
        assert im.mode == "RGB"

    # Sprite sheet 2000x200 (10:1) -> must be exempt
    spr = tmp_path / "sprite.png"
    Image.new("RGBA", (2000, 200), (10, 20, 30, 128)).save(spr, "PNG")
    r_spr = image_optimizer.safe_downscale_image(str(spr), 1200, rel="images/sprite.png")
    assert r_spr["skipped"] is True and r_spr["reason"] == "sprite_aspect_exempt"


def test_opus_engine_version_gate():
    assert audio_optimizer.check_opus_engine_compat((8, 3, 0)) is True
    assert audio_optimizer.check_opus_engine_compat((7, 4, 11)) is True
    assert audio_optimizer.check_opus_engine_compat((7, 3, 5)) is False
    assert audio_optimizer.check_opus_engine_compat(None) is False


def test_rpa_by_type_archive_script():
    s = packager.build_rpa_archive_script("by-type")
    for bucket in ("scripts", "images", "audio", "movies", "fonts"):
        assert f"'{bucket}'" in s


def test_find_case_mismatches_catches_windows_only_bugs(tmp_path: Path):
    game = tmp_path / "game"
    (game / "images").mkdir(parents=True)
    (game / "images" / "Hero_Happy.png").write_bytes(b"png")
    (game / "script.rpy").write_text('image hero = "images/hero_happy.png"\n', encoding="utf-8")
    idx = refs.RefIndex(str(game))
    mm = analyzer.find_case_mismatches(str(game), idx)
    assert len(mm) == 1
    assert mm[0]["referenced"] == "images/hero_happy.png"
    assert mm[0]["actual"] == "images/Hero_Happy.png"
