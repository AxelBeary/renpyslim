"""7-Zip 级 RPA 封包箱、旗舰压缩引擎、画质试压对比与开发者洞察回归测试。"""
from __future__ import annotations

import json
import random
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import cli
from rtools import analysis, audio_optimizer, image_optimizer, report_html, rpa
from web import app as web_app


def _make_flat_ui_png(path: Path, size=(200, 120)) -> Path:
    im = Image.new("RGBA", size, (28, 36, 48, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle((16, 16, 184, 104), fill=(217, 119, 6, 255))
    draw.rectangle((32, 32, 168, 88), fill=(245, 240, 232, 255))
    im.save(path, "PNG")
    return path


def _make_photo_png(path: Path, size=(240, 180)) -> Path:
    rng = random.Random(42)
    raw = bytes(rng.getrandbits(8) for _ in range(size[0] * size[1] * 3))
    im = Image.frombytes("RGB", size, raw)
    im.save(path, "PNG")
    return path


def test_rpa_pack_inspect_extract_dedup_and_zip_slip(tmp_path: Path):
    src = tmp_path / "src_game"
    (src / "images").mkdir(parents=True)
    (src / "scripts").mkdir(parents=True)
    img1 = _make_flat_ui_png(src / "images" / "ui_a.png")
    img2 = src / "images" / "ui_b.png"
    img2.write_bytes(img1.read_bytes())  # 完全重复文件，测试 SHA-256 去重
    (src / "scripts" / "story.rpy").write_text("label start:\n    'hello'\n", encoding="utf-8")

    # 1. 不开去重打包 -> 再 inspect 验证能测出可去重字节
    raw_rpa = tmp_path / "raw.rpa"
    pack_raw = rpa.pack_directory(str(src), str(raw_rpa), dedup=False)
    assert pack_raw["total_files"] == 3
    assert pack_raw["dedup_saved_bytes"] == 0

    info = rpa.inspect_archive(str(raw_rpa))
    assert info["version"] == "RPA-3.0"
    assert info["total_files"] == 3
    assert info["dedup_potential_bytes"] == img1.stat().st_size
    assert info["by_kind"]["image"]["count"] == 2
    assert info["by_kind"]["script"]["count"] == 1
    assert any(e["duplicate"] for e in info["entries"])

    # 2. dedup_repack 生成更小新包且不动原包
    dedup_rpa = tmp_path / "dedup.rpa"
    dres = rpa.dedup_repack(str(raw_rpa), str(dedup_rpa))
    assert dres["new_size"] < dres["old_size"]
    assert dres["dedup_saved_bytes"] == img1.stat().st_size
    assert raw_rpa.exists()

    # 3. 带去重打包并内存预览条目
    packed_rpa = tmp_path / "packed.rpa"
    pack_res = rpa.pack_directory(str(src), str(packed_rpa), dedup=True)
    assert pack_res["dedup_saved_bytes"] == img1.stat().st_size

    img_prev = rpa.preview_archive_entry(str(packed_rpa), "images/ui_a.png")
    assert img_prev["kind"] == "image"
    assert img_prev["data_uri"].startswith("data:image/png;base64,")
    assert img_prev["width"] == 200 and img_prev["height"] == 120

    txt_prev = rpa.preview_archive_entry(str(packed_rpa), "scripts/story.rpy")
    assert txt_prev["kind"] == "text"
    assert "label start:" in txt_prev["text"]

    # 4. zip-slip 防护：构造带 ../evil.txt 的恶意条目，extract 必须拒绝并计入 skipped_unsafe
    evil_rpa = tmp_path / "evil.rpa"
    w = rpa.RpaWriter(str(evil_rpa), dedup=False)
    w.add("../evil.txt", b"boom")
    w.add("safe/ok.txt", b"safe")
    w.close()

    out_dir = tmp_path / "extracted"
    ex = rpa.extract_archive_entries(str(evil_rpa), str(out_dir))
    assert ex["extracted"] == 1
    assert ex["skipped_unsafe"] == ["../evil.txt"]
    assert not (tmp_path / "evil.txt").exists()
    assert (out_dir / "safe" / "ok.txt").read_bytes() == b"safe"


def test_image_smart_webp_psnr_and_preview_non_destructive(tmp_path: Path):
    src = _make_photo_png(tmp_path / "cg.png")
    raw = src.read_bytes()

    with Image.open(src) as im:
        assert image_optimizer.compute_psnr(im, im.copy()) == 99.9

    prev = image_optimizer.preview_image_compression(
        raw, ".png", quality=80, convert_webp=True, max_dim=120, png_quant=False
    )
    assert prev["before_size"] == len(raw)
    assert prev["after_size"] < prev["before_size"]
    assert prev["before_dim"] == [240, 180]
    assert prev["after_dim"] == [120, 90]
    assert prev["out_format"] == "WEBP"
    assert 15.0 < prev["psnr"] < 99.9
    assert prev["before_b64"].startswith("data:image/")
    assert prev["after_b64"].startswith("data:image/")
    # 原文件完全未动
    assert src.read_bytes() == raw

    # 扁平 UI 图高画质转 WebP 可走无损且保持像素 0 误差
    ui_src = _make_flat_ui_png(tmp_path / "ui.png")
    ui_dst = tmp_path / "ui.webp"
    res = image_optimizer.optimize_image(str(ui_src), str(ui_dst), quality=95, convert_webp=True)
    assert res["status"] == "ok"
    with Image.open(ui_src) as a, Image.open(ui_dst) as b:
        psnr = image_optimizer.compute_psnr(a, b)
        assert psnr >= 99.0


def test_is_voice_path_and_case_mismatch_insight(tmp_path: Path):
    assert audio_optimizer.is_voice_path("audio/voice/ch1/001.wav")
    assert audio_optimizer.is_voice_path("vo/hero_02.ogg")
    assert not audio_optimizer.is_voice_path("audio/bgm/title.ogg")
    assert not audio_optimizer.is_voice_path("images/voice_icon.png")

    proj = tmp_path / "CaseGame"
    (proj / "game" / "images").mkdir(parents=True)
    _make_flat_ui_png(proj / "game" / "images" / "Hero.png")
    (proj / "game" / "script.rpy").write_text(
        'label start:\n    scene expression "images/hero.png"\n    "hi"\n',
        encoding="utf-8",
    )
    res = analysis.analyze_input(str(proj), mode="project")
    mismatches = res["report"]["case_mismatches"]
    assert len(mismatches) >= 1
    assert any("Hero.png" in m["actual"] for m in mismatches)
    assert any("大小写" in w for w in res["report"]["warnings"])


def test_executive_html_report_renders_breakdown_and_lint(tmp_path: Path):
    out_html = tmp_path / "report.html"
    report_html.generate_html_report(
        {
            "title": "TestGame 审计",
            "old_bytes": 10_000_000,
            "new_bytes": 4_000_000,
            "mode": "project",
            "preset": "balanced",
            "saved_by_kind": {"image": 4_000_000, "audio": 1_500_000, "font": 500_000},
            "lint": {"ran": True, "ok": True, "summary": "未发现脚本错误"},
            "warnings": ["测试注意事项"],
            "top_changes": [
                {"src": "images/bg.png", "action": "convert", "old_size": 2_000_000, "new_size": 500_000},
            ],
        },
        out_html,
    )
    txt = out_html.read_text(encoding="utf-8")
    assert "分类型节省构成" in txt
    assert "官方 Lint 验证" in txt
    assert "通过" in txt
    assert "测试注意事项" in txt
    assert "images/bg.png" in txt


def test_cli_rpa_subcommands_json_contract(tmp_path: Path, capsys):
    src = tmp_path / "pack_src"
    (src / "images").mkdir(parents=True)
    img1 = _make_flat_ui_png(src / "images" / "a.png")
    (src / "images" / "b.png").write_bytes(img1.read_bytes())

    rpa_file = tmp_path / "bundle.rpa"
    rc = cli.main(["rpa", "pack", str(src), "--out", str(rpa_file)])
    assert rc == 0
    out_pack = json.loads(capsys.readouterr().out)
    assert out_pack["ok"] is True
    assert out_pack["result"]["total_files"] == 2
    assert out_pack["result"]["dedup_saved_bytes"] == img1.stat().st_size

    rc = cli.main(["rpa", "inspect", str(rpa_file)])
    assert rc == 0
    out_ins = json.loads(capsys.readouterr().out)
    assert out_ins["ok"] is True
    assert out_ins["archive"]["total_files"] == 2

    ex_dir = tmp_path / "unpacked"
    rc = cli.main(["rpa", "extract", str(rpa_file), "--out", str(ex_dir), "--filter", "images/a.*"])
    assert rc == 0
    out_ex = json.loads(capsys.readouterr().out)
    assert out_ex["ok"] is True
    assert out_ex["result"]["extracted"] == 1
    assert (ex_dir / "images" / "a.png").is_file()


def test_web_rpa_and_preview_image_endpoints(tmp_path: Path):
    src = tmp_path / "assets"
    (src / "images").mkdir(parents=True)
    photo = _make_photo_png(src / "images" / "cg.png")
    (src / "images" / "cg_copy.png").write_bytes(photo.read_bytes())
    (src / "script.rpy").write_text("label start:\n    'ok'\n", encoding="utf-8")

    raw_rpa = tmp_path / "raw.rpa"
    rpa.pack_directory(str(src), str(raw_rpa), dedup=False)

    client = TestClient(web_app.app, base_url="http://127.0.0.1")

    # 1. /api/probe 自动识别 .rpa
    pr = client.post("/api/probe", json={"path": str(raw_rpa)}).json()
    assert pr["ok"] is True and pr["kind"] == "rpa"

    # 2. /api/rpa/inspect
    ins = client.post("/api/rpa/inspect", json={"path": str(raw_rpa)}).json()
    assert ins["ok"] is True
    assert ins["archive"]["total_files"] == 3
    assert ins["archive"]["dedup_potential_bytes"] == photo.stat().st_size

    # 3. /api/rpa/preview (图片 + 脚本)
    pv_img = client.post("/api/rpa/preview", json={"path": str(raw_rpa), "entry": "images/cg.png"}).json()
    assert pv_img["ok"] is True and pv_img["preview"]["kind"] == "image"
    pv_txt = client.post("/api/rpa/preview", json={"path": str(raw_rpa), "entry": "script.rpy"}).json()
    assert pv_txt["ok"] is True and pv_txt["preview"]["kind"] == "text"

    # 4. /api/rpa/dedup 禁止覆盖原件 + 正常去重输出新文件
    bad_dd = client.post("/api/rpa/dedup", json={"path": str(raw_rpa), "dest": str(raw_rpa)}).json()
    assert bad_dd["ok"] is False

    dd_out = tmp_path / "deduped.rpa"
    dd = client.post("/api/rpa/dedup", json={"path": str(raw_rpa), "dest": str(dd_out)}).json()
    assert dd["ok"] is True and dd["result"]["new_size"] < dd["result"]["old_size"]

    # 5. /api/rpa/extract
    ex_dir = tmp_path / "ext"
    ex = client.post("/api/rpa/extract", json={
        "path": str(raw_rpa), "dest": str(ex_dir), "entries": ["script.rpy"],
    }).json()
    assert ex["ok"] is True and ex["result"]["extracted"] == 1
    assert (ex_dir / "script.rpy").is_file()

    # 6. /api/rpa/pack
    packed_out = tmp_path / "new.rpa"
    pk = client.post("/api/rpa/pack", json={"src": str(src), "dest": str(packed_out), "dedup": True}).json()
    assert pk["ok"] is True and packed_out.is_file()

    # 7. /api/preview-image 散图与 RPA 内图片双通道
    pv1 = client.post("/api/preview-image", json={
        "path": str(photo), "quality": 80, "convert_webp": True, "max_image_dim": 120,
    }).json()
    assert pv1["ok"] is True and pv1["preview"]["out_format"] == "WEBP"
    assert pv1["preview"]["after_dim"] == [120, 90]

    pv2 = client.post("/api/preview-image", json={
        "path": str(raw_rpa), "rpa_entry": "images/cg.png", "quality": 78, "convert_webp": True,
    }).json()
    assert pv2["ok"] is True and pv2["preview"]["after_size"] < pv2["preview"]["before_size"]


def test_flagship_frontend_hooks_present():
    html = (Path(__file__).resolve().parents[1] / "web" / "static" / "index.html").read_text(encoding="utf-8")
    for hook in ('id="view-rpa"', 'id="previewmodal"', 'id="runstepper"', 'id="runelapsed"',
                 'id="reportinsights"', 'id="reportsearch"'):
        assert hook in html
