"""lint 自动修复闭环（BACKLOG F5）回归测试：解析、归因、回滚、复跑。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rtools import lintfix, procutil, verifier


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

def test_parse_typical_lint_lines():
    text = "\n".join([
        "game/script.rpy:41: Could not find image (bg room).",
        "game/space.rpy:9 Could not find image (space).",
        "game/sub/ui.rpym:7: 'foo' is not defined.",
        "D:/proj/game/common.rpy:12: unreachable statement",
        "",
        "Warnings: 2, Errors: 1",
    ])
    issues = lintfix.parse_lint_output(text)
    assert [i.line for i in issues if i.file] == [41, 9, 7, 12]
    assert issues[0].file == "game/script.rpy"
    assert issues[2].file == "game/sub/ui.rpym"
    # 盘符路径归一化成正斜杠，盘符本身保留
    assert issues[3].file == "D:/proj/game/common.rpy"
    # 没有位置前缀的汇总行也保留，但不带 file/line
    assert any(i.file == "" and "Warnings" in i.raw for i in issues)


def test_parse_empty_output():
    assert lintfix.parse_lint_output("") == []
    assert lintfix.parse_lint_output(None) == []


# ---------------------------------------------------------------------------
# 归因
# ---------------------------------------------------------------------------

def test_plan_matches_full_path():
    issues = [lintfix.LintIssue(raw="game/script.rpy:1: Could not find images/bg.webp",
                                file="game/script.rpy", line=1,
                                message="Could not find images/bg.webp")]
    plan = lintfix.plan_repairs(issues, {"images/bg.png": "images/bg.webp"})
    assert len(plan) == 1
    assert plan[0].old == "images/bg.png" and plan[0].revert_refs is True


def test_plan_respects_name_guards():
    """gui_logo.png 里含 logo.png，但不是同一引用。"""
    issues = lintfix.parse_lint_output("game/script.rpy:1 Could not find gui_logo.png")
    assert lintfix.plan_repairs(issues, {"images/logo.png": "images/logo.webp"}) == []


def test_plan_ambiguous_basename_needs_full_path():
    rename = {"a/bg.png": "a/bg.webp", "b/bg.png": "b/bg.webp"}
    bare = [lintfix.LintIssue(raw="game/script.rpy:1: Could not find bg.webp",
                              file="game/script.rpy", line=1,
                              message="Could not find bg.webp")]
    assert lintfix.plan_repairs(bare, rename) == []
    full = [lintfix.LintIssue(raw="game/script.rpy:1: Could not find a/bg.webp",
                              file="game/script.rpy", line=1,
                              message="Could not find a/bg.webp")]
    plan = lintfix.plan_repairs(full, rename)
    assert [r.old for r in plan] == ["a/bg.png"]


def test_plan_old_name_only_restores_file():
    """lint 点名旧名：只补回原件，不撤销已完成的改写。"""
    issues = [lintfix.LintIssue(raw="game/script.rpy:1: Could not find images/bg.png",
                                file="game/script.rpy", line=1,
                                message="Could not find images/bg.png")]
    plan = lintfix.plan_repairs(issues, {"images/bg.png": "images/bg.webp"})
    assert len(plan) == 1 and plan[0].revert_refs is False


def test_plan_no_rename_map():
    issues = [lintfix.LintIssue(raw="x", message="anything")]
    assert lintfix.plan_repairs(issues, {}) == []


def test_plan_ignores_unlocated_asset_mentions():
    issues = [lintfix.LintIssue(raw="summary mentions images/bg.webp",
                                message="summary mentions images/bg.webp")]
    assert lintfix.plan_repairs(issues, {"images/bg.png": "images/bg.webp"}) == []


def test_plan_merges_old_then_new_evidence():
    rename = {"images/bg.png": "images/bg.webp"}
    issues = [
        lintfix.LintIssue(raw="game/script.rpy:1: old",
                          file="game/script.rpy", line=1,
                          message="Could not find images/bg.png"),
        lintfix.LintIssue(raw="game/script.rpy:2: new",
                          file="game/script.rpy", line=2,
                          message="Could not find images/bg.webp"),
    ]
    plan = lintfix.plan_repairs(issues, rename)
    assert len(plan) == 1 and plan[0].revert_refs is True
    assert "old" in plan[0].reason and "new" in plan[0].reason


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


def test_apply_accounts_reverted_bytes_by_kind(tmp_path):
    orig, work = _make_pair(tmp_path)
    rep = lintfix.Repair(old="images/bg.png", new="images/bg.webp", reason="x")
    out = lintfix.apply_repairs([rep], str(work), str(orig))
    assert out.reverted_saved_bytes == len(b"original-png") - len(b"converted-webp")
    assert out.reverted_by_kind == {"image": out.reverted_saved_bytes}


def test_apply_restores_script_snapshot_and_keeps_new_file_on_rewrite_failure(
        tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    before = (work / "script.rpy").read_bytes()

    def partial_failure(self, mapping):
        path = self.game_dir / "script.rpy"
        path.write_text('image bg room = "images/bg.png"\n', encoding="utf-8")
        raise OSError("simulated write failure")

    monkeypatch.setattr(lintfix.RefIndex, "rewrite", partial_failure)
    rep = lintfix.Repair(old="images/bg.png", new="images/bg.webp", reason="x")
    out = lintfix.apply_repairs([rep], str(work), str(orig))
    assert (work / "script.rpy").read_bytes() == before
    assert (work / "images/bg.png").exists()
    assert (work / "images/bg.webp").exists()
    assert out.skipped and "脚本快照" in out.skipped[-1]
    assert [r.action for r in out.records] == ["lint_repair"]
    assert out.repaired[0].revert_refs is False
    assert out.reverted_saved_bytes == len(b"original-png")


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


def test_loop_uses_initial_lint_and_reports_final_suspects(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    calls = _fake_lint(monkeypatch, [""])
    initial = {
        "ran": True, "ok": False, "summary": "有错误",
        "output": "game/script.rpy:1: Could not find images/bg.webp",
        "suspects": ["initial"],
    }
    res = lintfix.run_repair_loop(
        "sdk", str(work.parent), str(work), str(orig),
        {"images/bg.png": "images/bg.webp"}, initial_lint=initial)
    assert res.ok is True
    assert calls["n"] == 1

    assert res.suspects == []
    delta = len(b"original-png") - len(b"converted-webp")
    assert res.reverted_saved_bytes == delta
    assert res.reverted_by_kind == {"image": delta}


def test_apply_old_name_only_keeps_converted_file_and_counts_extra_copy(tmp_path):
    orig, work = _make_pair(tmp_path)
    before = (work / "script.rpy").read_bytes()
    rep = lintfix.Repair("images/bg.png", "images/bg.webp", "old missing", False)
    out = lintfix.apply_repairs([rep], str(work), str(orig))
    assert (work / "script.rpy").read_bytes() == before
    assert (work / rep.old).read_bytes() == (orig / rep.old).read_bytes()
    assert (work / rep.new).exists()
    assert out.reverted_saved_bytes == (orig / rep.old).stat().st_size


def test_apply_copy_failure_leaves_scripts_and_converted_resource_untouched(
        tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    before = (work / "script.rpy").read_bytes()

    def fail_copy(src, dst):
        Path(dst).write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(lintfix.shutil, "copy2", fail_copy)
    rep = lintfix.Repair("images/bg.png", "images/bg.webp", "x")
    out = lintfix.apply_repairs([rep], str(work), str(orig))
    assert not (work / rep.old).exists()
    assert (work / rep.new).exists()
    assert (work / "script.rpy").read_bytes() == before
    assert not list(work.rglob(".lintfix-*"))
    assert out.repaired == [] and out.records == [] and out.skipped
    assert out.reverted_saved_bytes == 0


def test_apply_delete_failure_keeps_both_files_and_counts_actual_bytes(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    unlink = Path.unlink

    def fail_converted(path, *args, **kwargs):
        if path.suffix == ".webp":
            raise PermissionError("file locked")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_converted)
    rep = lintfix.Repair("images/bg.png", "images/bg.webp", "x")
    out = lintfix.apply_repairs([rep], str(work), str(orig))
    assert (work / rep.old).exists() and (work / rep.new).exists()
    assert '"images/bg.png"' in (work / "script.rpy").read_text(encoding="utf-8")
    assert out.reverted_saved_bytes == (orig / rep.old).stat().st_size
    assert out.skipped and not out.repaired[0].revert_refs


def test_apply_refuses_original_directory(tmp_path):
    orig, _ = _make_pair(tmp_path)
    rep = lintfix.Repair("images/bg.png", "images/bg.webp", "x")
    with pytest.raises(ValueError, match="工作副本"):
        lintfix.apply_repairs([rep], str(orig), str(orig))
    assert (orig / rep.old).read_bytes() == b"original-png"


def test_apply_uses_archive_names_for_reference_ambiguity(tmp_path):
    orig, work = _make_pair(tmp_path)
    script = work / "script.rpy"
    script.write_text('image bg = "images/bg.webp"\nimage other = "bg.webp"\n', encoding="utf-8")
    rep = lintfix.Repair("images/bg.png", "images/bg.webp", "x")
    lintfix.apply_repairs([rep], str(work), str(orig),
                         asset_names=[rep.new, "packed/bg.webp"])
    text = script.read_text(encoding="utf-8")
    assert 'image bg = "images/bg.png"' in text
    assert 'image other = "bg.webp"' in text


def test_loop_can_upgrade_file_only_repair_to_reference_rollback(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    calls = _fake_lint(monkeypatch, [
        "game/script.rpy:1 Could not find images/bg.png",
        "game/script.rpy:2 Could not load images/bg.webp",
        "",
    ])
    res = lintfix.run_repair_loop("sdk", str(work.parent), str(work), str(orig),
                                   {"images/bg.png": "images/bg.webp"})
    assert res.ok and res.rounds == 2 and calls["n"] == 3
    assert not (work / "images/bg.webp").exists()
    assert 'images/bg.png' in (work / "script.rpy").read_text(encoding="utf-8")
    assert res.reverted_saved_bytes == len(b"original-png") - len(b"converted-webp")


def test_loop_keeps_final_failure_suspects(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    final = {"ok": False, "summary": "still broken", "output": "unrelated",
             "suspects": ["game/other.rpy:2 unrelated"]}
    monkeypatch.setattr(verifier, "lint_project", lambda *a: final)
    initial = {"ok": False, "summary": "broken",
               "output": "game/script.rpy:1 Could not load images/bg.webp"}
    res = lintfix.run_repair_loop("sdk", str(work.parent), str(work), str(orig),
                                   {"images/bg.png": "images/bg.webp"}, initial_lint=initial)
    assert not res.ok and res.suspects == final["suspects"]


def test_loop_cancel_before_repair_leaves_work_untouched(tmp_path):
    orig, work = _make_pair(tmp_path)
    with pytest.raises(procutil.TaskCancelled):
        lintfix.run_repair_loop("sdk", str(work.parent), str(work), str(orig),
                                 {"images/bg.png": "images/bg.webp"}, cancel=lambda: True)
    assert not (work / "images/bg.png").exists()
    assert (work / "images/bg.webp").exists()


def test_loop_preserves_records_when_lint_is_cancelled_after_repair(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)

    def cancel_lint(*args):
        raise procutil.TaskCancelled("cancel during lint")

    monkeypatch.setattr(verifier, "lint_project", cancel_lint)
    result = lintfix.LoopResult()
    initial = {"ok": False, "summary": "broken",
               "output": "game/script.rpy:1 Could not load images/bg.webp"}
    with pytest.raises(procutil.TaskCancelled):
        lintfix.run_repair_loop("sdk", str(work.parent), str(work), str(orig),
                                 {"images/bg.png": "images/bg.webp"},
                                 initial_lint=initial, result=result)
    assert result.repaired and any(r.action == "lint_repair" for r in result.records)
    assert result.reverted_saved_bytes == len(b"original-png") - len(b"converted-webp")
    assert (work / "images/bg.png").exists() and not (work / "images/bg.webp").exists()


def test_apply_partial_cancel_keeps_completed_copy_in_outcome(tmp_path):
    orig, work = _make_pair(tmp_path)
    first = lintfix.Repair("images/bg.png", "images/bg.webp", "x")
    second = lintfix.Repair("images/other.png", "images/other.webp", "x")
    outcome = lintfix.RepairOutcome()
    with pytest.raises(procutil.TaskCancelled):
        lintfix.apply_repairs([first, second], str(work), str(orig), outcome=outcome,
                             cancel=lambda: (work / first.old).exists())
    assert len(outcome.repaired) == len(outcome.records) == 1
    assert not outcome.repaired[0].revert_refs
    assert outcome.reverted_saved_bytes == len(b"original-png")
    assert (work / first.new).exists()


def test_apply_cancellation_during_rewrite_restores_snapshot(tmp_path, monkeypatch):
    orig, work = _make_pair(tmp_path)
    before = (work / "script.rpy").read_bytes()

    def interrupt_rewrite(self, mapping):
        (work / "script.rpy").write_bytes(b"partial")
        raise procutil.TaskCancelled("cancel during rewrite")

    monkeypatch.setattr(lintfix.RefIndex, "rewrite", interrupt_rewrite)
    outcome = lintfix.RepairOutcome()
    rep = lintfix.Repair("images/bg.png", "images/bg.webp", "x")
    with pytest.raises(procutil.TaskCancelled):
        lintfix.apply_repairs([rep], str(work), str(orig), outcome=outcome)
    assert (work / "script.rpy").read_bytes() == before
    assert (work / rep.old).exists() and (work / rep.new).exists()
    assert [r.action for r in outcome.records] == ["lint_repair"]


@pytest.mark.parametrize("mode", ["clean", "failed", "cancelled", "off"])
def test_project_repair_accounting_and_cancellation(tmp_path, monkeypatch, mode):
    from PIL import Image
    from rtools import pipeline
    from rtools.config import OptimizeOptions

    game = tmp_path / "project" / "game"
    game.mkdir(parents=True)
    # 无压缩 PNG 确保超过最低优化阈值，转换器与 SDK 均用可控桩。
    Image.new("RGB", (256, 256), (10, 20, 30)).save(game / "bg.png", compress_level=0)
    original = (game / "bg.png").read_bytes()
    (game / "script.rpy").write_text('image bg = "bg.png"\n', encoding="utf-8")
    monkeypatch.setattr(pipeline.packager, "find_sdk", lambda *a: "sdk")

    def convert(src, dst, *args, **kwargs):
        Path(dst).write_bytes(b"converted")
        return {"status": "ok", "old_size": len(original), "new_size": len(b"converted")}

    monkeypatch.setattr(pipeline, "optimize_image", convert)
    calls = []

    def lint(sdk, project):
        calls.append(project)
        work_game = Path(project) / "game"
        if len(calls) == 1:
            assert (work_game / "bg.webp").exists()
            return {"ran": True, "ok": False, "summary": "broken",
                    "output": "game/script.rpy:1 Image bg uses file 'bg.webp', which is not loadable.",
                    "suspects": ["initial"]}
        assert (work_game / "bg.png").read_bytes() == original
        assert not (work_game / "bg.webp").exists()
        if mode == "cancelled":
            raise procutil.TaskCancelled("cancelled on second lint")
        return {"ran": True, "ok": mode == "clean", "summary": "final",
                "output": "", "suspects": [] if mode == "clean" else ["final suspect"]}

    monkeypatch.setattr(verifier, "lint_project", lint)
    opts = OptimizeOptions(preset="aggressive", lint_fix=mode != "off", use_cache=False,
                           do_audio=False, do_fonts=False)
    out = tmp_path / "out"
    if mode == "cancelled":
        with pytest.raises(procutil.TaskCancelled):
            pipeline.run_project(str(game.parent), opts, str(tmp_path / "work"), str(out))
    else:
        result = pipeline.run_project(str(game.parent), opts, str(tmp_path / "work"), str(out))
        assert result["saved_bytes"] == (len(original) - len(b"converted") if mode == "off" else 0)
        assert result["saved_by_kind"]["image"] == result["saved_bytes"]
        assert result["validation"]["suspects"] == (
            ["initial"] if mode == "off" else [] if mode == "clean" else ["final suspect"])
        assert result["validation"]["ok"] == (mode == "clean")
    data = json.loads((out / "changelog.json").read_text(encoding="utf-8"))
    assert data["saved_bytes"] == (len(original) - len(b"converted") if mode == "off" else 0)
    assert sum(r["action"] == "lint_repair" for r in data["records"]) == (0 if mode == "off" else 1)
    assert len(calls) == (1 if mode == "off" else 2)
    assert (game / "bg.png").read_bytes() == original
    assert (game / "script.rpy").read_text(encoding="utf-8") == 'image bg = "bg.png"\n'
