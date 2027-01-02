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
# --max-total-mb 参数前置校验、防覆盖与工程/APK 体积闸门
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


def test_huge_max_total_mb_does_not_overflow(tmp_path, capsys):
    import cli

    proj = _make_project(tmp_path)
    rc = cli.main(["analyze", str(proj), "--max-total-mb=1e308"])
    data = _stdout_json(capsys)
    assert rc == 0
    assert data["ok"] is True
    assert data["gate"]["passed"] is True
    assert data["gate"]["checks"][0]["budget_bytes"] is None


def test_markdown_summary_rejects_input_overlap(tmp_path, monkeypatch, capsys):
    import cli

    proj = _make_project(tmp_path)
    apk_path = _make_apk(tmp_path)
    monkeypatch.setattr(
        cli.analysis,
        "analyze_input",
        lambda *a, **kw: pytest.fail("重叠摘要路径不应进入扫描"),
    )

    rc = cli.main(["analyze", str(proj), "--markdown-summary", str(proj / "game" / "summary.md")])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert "--markdown-summary" in data["error"]

    rc = cli.main(["analyze", str(apk_path), "--markdown-summary", str(apk_path)])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert "--markdown-summary" in data["error"]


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
# --fail-on-missing-glyphs：端到端通过/失败、图标字体、排除与损坏字体
# ---------------------------------------------------------------------------

def test_missing_glyphs_gate_fails_and_passes(tmp_path, capsys):
    import cli

    ascii_chars = [chr(c) for c in range(0x20, 0x7F)]

    # 仅含基础 ASCII，不含脚本字符“雪” → 必须失败
    proj_miss = _make_project(tmp_path / "miss", script='label start:\n    "雪"\n')
    fonts_miss = proj_miss / "game" / "fonts"
    fonts_miss.mkdir()
    _build_minimal_ttf(fonts_miss / "body.ttf", ascii_chars)

    rc = cli.main(["analyze", str(proj_miss), "--fail-on-missing-glyphs"])
    fail_data = _stdout_json(capsys)
    assert rc == 1
    assert fail_data["ok"] is False
    assert fail_data["gate_failed"] is True
    assert "fonts/body.ttf" in fail_data["report"]["missing_glyphs"]
    assert "雪" in fail_data["report"]["missing_glyphs"]["fonts/body.ttf"]

    # 端到端通过：ASCII 字体覆盖脚本 "hello"，不得因未使用的默认 CJK 回退字符误报
    proj_ok = _make_project(tmp_path / "ok", script='label start:\n    "hello"\n')
    fonts_ok = proj_ok / "game" / "fonts"
    fonts_ok.mkdir()
    _build_minimal_ttf(fonts_ok / "body.ttf", ascii_chars)

    rc = cli.main(["analyze", str(proj_ok), "--fail-on-missing-glyphs"])
    ok_data = _stdout_json(capsys)
    assert rc == 0
    assert ok_data["ok"] is True
    assert ok_data["report"]["missing_glyphs"] == {}
    assert ok_data["gate"]["passed"] is True
    assert ok_data["gate"]["checks"][0]["status"] == "pass"


def test_icon_font_and_excluded_font_do_not_trigger_missing_glyphs(tmp_path, capsys):
    import cli

    proj = _make_project(
        tmp_path,
        script='define gui.text_font = "fonts/excluded.ttf"\nlabel start:\n    "雪"\n',
    )
    fonts_dir = proj / "game" / "fonts"
    fonts_dir.mkdir()
    # 图标字体：大量私用区码位（满足 font_guard ICON_MIN_GLYPHS / ICON_MIN_RATIO）
    icon_chars = [chr(0xE000 + i) for i in range(40)]
    _build_minimal_ttf(fonts_dir / "icons.ttf", icon_chars)
    # 普通文本字体但在 renpyslim.toml 里显式排除：仍须保留在 font_usage 中
    _build_minimal_ttf(fonts_dir / "excluded.ttf", [chr(c) for c in range(0x20, 0x7F)])
    (proj / "renpyslim.toml").write_text(
        'exclude = ["fonts/excluded.ttf"]\n', encoding="utf-8"
    )

    rc = cli.main(["analyze", str(proj), "--fail-on-missing-glyphs"])
    data = _stdout_json(capsys)
    assert rc == 0
    assert data["ok"] is True
    assert data["report"]["missing_glyphs"] == {}
    assert "fonts/excluded.ttf" in data["report"]["font_usage"]
    assert data["report"]["font_usage"]["fonts/excluded.ttf"]["refs"] >= 1
    assert data["gate"]["passed"] is True


def test_unreadable_font_fails_missing_glyphs_gate(tmp_path, capsys):
    import cli

    proj = _make_project(tmp_path, script='label start:\n    "hello"\n')
    fonts_dir = proj / "game" / "fonts"
    fonts_dir.mkdir()
    (fonts_dir / "broken.ttf").write_bytes(b"NOT A REAL FONT")

    rc = cli.main(["analyze", str(proj), "--fail-on-missing-glyphs"])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert data["gate_failed"] is True
    assert "fonts/broken.ttf" in data["report"]["unreadable_fonts"]
    assert "fonts/broken.ttf" in data["gate"]["checks"][0]["unreadable_fonts"]


def test_malformed_renpyslim_toml_returns_clean_error(tmp_path, capsys):
    import cli

    proj = _make_project(tmp_path)
    (proj / "renpyslim.toml").write_text("[invalid toml", encoding="utf-8")

    rc = cli.main(["analyze", str(proj)])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert "renpyslim.toml" in data["error"]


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
# --fail-on-case-mismatch：覆盖所有资源扩展名并保留完整总数
# ---------------------------------------------------------------------------

def test_case_mismatch_gate_covers_mkv_and_full_total(tmp_path, capsys):
    import cli
    from rtools import ci_gate

    proj = _make_project(
        tmp_path,
        script='label start:\n    movie "videos/Intro.mkv"\n    return\n',
    )
    vid_dir = proj / "game" / "videos"
    vid_dir.mkdir()
    (vid_dir / "intro.mkv").write_bytes(b"MKV")

    rc = cli.main(["analyze", str(proj), "--fail-on-case-mismatch"])
    data = _stdout_json(capsys)
    assert rc == 1
    assert data["ok"] is False
    assert data["gate_failed"] is True
    assert data["gate"]["checks"][0]["name"] == "case_mismatch"
    assert data["gate"]["checks"][0]["status"] == "fail"
    assert data["report"]["case_mismatch_total"] == 1
    assert data["report"]["case_mismatches"][0]["actual"] == "videos/intro.mkv"

    capped_payload = {
        "mode": "project",
        "report": {
            "mode": "project",
            "total_size": 100,
            "case_mismatches": [{"ref": "A.png", "actual": "a.png"}] * 100,
            "case_mismatch_total": 142,
            "missing_glyphs": {"fonts/a.ttf": ["字"] * 50},
            "unreadable_fonts": ["fonts/corrupt.ttf"],
            "entries": [],
        },
    }
    gate = ci_gate.evaluate_analyze_gates(
        capped_payload,
        fail_on_missing_glyphs=True,
        fail_on_case_mismatch=True,
    )
    assert gate["passed"] is False
    assert "50+" in gate["checks"][0]["detail"]
    assert "142" in gate["checks"][1]["detail"]
    md = ci_gate.render_markdown_summary(capped_payload, gate=gate)
    assert "| 大小写错配数 | 142 |" in md
    assert "| `fonts/a.ttf` | 50+ |" in md
    assert "### 无法解析的字体" in md
    assert "fonts/corrupt.ttf" in md


# ---------------------------------------------------------------------------
# --markdown-summary：通过与失败都落盘，并安全转义恶意字符与链接/图片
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

    evil_name = "bad|name`![img](https://evil.test/x.png)[link](https://evil.test)<script>\nline2"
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
    assert "[img](" not in rendered
    assert "[link](" not in rendered
    assert "\\[img\\](https://evil.test/x.png)" in rendered
    assert "\\[link\\](https://evil.test)" in rendered
    assert "bad\\|name\\`!" in rendered
