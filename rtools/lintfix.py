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
（末尾 6000 字符）；超长输出被截断时，下一轮复跑会继续看到剩余问题。
RPA 封包内的资源没有散文件可回滚，只跳过并在原因里说明。
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import verifier
from .models import ChangeRecord
from .refs import RefIndex

MAX_ROUNDS = 3

# 与 refs.RefIndex 同一套边界：文件名的一部分不算引用
_LEFT_GUARD = r"(?<![\w.\-/])"
_RIGHT_GUARD = r"(?![\w.\-/@])"
# 带位置的 lint 行：game/script.rpy:41: 消息（.rpym 也认；兼容 D:/... 盘符）
_LOC_RE = re.compile(
    r"^(?P<file>(?:[A-Za-z]:)?[^:]+\.rpym?):(?P<line>\d+):\s*(?P<msg>.*)$")


@dataclass(frozen=True)
class LintIssue:
    """一条 lint 问题；没有位置前缀的行 file 为空、line 为 0。"""
    raw: str
    file: str = ""
    line: int = 0
    message: str = ""


def parse_lint_output(text: str) -> list[LintIssue]:
    """把 lint 文本拆成问题列表；空行与纯汇总行不收。"""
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

    planned: dict[str, Repair] = {}
    for issue in issues:
        text = issue.message or issue.raw
        for old, new in rename_map.items():
            old = old.replace("\\", "/")
            new = new.replace("\\", "/")
            if new in planned:
                continue
            # 完整路径永远算证据；裸名只在全局唯一时才算
            new_variants = [new]
            new_bare = new.rsplit("/", 1)[-1]
            if base_counts.get(new_bare, 0) == 1:
                new_variants.append(new_bare)
            old_variants = [old]
            old_bare = old.rsplit("/", 1)[-1]
            if base_counts.get(old_bare, 0) == 1:
                old_variants.append(old_bare)

            hit_new = any(re.search(_LEFT_GUARD + re.escape(v) + _RIGHT_GUARD, text)
                          for v in new_variants)
            hit_old = any(re.search(_LEFT_GUARD + re.escape(v) + _RIGHT_GUARD, text)
                          for v in old_variants)
            if hit_new:
                planned[new] = Repair(old=old, new=new, reason=issue.raw,
                                      revert_refs=True)
            elif hit_old:
                # 旧名还被引用：只把原件补回来，保留新文件与已完成的改写
                planned[new] = Repair(old=old, new=new, reason=issue.raw,
                                      revert_refs=False)
    return list(planned.values())


@dataclass
class RepairOutcome:
    records: list[ChangeRecord] = field(default_factory=list)
    repaired: list[Repair] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def apply_repairs(repairs: list[Repair], working_game_dir: str,
                  original_game_dir: str) -> RepairOutcome:
    """执行回滚：先撤销引用改写，再把原件复制回来、删掉换名后的文件。"""
    outcome = RepairOutcome()
    if not repairs:
        return outcome
    work = Path(working_game_dir)
    orig = Path(original_game_dir)

    # 只处理原件还在的项；RPA 内资源/已被清掉的原件只能跳过
    doable: list[Repair] = []
    for rep in repairs:
        if (orig / rep.old).is_file():
            doable.append(rep)
        else:
            outcome.skipped.append(
                f"{rep.old}：原件不在工程目录（可能来自 RPA 封包或已被清理），跳过回滚")
    if not doable:
        return outcome

    # 1) 撤销脚本改写。RefIndex 在 rewrite 后不刷新内存行，这里按当前磁盘
    #    重建一份，避免拿旧内容做第二次替换。先做改写再动文件：此时新名还在，
    #    裸名的唯一性判定才与当初那次改写一致。
    inverse = {rep.new: rep.old for rep in doable if rep.revert_refs}
    if inverse:
        try:
            idx = RefIndex(str(work))
            outcome.records.extend(idx.rewrite(inverse))
        except OSError as e:   # 脚本读不了不阻断文件回滚，如实记录
            outcome.skipped.append(f"撤销引用改写失败：{e}")

    # 2) 原件复制回来、新文件删掉
    for rep in doable:
        src = orig / rep.old
        dst = work / rep.old
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        new_path = work / rep.new
        if rep.revert_refs and new_path.is_file() and new_path != dst:
            new_path.unlink()
        outcome.repaired.append(rep)
        outcome.records.append(ChangeRecord(
            action="lint_repair",
            src=rep.old,
            dst=rep.new if rep.revert_refs else "",
            detail=("lint 报错后回滚为原件并撤销引用改写："
                    if rep.revert_refs else "lint 报错后补回原件（保留新文件）：")
                   + rep.reason,
        ))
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

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "rounds": self.rounds,
            "summary": self.summary,
            "repaired": [{"old": r.old, "new": r.new,
                          "revert_refs": r.revert_refs} for r in self.repaired],
            "skipped": self.skipped,
        }


def run_repair_loop(sdk: str, working_project: str, working_game_dir: str,
                    original_game_dir: str, rename_map: dict[str, str],
                    asset_names=None, progress=None,
                    max_rounds: int = MAX_ROUNDS) -> LoopResult:
    """lint -> 归因 -> 回滚 -> 复跑，直到干净或没有新的可修项。"""
    result = LoopResult()
    lint = verifier.lint_project(sdk, working_project)
    result.summary = lint["summary"]
    result.output = lint.get("output", "")
    done: set[str] = set()
    while not lint["ok"] and result.rounds < max_rounds:
        issues = parse_lint_output(lint.get("output", ""))
        plan = [r for r in plan_repairs(issues, rename_map, asset_names)
                if r.new not in done]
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
        outcome = apply_repairs(plan, working_game_dir, original_game_dir)
        done |= {r.new for r in outcome.repaired}
        result.records.extend(outcome.records)
        result.repaired.extend(outcome.repaired)
        result.skipped.extend(outcome.skipped)
        if not outcome.repaired:
            break
        lint = verifier.lint_project(sdk, working_project)
        result.summary = lint["summary"]
        result.output = lint.get("output", "")
    result.ok = bool(lint["ok"])
    return result
