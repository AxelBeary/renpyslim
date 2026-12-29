"""lint 输出驱动的自动修复闭环（BACKLOG F5）。

优化跑完后官方 lint 若报错，本模块只修「能归因到本次改动」的问题：
把被 lint 点名的已换名资源回滚成原件，并撤销对应的脚本引用改写，
然后复跑 lint，直到干净或没有新的可修项（最多 MAX_ROUNDS 轮）。

安全口径与 pipeline 一致：
- 只作用于工作副本；原件目录只读（回滚从原件复制回来）。in_place 模式
  不执行（原件已被改，回滚语义不成立），由调用方拒绝。
- 只回滚本次 rename_map 里登记过的文件，绝不碰用户其他资源。
- 裸文件名只在「本次改动里唯一、且现有资源里也唯一」时才当证据，
  与 refs.RefIndex 的左右守卫口径一致，防 logo.png 误伤 gui_logo.png。
- 修复内容全部进 changelog（action="lint_repair"），不静默。

已知边界（如实记录）：解析基于 verifier.lint_project 返回的 output
（末尾 6000 字符及另附的完整疑似错误行）。
RPA 封包内的资源没有散文件可回滚，只跳过并在原因里说明。
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import procutil, verifier
from .models import ChangeRecord, kind_of
from .refs import RefIndex

MAX_ROUNDS = 3

# 与 refs.RefIndex 同一套边界：文件名的一部分不算引用
_LEFT_GUARD = r"(?<![\w.\-/])"
_RIGHT_GUARD = r"(?![\w.\-/@])"
# 官方格式为 game/script.rpy:41 消息，也兼容行号后带冒号的格式。
_LOC_RE = re.compile(
    r"^(?P<file>(?:[A-Za-z]:)?[^:]+\.rpym?):(?P<line>\d+)(?::|\s+)\s*(?P<msg>.*)$")


@dataclass(frozen=True)
class LintIssue:
    """一条 lint 问题；没有位置前缀的行 file 为空、line 为 0。"""
    raw: str
    file: str = ""
    line: int = 0
    message: str = ""


def parse_lint_output(text: str) -> list[LintIssue]:
    """拆分 lint 文本，跳过空行，无位置的行保留但不作为回滚证据。"""
    issues: list[LintIssue] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _LOC_RE.match(line)
        if m:
            issues.append(LintIssue(
                raw=line,
                file=m.group("file").replace("\\", "/"),
                line=int(m.group("line")),
                message=m.group("msg"),
            ))
        else:
            issues.append(LintIssue(raw=line))
    return issues


@dataclass(frozen=True)
class Repair:
    """一条回滚计划：old 是原件相对 game/ 的路径，new 是优化后的路径。"""
    old: str
    new: str
    reason: str            # 触发它的 lint 原文，进 changelog 好对账
    revert_refs: bool = True  # 是否撤销脚本里的 new -> old 改写


def _basename_counts(names) -> dict[str, int]:
    counts: dict[str, int] = {}
    for rel in names:
        bare = str(rel).replace("\\", "/").rsplit("/", 1)[-1]
        counts[bare] = counts.get(bare, 0) + 1
    return counts


def plan_repairs(issues: list[LintIssue], rename_map: dict[str, str],
                 asset_names=None) -> list[Repair]:
    """从 lint 问题里挑出可归因到本次改动的回滚项。

    rename_map: 旧相对路径 -> 新相对路径（pipeline 里同一份）。
    asset_names: 当前（优化后）资产清单，用于裸名唯一性判定；省略时
    只在本次改动范围内判定。
    """
    if not rename_map:
        return []
    # 裸名歧义判定：本次改动的所有名字 + 现有资产（若提供）
    names_pool = set(rename_map) | set(rename_map.values())
    if asset_names is not None:
        names_pool |= {str(n).replace("\\", "/") for n in asset_names}
    base_counts = _basename_counts(names_pool)

    token_hits: dict[str, list[tuple[str, str, bool]]] = {}
    for raw_old, raw_new in rename_map.items():
        old = raw_old.replace("\\", "/")
        new = raw_new.replace("\\", "/")
        new_variants = [new]
        new_bare = new.rsplit("/", 1)[-1]
        if base_counts.get(new_bare, 0) == 1:
            new_variants.append(new_bare)
        old_variants = [old]
        old_bare = old.rsplit("/", 1)[-1]
        if base_counts.get(old_bare, 0) == 1:
            old_variants.append(old_bare)
        for v in new_variants:
            token_hits.setdefault(v, []).append((old, new, True))
        for v in old_variants:
            token_hits.setdefault(v, []).append((old, new, False))

    if not token_hits:
        return []
    sorted_tokens = sorted(token_hits.keys(), key=lambda k: (-len(k), k))
    chunk_size = 2000
    compiled_pats = [
        re.compile(
            _LEFT_GUARD
            + "(" + "|".join(re.escape(k) for k in sorted_tokens[i:i + chunk_size]) + ")"
            + _RIGHT_GUARD
        )
        for i in range(0, len(sorted_tokens), chunk_size)
    ]

    planned: dict[str, Repair] = {}
    for issue in issues:
        # 汇总与进度文字可能偶然包含资源名，只认带源码位置的诊断。
        if not issue.file or issue.line <= 0:
            continue
        text = issue.message
        matched_entries: dict[str, tuple[str, bool]] = {}
        for pat in compiled_pats:
            for m in pat.finditer(text):
                for old, new, is_new in token_hits[m.group(1)]:
                    prev = matched_entries.get(new)
                    matched_entries[new] = (old, is_new or bool(prev and prev[1]))
        for new, (old, hit_new) in matched_entries.items():
            prior = planned.get(new)
            planned[new] = Repair(
                old=old, new=new,
                reason=(prior.reason + "；" + issue.raw) if prior else issue.raw,
                revert_refs=hit_new or bool(prior and prior.revert_refs),
            )
    return list(planned.values())


@dataclass
class RepairOutcome:
    records: list[ChangeRecord] = field(default_factory=list)
    repaired: list[Repair] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    reverted_saved_bytes: int = 0
    reverted_by_kind: dict[str, int] = field(default_factory=dict)


def _check_cancel(cancel=None) -> None:
    if cancel and cancel():
        raise procutil.TaskCancelled("任务已取消。")
    procutil.check_cancelled()


def _account_restored_bytes(outcome: RepairOutcome, old: str, delta: int) -> None:
    kind = kind_of(Path(old).suffix.lower()).value
    outcome.reverted_saved_bytes += delta
    outcome.reverted_by_kind[kind] = outcome.reverted_by_kind.get(kind, 0) + delta


def apply_repairs(repairs: list[Repair], working_game_dir: str,
                  original_game_dir: str, *, asset_names=None, cancel=None,
                  outcome: RepairOutcome | None = None) -> RepairOutcome:
    """先补回原件，再撤销引用，最后删转换文件，失败或取消保留已完成记录。

    outcome 可由调用方持有，异常路径也能按实际磁盘变更收集增量。
    """
    outcome = outcome if outcome is not None else RepairOutcome()
    if not repairs:
        return outcome
    work = Path(working_game_dir)
    orig = Path(original_game_dir)
    if work.resolve() == orig.resolve():
        raise ValueError("lint 自动修复只允许在工作副本执行。")

    # 先原子补回原件，复制失败时不动引用和转换后的资源。
    doable: list[tuple[Repair, int, int]] = []
    for rep in repairs:
        _check_cancel(cancel)
        src, dst = orig / rep.old, work / rep.old
        if not src.is_file():
            outcome.skipped.append(
                f"{rep.old}：原件不在工程目录（可能来自 RPA 封包或已被清理），跳过回滚")
            continue
        temp = None
        try:
            before = dst.stat().st_size if dst.is_file() else 0
            dst.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix=".lintfix-", dir=dst.parent)
            os.close(fd)
            temp = Path(name)
            shutil.copy2(src, temp)
            size = temp.stat().st_size
            _check_cancel(cancel)
            temp.replace(dst)
        except OSError as e:
            outcome.skipped.append(f"{rep.old}：恢复原件失败，保留转换后资源：{e}")
            continue
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        _account_restored_bytes(outcome, rep.old, size - before)
        index = len(outcome.repaired)
        outcome.repaired.append(Repair(rep.old, rep.new, rep.reason, revert_refs=False))
        record_index = len(outcome.records)
        outcome.records.append(ChangeRecord(
            action="lint_repair", src=rep.old,
            detail="lint 报错后补回原件（保留新文件）：" + rep.reason))
        doable.append((rep, index, record_index))

    inverse = {rep.new: rep.old for rep, _, _ in doable if rep.revert_refs}
    if not inverse:
        return outcome
    _check_cancel(cancel)
    # 保留 RPA 内资源参与裸名歧义判断，与正向改写使用相同资产清单。
    names = None if asset_names is None else (
        set(asset_names) | {rep.old for rep, _, _ in doable})
    snapshots: dict[Path, bytes] = {}
    try:
        idx = RefIndex(str(work), asset_names=names)
        touched = {frel for new in inverse for frel, _ in idx.find(new)}
        for frel in touched:
            path = work / frel
            snapshots[path] = path.read_bytes()
        rewrite_records = idx.rewrite(inverse)
    except BaseException as e:
        # write_bytes 可能已写了部分文件。撤回脚本改动，保留两份资源，
        # 不把已恢复的引用改写记入 changelog。
        for path, data in snapshots.items():
            try:
                path.write_bytes(data)
            except OSError as restore_error:
                outcome.skipped.append(f"恢复脚本快照失败 {path.name}：{restore_error}")
        if not isinstance(e, Exception) or isinstance(e, procutil.TaskCancelled):
            raise
        outcome.skipped.append(f"撤销引用改写失败，已尝试恢复脚本快照，保留转换后资源：{e}")
        return outcome
    outcome.records.extend(rewrite_records)

    for rep, index, record_index in doable:
        if not rep.revert_refs:
            continue
        _check_cancel(cancel)
        new_path = work / rep.new
        if new_path != work / rep.old:
            try:
                size = new_path.stat().st_size if new_path.is_file() else 0
                new_path.unlink(missing_ok=True)
            except OSError as e:
                outcome.skipped.append(f"{rep.new}：引用已撤回，转换后资源删除失败：{e}")
                continue
            _account_restored_bytes(outcome, rep.old, -size)
        outcome.repaired[index] = rep
        outcome.records[record_index] = ChangeRecord(
            action="lint_repair", src=rep.old, dst=rep.new,
            detail="lint 报错后回滚为原件并撤销引用改写：" + rep.reason)
    return outcome


@dataclass
class LoopResult:
    ok: bool = False
    rounds: int = 0
    summary: str = ""
    output: str = ""
    records: list[ChangeRecord] = field(default_factory=list)
    repaired: list[Repair] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    suspects: list[str] = field(default_factory=list)
    reverted_saved_bytes: int = 0
    reverted_by_kind: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "rounds": self.rounds,
            "summary": self.summary,
            "repaired": [{"old": r.old, "new": r.new,
                          "revert_refs": r.revert_refs} for r in self.repaired],
            "skipped": self.skipped,
            "suspects": self.suspects,
            "reverted_saved_bytes": self.reverted_saved_bytes,
            "reverted_by_kind": self.reverted_by_kind,
        }


def run_repair_loop(sdk: str, working_project: str, working_game_dir: str,
                    original_game_dir: str, rename_map: dict[str, str],
                    asset_names=None, progress=None,
                    max_rounds: int = MAX_ROUNDS, initial_lint=None,
                    cancel=None, result: LoopResult | None = None) -> LoopResult:
    """lint -> 归因 -> 回滚 -> 复跑，直到干净或没有新的可修项。"""
    result = result if result is not None else LoopResult()
    _check_cancel(cancel)
    lint = initial_lint if initial_lint is not None else verifier.lint_project(
        sdk, working_project)
    result.summary = lint["summary"]
    result.output = lint.get("output", "")
    done: set[tuple[str, bool]] = set()
    current_names = set(asset_names) if asset_names is not None else None
    while not lint["ok"] and result.rounds < max_rounds:
        _check_cancel(cancel)
        issues = parse_lint_output(lint.get("output", ""))
        plan = [r for r in plan_repairs(issues, rename_map, current_names)
                if (r.new, True) not in done and (r.new, r.revert_refs) not in done]
        if not plan:
            break
        result.rounds += 1
        if progress is not None:
            # 这里不带 code：结构化日志的 code 清单只登记三份核心源码发出的
            # 键（tests/test_log_i18n.py 的契约），本模块属可选修复层，
            # 轮次进度按人话原文显示即可。
            progress.emit(
                "verify",
                f"lint 自动修复第 {result.rounds} 轮：回滚 {len(plan)} 个资源……")
        outcome = RepairOutcome()
        try:
            apply_repairs(plan, working_game_dir, original_game_dir,
                          asset_names=current_names, cancel=cancel, outcome=outcome)
        finally:
            # 后续 lint 被取消或本轮中途失败时，已完成的回滚仍必须记账。
            done |= {(r.new, r.revert_refs) for r in outcome.repaired}
            result.records.extend(outcome.records)
            result.repaired.extend(outcome.repaired)
            result.skipped.extend(outcome.skipped)
            result.reverted_saved_bytes += outcome.reverted_saved_bytes
            for kind, delta in outcome.reverted_by_kind.items():
                result.reverted_by_kind[kind] = (
                    result.reverted_by_kind.get(kind, 0) + delta)
            if current_names is not None:
                for rep in outcome.repaired:
                    current_names.add(rep.old)
                    if rep.revert_refs:
                        current_names.discard(rep.new)
        if not outcome.repaired:
            break
        _check_cancel(cancel)
        lint = verifier.lint_project(sdk, working_project)
        result.summary = lint["summary"]
        result.output = lint.get("output", "")
    result.ok = bool(lint["ok"])
    result.suspects = list(lint.get("suspects") or [])
    return result
