"""UI v2 架构重塑与后端透传回归测试。

覆盖：
1. web/app.py::_options_from_dict 对 image_quality_override 的安全透传与钳位；
2. web/app.py::_history_summary 对 input_path / preset / max_image_dim / lint_ok
   等轻量元信息的保留（且继续拒绝超大 report/charlist）；
3. 端到端 /api/analyze 在历史记录里落盘 input_path 供前端“载入配置”复用；
4. 前端 v2 设计红线与关键结构守卫（零玻璃拟态、独立裁切层防 200% 缩放错位、
   SVG 主题图标、吸底执行栏、专家 5-Tab、试压回写策略、APK 丢存档提醒、
   RPA 可排序表头与仅优化后续接打包）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

import web.app as app_mod
from rtools import config, pipeline

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
BASE_URL = "http://127.0.0.1:52786"


@pytest.mark.parametrize("operation,handler", [
    ("rpa/inspect", "inspect_archive"),
    ("rpa/preview", "preview_archive_entry"),
    ("rpa/extract", "extract_archive_entries"),
    ("rpa/pack", "pack_directory"),
    ("rpa/dedup", "dedup_repack"),
    ("preview-image", "preview_image_compression"),
    ("preview-image", "unexpected"),
])
def test_web_errors_use_public_messages(tmp_path, monkeypatch, operation, handler):
    source = tmp_path / "test.rpa"
    source.touch()
    detail = "internal diagnostic"

    def fail(*args, **kwargs):
        if handler == "unexpected":
            raise RuntimeError(detail)
        if operation == "preview-image":
            raise ValueError(detail)
        raise app_mod.rpa_mod.RpaError(detail)

    if operation == "preview-image":
        monkeypatch.setattr(app_mod.image_optimizer, "preview_image_compression", fail)
    else:
        monkeypatch.setattr(app_mod.rpa_mod, handler, fail)
    body = {"src": str(tmp_path)} if operation == "rpa/pack" else {"path": str(source)}
    if operation == "rpa/preview":
        body["entry"] = "sample.png"
    with TestClient(app_mod.app, base_url=BASE_URL) as client:
        data = client.post("/api/" + operation, json=body).json()
    assert data["ok"] is False and data["error"]
    assert detail not in data["error"]


def test_history_source_path_is_session_only(monkeypatch):
    monkeypatch.setenv(app_mod._TOKEN_ENV, "test-session")
    monkeypatch.setattr(app_mod.jobstore, "list_jobs", lambda limit: [
        {"summary": {"preset": "balanced", "input_path": "demo"}}])
    with TestClient(app_mod.app, base_url=BASE_URL) as client:
        public = client.get("/api/history").json()
        assert public["jobs"][0]["summary"] == {"preset": "balanced"}
        private = client.get("/api/history", headers={app_mod._TOKEN_HEADER: "test-session"}).json()
        assert private["jobs"][0]["summary"]["input_path"] == "demo"


def test_options_from_dict_passes_and_clamps_image_quality_override():
    o_default = app_mod._options_from_dict({})
    assert o_default.image_quality_override is None

    o_set = app_mod._options_from_dict({"image_quality_override": 82})
    assert o_set.image_quality_override == 82
    quality, _ = pipeline._resolve_image_params(
        "images/test.png", o_set, o_set.preset_obj(), config.ProjectConfig())
    assert quality == 82
    assert app_mod._options_from_dict(
        {"image_quality_override": float("inf")}).image_quality_override is None

    o_high = app_mod._options_from_dict({"image_quality_override": 999})
    assert o_high.image_quality_override == 100

    o_low = app_mod._options_from_dict({"image_quality_override": -5})
    assert o_low.image_quality_override == 1

    o_bad = app_mod._options_from_dict({"image_quality_override": "not-a-number"})
    assert o_bad.image_quality_override is None


def test_history_summary_keeps_input_meta_and_lint_ok_while_dropping_bloat():
    result = {
        "mode": "project",
        "working_dir": "E:/work/copy",
        "saved_bytes": 4096,
        "validation": {"ran": True, "ok": True, "summary": "ok"},
        "report_dict": {"entries": ["huge"] * 500},
        "charlist": "字" * 2000,
    }
    meta = {
        "input_path": "E:/games/demo_vn",
        "preset": "balanced",
        "max_image_dim": 1920,
    }
    summary = app_mod._history_summary("optimize", result, meta=meta)
    assert summary["input_path"] == "E:/games/demo_vn"
    assert summary["preset"] == "balanced"
    assert summary["max_image_dim"] == 1920
    assert summary["lint_ok"] is True
    assert summary["saved_bytes"] == 4096
    assert "report_dict" not in summary
    assert app_mod._history_summary("analyze", {
        "report": {"charset_size": 321, "entries": ["huge"] * 500}
    }) == {"charset_size": 321}
    assert "charlist" not in summary
    json.dumps(summary, allow_nan=False)

    # 失败任务仍保留 input_path 方便历史页一键重载，不抛异常
    failed_summary = app_mod._history_summary("optimize", None, meta=meta)
    assert failed_summary["input_path"] == "E:/games/demo_vn"


@pytest.mark.skipif(TestClient is None, reason="缺少测试客户端依赖")
def test_analyze_persists_input_path_in_history(tmp_path):
    proj = tmp_path / "mini_vn"
    (proj / "game").mkdir(parents=True)
    (proj / "game" / "script.rpy").write_text('label start:\n    "hello"\n', encoding="utf-8")

    with TestClient(app_mod.app, base_url=BASE_URL) as client:
        r = client.post("/api/analyze", json={"path": str(proj), "mode": "project"}).json()
        assert r["ok"] is True
        job_id = r["job"]
        deadline = time.time() + 10.0
        while time.time() < deadline:
            st = client.get(f"/api/job/{job_id}").json()
            if st["status"] in ("done", "error", "canceled"):
                break
            time.sleep(0.03)
        assert st["status"] == "done"

        # 内存任务先结束，磁盘历史由同一线程随后落盘。
        deadline = time.monotonic() + 5
        while True:
            hist = client.get("/api/history?limit=5").json()
            assert hist["ok"] is True
            rec = next((j for j in hist["jobs"] if j["id"] == job_id), None)
            if rec and rec.get("status") == "done":
                break
            assert time.monotonic() < deadline
            time.sleep(0.03)
        assert rec["summary"].get("input_path") == str(proj)
        assert rec["summary"]["charset_size"] == st["result"]["report"]["charset_size"]


def test_ui_workflows():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH，跳过 JS 行为检查")
    subprocess.run([node, str(Path(__file__).with_name("ui_workflows.cjs"))],
                   cwd=ROOT, check=True, timeout=15)


def test_ui_v2_design_guardrails_and_feature_hooks():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    # 严格禁玻璃拟态（backdrop-filter）
    assert "backdrop-filter" not in css, "设计红线禁止玻璃拟态 backdrop-filter"

    # 零彩色 Emoji 主题切换按钮（改用线条 SVG）
    assert "☀️" not in js and "🌙" not in js
    assert 'id="iconsun"' in html and 'id="iconmoon"' in html

    # 200% 缩放零错位独立裁切层 + 一键回写当前方案
    assert "before-clip" in html and ".before-clip" in css
    assert "function applyPreviewToStrategy" in js
    assert "image_quality_override" in js

    # 核心 v2 信息架构元素
    for hook in (
        'id="stickybar"',
        'id="envpopover"',
        'id="uimodeseg"',
        'id="expertpanel"',
        'id="view-history"',
        'id="packrpamodal"',
        'id="apknewkeywarn"',
        'id="fssrc_tags"',
    ):
        assert hook in html, f"index.html 缺少 UI v2 关键结构：{hook}"

    for fn in (
        "function setWbStage",
        "function reloadHistoryJob",
        "function continuePackageFromWorkdir",
        "function toggleRpaSort",
        "function toggleCmpZoom",
    ):
        assert fn in js, f"app.js 缺少 UI v2 关键交互：{fn}"
