"""完美成品批次回归与端到端接线测试。"""
from __future__ import annotations

import pickle
import subprocess
import sys
import wave
import zipfile
import zlib
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageChops

from rtools import apk, image_optimizer, packager, pipeline, remap
from rtools.audio_optimizer import opus_bitrate_for_preset
from rtools.config import OptimizeOptions
from tests.factories import make_renpy_dist, make_renpy_project


def test_fake_alpha_stripped_for_webp_and_png(tmp_path: Path):
    """全 255 假透明 RGBA 图转 WebP 和原地优化 PNG 均应剥离冗余 Alpha。"""
    src_webp = tmp_path / "opaque_rgba.png"
    im = Image.linear_gradient("L").resize((512, 512)).convert("RGBA")
    im.save(src_webp, "PNG", optimize=False)

    dst_webp = tmp_path / "opaque_rgba.webp"
    res = image_optimizer.optimize_image(
        str(src_webp), str(dst_webp), quality=85, convert_webp=True)
    assert res["status"] == "ok"
    with Image.open(dst_webp) as out_im:
        assert out_im.mode == "RGB", "假透明转 WebP 后不应携带 Alpha 通道"

    src_png = tmp_path / "opaque_inplace.png"
    im.save(src_png, "PNG", optimize=False)
    res_png = image_optimizer.optimize_image(
        str(src_png), str(src_png), quality=85, convert_webp=False)
    assert res_png["status"] == "ok"
    with Image.open(src_png) as out_png:
        assert out_png.mode in ("RGB", "P"), "假透明 PNG 原地优化应剥离 Alpha"


def test_lossless_palette_png_exact_pixels(tmp_path: Path):
    """<=256 色纯色/UI RGB PNG 应无损转 8 位索引色且像素 0 误差。"""
    src = tmp_path / "ui_panel.png"
    im = Image.new("RGB", (600, 400), (24, 36, 48))
    for x in range(40, 560):
        for y in range(40, 120):
            im.putpixel((x, y), (220, 140, 50))
    im.save(src, "PNG", optimize=False)
    orig = im.copy()

    res = image_optimizer.optimize_image(str(src), str(src), quality=95)
    assert res["status"] == "ok"
    with Image.open(src) as out:
        assert out.mode == "P"
        diff = ImageChops.difference(orig, out.convert("RGB")).getbbox()
        assert diff is None, "索引色转换必须 100% 像素级无损"


def test_opus_gate_fail_closed_and_bitrate_helper(tmp_path: Path, monkeypatch):
    """Opus 门控 fail-closed：7.4+ 放行，7.3 拒绝，无版本且无 SDK 拒绝。"""
    monkeypatch.setattr(packager, "find_sdk", lambda explicit=None: None)
    g = tmp_path / "game"
    g.mkdir()
    opts = OptimizeOptions(audio_codec="opus")
    assert packager.opus_decision(opts, g) == (False, None)

    (g / "script_version.txt").write_text("(7, 3, 9)", encoding="utf-8")
    assert packager.opus_decision(opts, g) == (False, "script_version.txt")

    (g / "script_version.txt").write_text("(7, 4, 1)", encoding="utf-8")
    assert packager.opus_decision(opts, g) == (True, "script_version.txt")

    assert opus_bitrate_for_preset("balanced", channels=0) == 64
    assert opus_bitrate_for_preset("balanced", channels=1) == 48


def test_remap_chained_callback_runtime_and_roundtrip():
    """build_remap_script 兼具链式回调/递归保护/熔断，且保持 parse 往返兼容。"""
    mapping = {"images/bg.png": "images/bg.webp", "audio/vo.wav": "audio/vo.ogg"}
    script = remap.build_remap_script(mapping)
    assert "_renpyslim_wrap_callbacks" in script
    assert "prev_open" in script
    assert "RENPYSLIM_DISABLE_REMAP" in script
    assert "_renpyslim_local" in script
    assert "post_init" in script

    parsed, ok = remap.parse_remap_mapping(script)
    assert ok is True
    assert parsed == mapping


def test_ast_dynamic_protections_in_project(tmp_path: Path, monkeypatch):
    """imagebutton auto 与 config.auto_voice 保护匹配资源不被改名；list_files 触发警告。"""
    monkeypatch.setenv("RENPYSLIM_HOME", str(tmp_path / "home"))
    proj = make_renpy_project(tmp_path)
    game = proj / "game"
    (game / "gui").mkdir(parents=True, exist_ok=True)
    Image.linear_gradient("L").resize((256, 256)).convert("RGB").save(
        game / "gui" / "btn_idle.png", optimize=False)
    (game / "script.rpy").write_text(
        'screen s:\n'
        '    imagebutton auto "gui/btn_%s.png"\n'
        'init python:\n'
        '    _f = renpy.list_files()\n',
        encoding="utf-8",
    )
    opts = OptimizeOptions(preset="balanced", do_audio=False, do_fonts=False, use_cache=False)
    res = pipeline.run_project(
        str(proj), opts, str(tmp_path / "w"), str(tmp_path / "o"))
    wd = Path(res["working_dir"])
    assert (wd / "game" / "gui" / "btn_idle.png").exists(), "auto 模板匹配图不得改名"
    assert not (wd / "game" / "gui" / "btn_idle.webp").exists()
    assert any("imagebutton auto" in w for w in res["warnings"])
    assert any("list_files" in w for w in res["warnings"])


def test_project_accepts_mkv_videos(tmp_path: Path, monkeypatch):
    """工程模式应调度 .mkv 视频任务。"""
    monkeypatch.setenv("RENPYSLIM_HOME", str(tmp_path / "home"))
    proj = make_renpy_project(tmp_path)
    vid = proj / "game" / "movies" / "op.mkv"
    vid.parent.mkdir(parents=True, exist_ok=True)
    vid.write_bytes(b"MKV" * 1000)

    seen = []
    monkeypatch.setattr(pipeline, "find_ffmpeg", lambda: "fake-ffmpeg")

    def fake_compress(src, dst, preset="conservative", use_av1=False):
        seen.append(Path(src).name)
        return {"status": "skipped", "reason": "mock"}

    monkeypatch.setattr(pipeline, "compress_video", fake_compress)
    opts = OptimizeOptions(do_images=False, do_audio=False, do_fonts=False,
                           do_videos=True, use_cache=False)
    pipeline.run_project(str(proj), opts, str(tmp_path / "w"), str(tmp_path / "o"))
    assert seen == ["op.mkv"]


def test_renpyslim_toml_excludes_assets_in_project(tmp_path: Path, monkeypatch):
    """工程根目录下的 renpyslim.toml exclude 规则应在流水线中生效。"""
    monkeypatch.setenv("RENPYSLIM_HOME", str(tmp_path / "home"))
    proj = make_renpy_project(tmp_path)
    game = proj / "game"
    keep_img = game / "images" / "keep.png"
    Image.linear_gradient("L").resize((600, 600)).convert("RGB").save(keep_img, optimize=False)
    (game / "script.rpy").write_text('image k = "images/keep.png"\n', encoding="utf-8")
    (proj / "renpyslim.toml").write_text(
        'exclude = ["images/keep.png"]\n', encoding="utf-8")

    opts = OptimizeOptions(preset="balanced", do_audio=False, do_fonts=False, use_cache=False)
    res = pipeline.run_project(str(proj), opts, str(tmp_path / "w"), str(tmp_path / "o"))
    wd = Path(res["working_dir"])
    assert (wd / "game" / "images" / "keep.png").exists()
    assert not (wd / "game" / "images" / "keep.webp").exists()


def _build_rpa_with_png(rpa_path: Path, png_bytes: bytes) -> None:
    key = 0x42424242
    placeholder = b"RPA-3.0 " + b"X" * 16 + b" " + b"X" * 8 + b"\n"
    body = bytearray(placeholder)
    body += b"Made with Ren'Py."
    off = len(body)
    body += png_bytes
    entries = {"images/cg.png": [(off ^ key, len(png_bytes) ^ key, b"")]}
    idx_off = len(body)
    idx = zlib.compress(pickle.dumps(entries, 2))
    rpa_path.write_bytes(
        b"RPA-3.0 %016x %08x\n" % (idx_off, key)
        + body[len(placeholder):] + idx)


def test_dist_rpa_quantize_and_html_report_and_saved_by_kind(tmp_path: Path, monkeypatch):
    """成品模式 RPA 内 PNG 量化走账本事务，且输出 report.html 与 saved_by_kind。"""
    import io
    import os
    monkeypatch.setenv("RENPYSLIM_HOME", str(tmp_path / "home"))
    dist = tmp_path / "DistGame"
    game = dist / "game"
    game.mkdir(parents=True)
    im = Image.new("RGB", (320, 320))
    im.frombytes(os.urandom(320 * 320 * 3))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    _build_rpa_with_png(game / "data.rpa", buf.getvalue())

    opts = OptimizeOptions(
        preset="balanced", do_audio=False, do_fonts=False,
        png_quant=True, use_cache=False)
    res = pipeline.run_dist(str(dist), opts, str(tmp_path / "w"), str(tmp_path / "o"))

    assert res["saved_bytes"] > 0
    assert sum(res["saved_by_kind"].values()) == res["saved_bytes"]
    assert res["saved_by_kind"]["image"] > 0
    html_p = Path(res["html_report"])
    assert html_p.is_file()
    assert "成品瘦身审计报告" in html_p.read_text(encoding="utf-8")


def test_dist_audio_remap_and_smart_soft_lint(tmp_path: Path, monkeypatch):
    """成品模式 remap 支持音频转换，且软 lint 按主版本匹配决定是否运行。"""
    import os
    monkeypatch.setenv("RENPYSLIM_HOME", str(tmp_path / "home"))
    dist = make_renpy_dist(tmp_path, with_rpa=False)
    game = dist / "game"
    (game / "script_version.txt").write_text("(8, 3, 2)", encoding="utf-8")
    (game / "audio").mkdir(exist_ok=True)
    wav = game / "audio" / "line.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(os.urandom(22050 * 2))

    # 模拟音频转换与匹配版本的 SDK lint
    monkeypatch.setattr(pipeline, "find_ffmpeg", lambda: "fake-ffmpeg")

    def fake_convert(src, dst, br, *, channels=0):
        Path(dst).write_bytes(b"OGG" * 100)
        return {"status": "ok", "path": dst,
                "old_size": Path(src).stat().st_size, "new_size": 300}

    monkeypatch.setattr(pipeline, "convert_audio", fake_convert)
    monkeypatch.setattr(packager, "find_sdk", lambda explicit=None: "C:/fake-sdk")
    monkeypatch.setattr(packager, "sdk_version", lambda s: "Ren'Py 8.3.4")
    lint_calls = []

    def fake_lint(sdk, wd):
        lint_calls.append(wd)
        return {"ran": True, "ok": True, "summary": "通过", "suspects": [], "output": "OK"}

    monkeypatch.setattr(pipeline.verifier, "lint_project", fake_lint)

    opts = OptimizeOptions(
        preset="balanced", do_images=False, do_fonts=False,
        experimental_remap=True, use_cache=False)
    res = pipeline.run_dist(str(dist), opts, str(tmp_path / "w"), str(tmp_path / "o"))

    wd = Path(res["working_dir"])
    assert (wd / "game" / "audio" / "line.ogg").exists()
    assert not (wd / "game" / "audio" / "line.wav").exists()
    remap_script = (wd / "game" / remap.REMAP_SCRIPT_NAME).read_text(encoding="utf-8")
    assert "audio/line.wav" in remap_script
    assert len(lint_calls) == 1
    assert res["validation"]["ran"] is True and res["validation"]["ok"] is True

    # 主版本不一致时应安全跳过 lint
    monkeypatch.setattr(packager, "sdk_version", lambda s: "Ren'Py 7.6.0")
    lint_calls.clear()
    res2 = pipeline.run_dist(str(dist), opts, str(tmp_path / "w2"), str(tmp_path / "o2"))
    assert len(lint_calls) == 0
    assert res2["validation"]["ran"] is False
    assert any("主版本" in w for w in res2["warnings"])


def test_apk_d32_downscale_quant_and_breakdown(tmp_path: Path):
    """APK 瘦身接入图片长边上限、PNG 量化与 saved_by_kind（D32）。"""
    apk_p = tmp_path / "demo.apk"
    im = Image.linear_gradient("L").resize((2400, 1600)).convert("RGB")
    import io
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=False)
    with zipfile.ZipFile(apk_p, "w") as zf:
        zf.writestr("assets/x-game/x-images/x-cg.png", buf.getvalue())
        zf.writestr("assets/x-game/x-script_version.txt", "(8, 3, 2)")

    res = apk.slim_apk(
        str(apk_p), "balanced", max_image_dim=1280, png_quant=True)
    assert res["saved_bytes"] > 0
    assert res["total_before_bytes"] == apk_p.stat().st_size
    assert res["saved_by_kind"]["image"] > 0
    out_apk = Path(res["output"])
    assert out_apk.is_file()
    with zipfile.ZipFile(out_apk, "r") as zf:
        with Image.open(io.BytesIO(zf.read("assets/x-game/x-images/x-cg.png"))) as out_im:
            assert max(out_im.size) == 1280


def test_cli_help_and_web_api_and_frontend_new_hooks(tmp_path: Path, monkeypatch):
    """CLI 新参数、Web /api/slimapk 新字段及前端场景卡均已上线。"""
    for sub in ("optimize", "full", "slimapk", "package"):
        proc = subprocess.run(
            [sys.executable, "cli.py", sub, "--help"],
            capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert proc.returncode == 0
        if sub in ("optimize", "full"):
            assert "--audio-codec" in proc.stdout
            assert "--mono-audio" in proc.stdout
        if sub in ("full", "package"):
            assert "--archive-strategy" in proc.stdout
        if sub == "slimapk":
            assert "--max-image-dim" in proc.stdout
            assert "--videos" in proc.stdout
            assert "--png-quant" in proc.stdout

    from web import app as web_app
    captured = {}

    def fake_slim_apk(apk_path, preset_name, **kwargs):
        captured.update(kwargs)
        return {
            "output": apk_path, "total_before_bytes": 1000,
            "saved_bytes": 200, "saved_by_kind": {"image": 200},
            "changes": 1, "signed": False, "keystore": None, "warnings": [],
        }

    monkeypatch.setattr(web_app.apk, "slim_apk", fake_slim_apk)
    dummy_apk = tmp_path / "g.apk"
    dummy_apk.write_bytes(b"PK")
    client = TestClient(web_app.app, base_url="http://127.0.0.1")
    r = client.post("/api/slimapk", json={
        "path": str(dummy_apk), "preset": "balanced",
        "max_image_dim": 1280, "do_videos": True, "png_quant": True, "use_av1": True,
    })
    assert r.status_code == 200 and r.json()["ok"] is True
    job_id = r.json()["job"]
    import time
    for _ in range(50):
        st = client.get(f"/api/job/{job_id}").json()
        if st.get("status") != "running":
            break
        time.sleep(0.05)
    assert captured["max_image_dim"] == 1280
    assert captured["do_videos"] is True
    assert captured["png_quant"] is True
    assert captured["use_av1"] is True

    html = (Path(__file__).resolve().parents[1] / "web" / "static" / "index.html").read_text(encoding="utf-8")
    appjs = (Path(__file__).resolve().parents[1] / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'id="scenecards"' in html
    assert 'id="remapwarn"' in html
    assert 'id="apk_max_dim"' in html
    assert "function renderSavingsOverview" in appjs
    assert "function applyScene" in appjs
    assert "function probeAndRoute" in appjs
