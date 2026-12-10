"""lint 自动修复闭环（BACKLOG F5）回归测试：解析、归因、回滚、复跑。"""
from __future__ import annotations

from pathlib import Path

from rtools import lintfix, verifier


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

def test_parse_typical_lint_lines():
    text = "\n".join([
        "game/script.rpy:41: Could not find image (bg room).",
        "game/sub/ui.rpym:7: 'foo' is not defined.",
        "D:/proj/game/common.rpy:12: unreachable statement",
        "",
        "Warnings: 2, Errors: 1",
    ])
    issues = lintfix.parse_lint_output(text)
    assert [i.line for i in issues if i.file] == [41, 7, 12]
    assert issues[0].file == "game/script.rpy"
    assert issues[1].file == "game/sub/ui.rpym"
    # 盘符路径归一化成正斜杠，盘符本身保留
    assert issues[2].file == "D:/proj/game/common.rpy"
    # 没有位置前缀的汇总行也保留，但不带 file/line
    assert any(i.file == "" and "Warnings" in i.raw for i in issues)


def test_parse_empty_output():
    assert lintfix.parse_lint_output("") == []
    assert lintfix.parse_lint_output(None) == []


# ---------------------------------------------------------------------------
# 归因
# ---------------------------------------------------------------------------

def test_plan_matches_full_path():
    issues = [lintfix.LintIssue(raw="x", message="Could not find images/bg.webp")]
    plan = lintfix.plan_repairs(issues, {"images/bg.png": "images/bg.webp"})
    assert len(plan) == 1
    assert plan[0].old == "images/bg.png" and plan[0].revert_refs is True


def test_plan_respects_name_guards():
    """gui_logo.png 里含 logo.png，但不是同一引用。"""
    issues = [lintfix.LintIssue(raw="x", message="Could not find gui_logo.png")]
    assert lintfix.plan_repairs(issues, {"images/logo.png": "images/logo.webp"}) == []


def test_plan_ambiguous_basename_needs_full_path():
    rename = {"a/bg.png": "a/bg.webp", "b/bg.png": "b/bg.webp"}
    bare = [lintfix.LintIssue(raw="x", message="Could not find bg.webp")]
    assert lintfix.plan_repairs(bare, rename) == []
    full = [lintfix.LintIssue(raw="x", message="Could not find a/bg.webp")]
    plan = lintfix.plan_repairs(full, rename)
    assert [r.old for r in plan] == ["a/bg.png"]


def test_plan_old_name_only_restores_file():
    """lint 点名旧名：只补回原件，不撤销已完成的改写。"""
    issues = [lintfix.LintIssue(raw="x", message="Could not find images/bg.png")]
    plan = lintfix.plan_repairs(issues, {"images/bg.png": "images/bg.webp"})
    assert len(plan) == 1 and plan[0].revert_refs is False


def test_plan_no_rename_map():
    issues = [lintfix.LintIssue(raw="x", message="anything")]
    assert lintfix.plan_repairs(issues, {}) == []


# ---------------------------------------------------------------------------
# 回滚
# ---------------------------------------------------------------------------

def _make_pair(tmp_path: Path):
    """原件工程与工作副本：原件有 bg.png，副本已转成 bg.webp 并改写了脚本。"""
    orig = tmp_path / "orig" / "game"
    work = tmp_path / "work" / "game"
    (orig / "images").mkdir(parents=True)
    (work / "images").mkdir(parents=True)
    (orig / "images" / "bg.png").write_bytes(b"original-png")
    (work / "images" / "bg.webp").write_bytes(b"converted-webp")
    (work / "script.rpy").write_text(
        'image bg room = "images/bg.webp"\n', encoding="utf-8")
    return orig, work


def test_apply_restores_and_reverts(tmp_path):
    orig, work = _make_pair(tmp_path)
    rep = lintfix.Repair(old="images/bg.png", new="images/bg.webp",
                         reason="Could not find images/bg.webp")
    out = lintfix.apply_repairs([rep], str(work), str(orig))

    assert (work / "images" / "bg.png").read_bytes() == b"original-png"
    assert not (work / "images" / "bg.webp").exists()
    assert '"images/bg.png"' in (work / "script.rpy").read_text(encoding="utf-8")
    assert [r.old for r in out.repaired] == ["images/bg.png"]
    actions = [r.action for r in out.records]
    assert "lint_repair" in actions and "rename_ref" in actions


def test_apply_skips_when_original_missing(tmp_path):
    orig, work = _make_pair(tmp_path)
    (orig / "images" / "bg.png").unlink()
    rep = lintfix.Repair(old="images/bg.png", new="images/bg.webp", reason="x")
    out = lintfix.apply_repairs([rep], str(work), str(orig))
    assert out.repaired == [] and out.skipped
    # 新文件与脚本都不动
    assert (work / "images" / "bg.webp").exists()
    assert '"images/bg.webp"' in (work / "script.rpy").read_text(encoding="utf-8")


def test_apply_empty_plan(tmp_path):
    out = lintfix.apply_repairs([], str(tmp_path), str(tmp_path))
    assert out.records == [] and out.repaired == []


# ---------------------------------------------------------------------------
# 复跑闭环
# ---------------------------------------------------------------------------

def _fake_lint(monkeypatch, outputs):
    """按顺序返回预设的 lint 结果；用完后一直返回最后一个。"""
    calls = {"n": 0}

    def fake(sdk, project, timeout=600):
        i = min(calls["n"], len(outputs) - 1)
        calls["n"] += 1
        text = outputs[i]
        ok = text == ""
        return {"ran": True, "ok": ok, "summary": "通过" if ok else "有错误",
                "output": text, "suspects": []}

    monkeypatch.setattr(verifier, "lint_project", fake)
    return calls


def test_loop_repairs_then_clean(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    calls = _fake_lint(monkeypatch, [
        "game/script.rpy:1: Could not find images/bg.webp",   # 第一轮：可修
        "",                                                   # 修复后：干净
    ])
    res = lintfix.run_repair_loop(
        "sdk", str(work.parent), str(work), str(orig),
        {"images/bg.png": "images/bg.webp"})
    assert res.ok is True and res.rounds == 1
    assert [r.old for r in res.repaired] == ["images/bg.png"]
    assert calls["n"] == 2


def test_loop_stops_when_nothing_repairable(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    calls = _fake_lint(monkeypatch, [
        "game/script.rpy:1: some unrelated error",
    ])
    res = lintfix.run_repair_loop(
        "sdk", str(work.parent), str(work), str(orig),
        {"images/bg.png": "images/bg.webp"})
    assert res.ok is False and res.rounds == 0
    assert calls["n"] == 1


def test_loop_respects_max_rounds(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    # 每轮都报同一个问题：修一次后 done 集合会拦住它，不会死循环
    calls = _fake_lint(monkeypatch, [
        "game/script.rpy:1: Could not find images/bg.webp",
    ])
    res = lintfix.run_repair_loop(
        "sdk", str(work.parent), str(work), str(orig),
        {"images/bg.png": "images/bg.webp"}, max_rounds=1)
    assert res.ok is False and res.rounds == 1
    assert calls["n"] == 2
