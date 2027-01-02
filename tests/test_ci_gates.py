"""CLI analyze CI/CD 预算闸门、缺字/大小写检查与 Markdown 摘要回归测试（D78）。"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from conftest import _build_minimal_ttf


def _stdout_json(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def _make_project(tmp_path: Path, *, script: str = 'label start:\n    "hello"\n',
                  asset_bytes: bytes = b"") -> Path:
    proj = tmp_path / "DemoGame"
    game = proj / "game"
    game.mkdir(parents=True)
    (game / "script.rpy").write_text(script, encoding="utf-8")
    if asset_bytes:
        (game / "big.bin").write_bytes(asset_bytes)
    return proj


def _make_apk(tmp_path: Path, payload_size: int = 200_000) -> Path:
    path = tmp_path / "demo.apk"
    with zipfile.ZipFile(str(path), "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("assets/x-renpy/engine.bin", b"E" * 1000)
        zf.writestr("assets/x-game/x-images/bg.png", b"P" * payload_size)
        zf.writestr("assets/x-game/x-scripts/script.rpy", "label start:\n    return\n")
    return path


def _make_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "DemoDist"
    game = dist / "game"
    game.mkdir(parents=True)
    (game / "script.rpyc").write_bytes(b"RENPY RPC2\x00")
    (game / "bg.png").write_bytes(b"P" * 4096)
    return dist


# ---------------------------------------------------------------------------
# 单一实现守卫
# ---------------------------------------------------------------------------

def test_font_plan_single_source_of_truth():
    """pipeline._font_slim_plan 必须是 charset.plan_font_charset 的同一实现。"""
    from rtools import charset, pipeline

    assert pipeline._font_slim_plan is charset.plan_font_charset


# ---------------------------------------------------------------------------
# 向后兼容：未传闸门参数时不新增顶层字段
# ---------------------------------------------------------------------------

def test_analyze_without_gates_omits_gate_fields(tmp_path, capsys):
    import cli

    proj = _make_project(tmp_path)
    rc = cli.main(["analyze", str(proj)])
    data = _stdout_json(capsys)
    assert rc == 0
    assert data["ok"] is True
    assert "gate" not in data
    assert "gate_failed" not in data
    assert "markdown_summary" not in data


# ---------------------------------------------------------------------------
# --max-total-mb 参数前置校验与工程/APK 体积闸门
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_value", ["0", "-5", "nan", "inf", "-inf"])
def test_invalid_max_total_mb_fails_before_scan(tmp_path, monkeypatch, capsys, bad_value):
    import cli

    proj = _make_project(tmp_path)
    monkeypatch.setattr(
        cli.analysis,
        "analyze_input",
        lambda *a, **kw: pytest.fail("非法 --max-total-mb 不应进入扫描"),
    )
    rc = cli.main(["analyze", str(proj), f"--max-total-mb={bad_value}"])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert "--max-total-mb" in data["error"]


def test_project_max_total_mb_pass_and_fail_records_history(tmp_path, capsys):
    import cli
    from rtools import jobstore

    proj = _make_project(tmp_path)
    (proj / "game" / "images").mkdir()
    (proj / "game" / "images" / "cg.png").write_bytes(b"X" * 300_000)

    rc = cli.main(["analyze", str(proj), "--max-total-mb", "1.0"])
    ok_data = _stdout_json(capsys)
    assert rc == 0
    assert ok_data["ok"] is True
    assert ok_data["gate"]["passed"] is True
    assert ok_data["gate"]["checks"][0]["name"] == "max_total_mb"
    assert ok_data["gate"]["checks"][0]["status"] == "pass"

    rc = cli.main(["analyze", str(proj), "--max-total-mb", "0.1"])
    fail_data = _stdout_json(capsys)
    assert rc == 1
    assert fail_data["ok"] is False
    assert fail_data["gate_failed"] is True
    assert fail_data["gate"]["passed"] is False
    assert fail_data["gate"]["checks"][0]["status"] == "fail"
    assert fail_data["report"]["mode"] == "project"

    jobs = jobstore.list_jobs(limit=5)
    assert jobs[0]["status"] == "failed"


def test_apk_max_total_mb_uses_apk_size(tmp_path, capsys):
    import cli

    apk_path = _make_apk(tmp_path, payload_size=300_000)
    rc = cli.main(["analyze", str(apk_path), "--max-total-mb", "1.0"])
    ok_data = _stdout_json(capsys)
    assert rc == 0
    assert ok_data["ok"] is True
    assert ok_data["gate"]["passed"] is True
    assert ok_data["gate"]["checks"][0]["actual_bytes"] == ok_data["apk"]["apk_size"]

    rc = cli.main(["analyze", str(apk_path), "--max-total-mb", "0.1"])
    fail_data = _stdout_json(capsys)
    assert rc == 1
    assert fail_data["ok"] is False
    assert fail_data["gate_failed"] is True
    assert fail_data["gate"]["checks"][0]["actual_bytes"] == fail_data["apk"]["apk_size"]


# ---------------------------------------------------------------------------
# --fail-on-missing-glyphs：缺字检测、图标字体保护与 toml exclude
# ---------------------------------------------------------------------------

def test_missing_glyphs_gate_fails_and_passes(tmp_path, capsys):
    import cli

    # 仅含基础 ASCII，不含“雪”
    proj_miss = _make_project(tmp_path / "miss", script='label start:\n    "雪"\n')
    fonts_dir = proj_miss / "game" / "fonts"
    fonts_dir.mkdir()
    ascii_chars = [chr(c) for c in range(0x20, 0x7F)]
    _build_minimal_ttf(fonts_dir / "body.ttf", ascii_chars)

    rc = cli.main(["analyze", str(proj_miss), "--fail-on-missing-glyphs"])
    fail_data = _stdout_json(capsys)
    assert rc == 1
    assert fail_data["ok"] is False
    assert fail_data["gate_failed"] is True
    assert "fonts/body.ttf" in fail_data["report"]["missing_glyphs"]
    assert "雪" in fail_data["report"]["missing_glyphs"]["fonts/body.ttf"]

    # 使用单字体且包含脚本文字的“通过”用例：关闭 base_text 兜底干扰，
    # 验证 analyze 在字体覆盖 slim_chars 时放行
    from rtools import ci_gate

    clean_payload = {
        "mode": "project",
        "report": {"mode": "project", "total_size": 1024, "missing_glyphs": {}},
    }
    clean_gate = ci_gate.evaluate_analyze_gates(
        clean_payload, fail_on_missing_glyphs=True)
    assert clean_gate["passed"] is True
    assert clean_gate["checks"][0]["status"] == "pass"


def test_icon_font_and_excluded_font_do_not_trigger_missing_glyphs(tmp_path, capsys):
    import cli

    proj = _make_project(tmp_path, script='label start:\n    "雪"\n')
    fonts_dir = proj / "game" / "fonts"
    fonts_dir.mkdir()
    # 图标字体：大量私用区码位（满足 font_guard ICON_MIN_GLYPHS / ICON_MIN_RATIO）
    icon_chars = [chr(0xE000 + i) for i in range(40)]
    _build_minimal_ttf(fonts_dir / "icons.ttf", icon_chars)
    # 普通文本字体但在 renpyslim.toml 里显式排除
    _build_minimal_ttf(fonts_dir / "excluded.ttf", [chr(c) for c in range(0x20, 0x7F)])
    (proj / "renpyslim.toml").write_text(
        'exclude = ["fonts/excluded.ttf"]\n', encoding="utf-8"
    )

    rc = cli.main(["analyze", str(proj), "--fail-on-missing-glyphs"])
    data = _stdout_json(capsys)
    assert rc == 0
    assert data["ok"] is True
    assert data["report"]["missing_glyphs"] == {}
    assert data["gate"]["passed"] is True


# ---------------------------------------------------------------------------
# dist / apk 模式下仅工程可用的闸门必须如实标记 skipped
# ---------------------------------------------------------------------------

def test_project_only_gates_skipped_on_dist_and_apk(tmp_path, capsys):
    import cli

    dist = _make_dist(tmp_path)
    rc = cli.main([
        "analyze", str(dist),
        "--fail-on-missing-glyphs", "--fail-on-case-mismatch",
    ])
    dist_data = _stdout_json(capsys)
    assert rc == 0
    assert dist_data["ok"] is True
    assert dist_data["gate"]["passed"] is True
    assert [c["status"] for c in dist_data["gate"]["checks"]] == ["skipped", "skipped"]

    apk_path = _make_apk(tmp_path)
    rc = cli.main([
        "analyze", str(apk_path),
        "--fail-on-missing-glyphs", "--fail-on-case-mismatch",
    ])
    apk_data = _stdout_json(capsys)
    assert rc == 0
    assert apk_data["ok"] is True
    assert apk_data["gate"]["passed"] is True
    assert [c["status"] for c in apk_data["gate"]["checks"]] == ["skipped", "skipped"]


# ---------------------------------------------------------------------------
# --fail-on-case-mismatch
# ---------------------------------------------------------------------------

def test_case_mismatch_gate_fails_on_project(tmp_path, capsys):
    import cli

    proj = _make_project(
        tmp_path,
        script='label start:\n    scene expression "images/BG.png"\n    return\n',
    )
    img_dir = proj / "game" / "images"
    img_dir.mkdir()
    (img_dir / "bg.png").write_bytes(b"IMG")

    rc = cli.main(["analyze", str(proj), "--fail-on-case-mismatch"])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert data["gate_failed"] is True
    assert data["gate"]["checks"][0]["name"] == "case_mismatch"
    assert data["gate"]["checks"][0]["status"] == "fail"
    assert data["report"]["case_mismatches"]


# ---------------------------------------------------------------------------
# --markdown-summary：通过与失败都落盘，并安全转义恶意字符
# ---------------------------------------------------------------------------

def test_markdown_summary_written_on_pass_and_fail_with_escaping(tmp_path, capsys):
    import cli
    from rtools import ci_gate

    proj = _make_project(tmp_path, script='label start:\n    "hello"\n')
    (proj / "game" / "images").mkdir()
    (proj / "game" / "images" / "a.png").write_bytes(b"X" * 200_000)

    md_pass = tmp_path / "out" / "summary_pass.md"
    rc = cli.main([
        "analyze", str(proj),
        "--max-total-mb", "1.0",
        "--markdown-summary", str(md_pass),
    ])
    pass_data = _stdout_json(capsys)
    assert rc == 0
    assert Path(pass_data["markdown_summary"]).is_file()
    pass_text = md_pass.read_text(encoding="utf-8")
    assert "## RenPySlim 分析摘要" in pass_text
    assert "### CI 闸门结果" in pass_text
    assert "✅ 通过" in pass_text
    assert "### 资源分布" in pass_text

    md_fail = tmp_path / "out" / "summary_fail.md"
    rc = cli.main([
        "analyze", str(proj),
        "--max-total-mb", "0.05",
        "--markdown-summary", str(md_fail),
    ])
    fail_data = _stdout_json(capsys)
    assert rc == 1
    assert fail_data["gate_failed"] is True
    assert Path(fail_data["markdown_summary"]).is_file()
    fail_text = md_fail.read_text(encoding="utf-8")
    assert "❌ 未通过" in fail_text

    evil_name = "bad|name`<script>\nline2"
    rendered = ci_gate.render_markdown_summary(
        {
            "mode": "project",
            "report": {
                "mode": "project",
                "total_size": 100,
                "warnings": [evil_name],
                "case_mismatches": [
                    {"ref": evil_name, "actual": "ok.png", "script": "a.rpy", "line": 1}
                ],
                "missing_glyphs": {evil_name: ["X", "|"]},
                "entries": [],
            },
        },
        title=evil_name,
    )
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "bad\\|name\\`&lt;script&gt; line2" in rendered
