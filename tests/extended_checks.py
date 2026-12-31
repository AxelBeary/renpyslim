"""Linux 3.13 额外门禁。显式收集，缺少开发工具时必须失败。"""
import json
import os
from pathlib import Path
import subprocess
import sys

from hypothesis import given, strategies as st
from PIL import Image
from playwright.sync_api import sync_playwright, expect
import pytest

from rtools import remap

_names = st.text(alphabet="ABCdef0123中文 _-🍃", min_size=1, max_size=24)


@given(st.dictionaries(_names, _names, max_size=30))
def test_mapping_serialization(paths):
    """两种格式在大小写、斜杠和 Unicode 路径上必须一致。"""
    entries = {f"Images\\{k}.PNG": f"Images\\{v}.webp" for k, v in paths.items()}
    expected = {k.lower().replace("\\", "/"): v.replace("\\", "/")
                for k, v in entries.items()}
    assert remap.parse_remap_mapping(remap.build_remap_script(entries)) == (expected, True)
    script, data = remap.build_remap_v2_files(entries)
    assert json.loads(data)["exact"] == expected
    assert len(script.encode()) < 3072


@pytest.mark.e2e
def test_cli_offline_report(tmp_path):
    """从无头 CLI 到离线交付报告，禁用网络后验证用户可见内容。"""
    root = tmp_path / "sample"
    game = root / "game"
    game.mkdir(parents=True)
    Image.new("RGB", (400, 320), "blue").save(game / "青芽 & bg.png", compress_level=0)
    cli = Path(__file__).resolve().parents[1] / "cli.py"
    env = dict(os.environ, RENPYSLIM_HOME=str(tmp_path / "home"), PYTHONUTF8="1")

    def run(command, *extra):
        result = subprocess.run(
            [sys.executable, str(cli), command, str(root), "--mode", "dist", *extra],
            capture_output=True, encoding="utf-8", env=env, timeout=90, check=True)
        data = json.loads(result.stdout)
        assert data["ok"]
        return data

    assert run("analyze")["report"]["entries"]
    result = run("optimize", "--work-root", str(tmp_path / "work"),
                 "--output", str(tmp_path / "out"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("RENPYSLIM_TEST_CHROMIUM"))
        try:
            page = browser.new_page(offline=True)
            page.goto(Path(result["result"]["html_report"]).resolve().as_uri())
            expect(page.locator("h1")).to_be_visible()
            expect(page.locator(".card.ok .num").first).to_contain_text("%")
            expect(page.locator("tbody")).to_contain_text("青芽 & bg.png")
            expect(page.locator(".legend")).to_contain_text("图片")
        finally:
            browser.close()
