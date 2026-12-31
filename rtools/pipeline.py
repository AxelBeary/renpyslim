"""流水线编排：模式 A（工程优化）与模式 B（成品瘦身）。

安全原则贯穿始终：
- 默认在自动生成的工作副本上操作，原件不动；
- 每个优化器都遵循"没变小就不替换"；
- 找不到字面引用的资源绝不改名，只原地压缩；
- 全部改动写入修改清单。
"""
from __future__ import annotations

import ast
import contextvars
import fnmatch
import json
import logging
import os
import queue
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from . import analyzer, apk, archives, backup, cache, charset, config, cleanup, font_guard, font_tool, packager, procutil, report_html, scanner, verifier
from . import remap as remap_mod
from .audio_optimizer import (
    convert_audio, reencode_audio, find_ffmpeg, opus_bitrate_for_preset,
    is_voice_path,
)
from .font_optimizer import FontNotSmaller, subset_font
from .image_optimizer import (optimize_image, quantize_png, safe_downscale_image)
from .video_optimizer import compress_video
from .models import AssetKind, ChangeRecord, Progress
from .config import OptimizeOptions
from .refs import RefIndex
from .utils import fmt_size as _fmt, find_suffix_clashes, safe_join
from . import ast_scanner
from . import rpa

logger = logging.getLogger(__name__)


class PipelineError(Exception):
    pass


class PipelineCancelled(PipelineError):
    """用户主动取消（区别于真错误：不写崩溃转储）。

    审核修复（中-1）：携带被取消时本批已完成的结果，
    否则这些已落盘的改动不会进 changelog。

    issue #39：partial_results 是该批**全部**成果，不只是取消瞬间刚好
    完成的那几个——取消后已经在跑的优化器要么不落盘，要么落盘且记账，
    两者只能选一个，不能出现“产物有、清单无”。
    """

    def __init__(self, partial_results: list | None = None):
        super().__init__("cancelled")
        self.partial_results = partial_results or []


def _find_game_dir(project_dir: str) -> Path:
    game = Path(project_dir) / "game"
    if not game.is_dir():
        raise PipelineError(
            f"在 {project_dir} 里找不到 game 目录，这不是一个有效的 Ren'Py 工程。"
        )
    return game


def _flush_partial_changelog(output_dir: str, records, saved,
                             rpa_pending: int = 0) -> None:
    """取消/中断时把已完成的改动落清单（审核修复）。

    否则磁盘已被部分修改，清单却不存在，用户无从知道发生了什么。

    issue #37 / #38：这里的 records / saved 只含**已经落地**的改动。
    RPA 暂存账本（_RpaLedger）里尚未提交的资产收益绝不能写进来——
    封包没重建成功就等于没改过。还有多少暂记收益没落地，只在
    rpa_pending 里报个数，让报告与交付物对得上。
    """
    try:
        data = {"records": [r.to_dict() for r in records],
                "saved_bytes": saved, "cancelled": True}
        if rpa_pending:
            data["rpa_pending_bytes"] = rpa_pending
        _write_json(Path(output_dir) / "changelog.json", data)
    except Exception:
        pass


class _RpaLedger:
    """封包内资产的记账账本：先暂存，封包重建成功才提交（issue #37）。

    背景：封包内资产是先在临时目录里优化、再靠重建封包换进交付物的。
    重建"没变小 / 失败 / 没走到"时原件压根没动，这些资产收益与
    copy / compress 记录都只是**暂记**，绝不能当成已节省。

    旧版的做法是"先无条件并进总清单，事后按净变化把 saved 减回去"——
    数字能对，记录对不上（#37）；而且减回去的时机在取消路径之外，
    部分清单根本等不到（#38）。

    现在改成一次记账事务，两个出口口径一致：

    - 提交（封包重建成功）：该封包的 records 与**封包净变化**一起进总账，
      资产暂记值作废——索引/格式开销可能吃掉甚至反超资产收益；
    - 丢弃（没变小 / 失败 / 取消 / 异常）：records 与 saved 整体不落地。

    选"丢弃"而不是"标 reverted"：records 表示"改过什么"，标一条
    reverted 反而要读者自己减一遍，且 saved_bytes 与记录条数仍是错的。
    没落地的改动本就不该出现在清单里。

    记账口径：RPA 资产既不进 saved、也不进 records，只进这里。
    因此"总节省 = 散落资产收益 + 已提交封包的净变化"，
    这个恒等式在成功 / 部分成功 / 取消 / 异常四个出口都成立。
    """

    def __init__(self):
        self.staged: dict[str, dict] = {}

    def stage(self, rpa_name: str, records, saved: int,
              kind: str = "other") -> None:
        """暂存某个封包名下的资产改动（重建成功前不对外生效）。"""
        slot = self.staged.setdefault(
            rpa_name, {"records": [], "saved": 0, "by_kind": {}})
        slot["records"].extend(records)
        slot["saved"] += saved
        if saved:
            slot["by_kind"][kind] = slot["by_kind"].get(kind, 0) + saved

    def has_downscale(self, rpa_name: str) -> bool:
        slot = self.staged.get(rpa_name)
        return bool(slot and any(r.action == "downscale" for r in slot["records"]))

    def provisional(self) -> int:
        """还没落地的暂记收益合计（只用于报告，不参与总节省）。"""
        return sum(slot["saved"] for slot in self.staged.values())

    def commit(self, rpa_name: str, records: list) -> dict[str, int]:
        """提交：该封包的资产记录过账进总清单，并返回各类型暂记收益分布。

        暂记的资产收益**作废**——真实节省以封包净变化为准，由调用方
        单独记入。资产收益与封包净变化相加会重复记账。
        """
        slot = self.staged.pop(rpa_name, None)
        if slot:
            records.extend(slot["records"])
            return dict(slot.get("by_kind") or {})
        return {}

    def discard(self, rpa_name: str) -> None:
        """丢弃：封包没重建成功，该封包的记录与收益都不落地。"""
        self.staged.pop(rpa_name, None)


class _ChangelogFlush:
    """取消/异常出口的落清单视图：先聚合本批成果，再按现取口径落盘。

    审核修复（中-1 / 高-5）要求任何异常都把"磁盘已改的改动"写进部分清单；
    issue #38 补上另一半：落盘时机不能早于记账口径定型。旧版在调用方
    汇总/扣减之前就把清单写了出去，写进去的是当时手上那份数字。
    这里把两件事拆开：

    - absorb()：把异常带出来的本批已完成结果折进清单——封包内的资产
      不进总账，只交给 RPA 暂存账本（封包重建成功才提交）；
    - saved_ref：落盘那一刻才现取，拿到的是最新的总节省，不是快照。

    一次运行只建一个视图，成功与部分两个出口都从 total_saved() 取数：
    口径只有一个，不会出现"部分清单和成功清单算法不一样"。
    """

    def __init__(self, output_dir: str, records, saved_ref: Callable[[], int],
                 ledger=None, aggregate=None, kind: str = ""):
        self.output_dir = output_dir
        self.records = records
        self._saved_ref = saved_ref
        self._ledger = ledger
        # 调用方记账函数：(results, kind) -> 本批新增节省字节。
        # 传了它就是唯一记账者（成功与取消/异常都经它）；不传则退回
        # "只并 records/saved" 的轻量口径（测试与简单调用方用）。
        self._aggregate = aggregate
        self._kind = kind
        self._absorbed = 0

    def with_kind(self, kind: str) -> "_ChangelogFlush":
        """换一个归因标签的视图（同一份总账、同一个账本、同一个 saved 源）。"""
        return _ChangelogFlush(self.output_dir, self.records, self._saved_ref,
                               self._ledger, self._aggregate, kind)

    def with_aggregate(self, aggregate) -> "_ChangelogFlush":
        """接上调用方的记账函数（定义顺序所限，视图可能先于它创建）。"""
        self._aggregate = aggregate
        return self

    def absorb(self, results) -> "_ChangelogFlush":
        results = list(results or ())
        if self._aggregate is not None:
            # 记账者就是调用方自己：它把成果并进 saved / records / 账本，
            # total_saved() 读到的 saved 现值已经包含这一批，
            # 这里**不能**再累加一次 _absorbed（会翻倍）。
            self._aggregate(results, self._kind)
            return self
        for r in results:
            rpa = r.get("rpa")
            if rpa and self._ledger is not None:
                # 封包内资产：只挂账，重建成功之前一笔都不算已节省
                self._ledger.stage(rpa[0], r.get("records", []),
                                   r.get("saved", 0))
                continue
            self.records.extend(r.get("records", []))
            self._absorbed += r.get("saved", 0)
        return self

    def total_saved(self) -> int:
        """当前口径下的总节省。

        有 aggregate 时调用方的 saved 现值就是答案（它已并进这一批）；
        没有 aggregate 时（轻量调用方/测试）落到这里的成果只能由视图
        自己记，用 _absorbed 补上。
        """
        return self._saved_ref() + self._absorbed

    def flush(self) -> None:
        pending = self._ledger.provisional() if self._ledger is not None else 0
        _flush_partial_changelog(self.output_dir, self.records,
                                 self.total_saved(), rpa_pending=pending)


def _run_jobs_or_flush(p: Progress, stage: str, jobs: list, cancel,
                       flush: _ChangelogFlush,
                       workers_override: Optional[int] = None) -> list:
    """_run_jobs 外加中断兜底：任何异常都先把已落盘的改动记入清单。

    审核修复：
    - 中-1：取消时本批已完成的改动先聚合再落清单；
    - 高-5：非取消的真异常（文件占用/磁盘满等）同样落清单，
      磁盘已被部分修改时用户才有对账依据。
    - issue #38：落清单的口径交给 flush 视图（见 _ChangelogFlush），
      RPA 的暂记收益在这里不会被当成已节省。
    """
    try:
        if workers_override is None:
            results = _run_jobs(p, stage, jobs, cancel)
        else:
            results = _run_jobs(p, stage, jobs, cancel,
                                workers_override=workers_override)
    except PipelineCancelled as e:
        flush.absorb(e.partial_results).flush()
        raise
    except BaseException:
        flush.flush()
        raise
    flush.absorb(results)
    return results


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 第二波修复：原子写——先写同目录临时文件再 os.replace，
    # 写到一半崩溃/被杀不会留下半截环的报告文件；
    # 异常时清掉临时文件。
    # 收口修复：临时文件名含 .rtools. 标记，硬杀残留也能被
    # cleanup._is_rtools_tmp 识别并在下次运行时清掉。
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.rtools.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _check_cancel(cancel: Callable[[], bool] | None) -> None:
    """后段各步骤之间的取消检查（第二波修复）。

    在磁盘变更密集段（引用改写/封包重建/报告落盘）的每一步之前快速检查，
    取消时抛 PipelineCancelled，由调用处既有的 except 层落部分清单。
    """
    if cancel and cancel():
        raise PipelineCancelled()


def _unique_dir(path: Path) -> Path:
    """返回一个尚不存在的兄弟目录名，绝不删除已存在目录。

    交付目录名来自压缩包内的顶层文件夹名（不可信）。旧版遇到同名目录
    直接 rmtree——恶意/手滑的包能删掉 work_root 下任何同名目录；没有
    顶层 wrapper 的包里目标甚至就是解压目录本身，删完连工作副本一起丢。
    """
    for i in range(2, 1000):
        candidate = path.with_name(f"{path.name}-{i}")
        if not candidate.exists():
            return candidate
    return path.with_name(
        f"{path.name}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}")


# 交付目录登记表：放在 work_root 里，只记"本工具自己产出的交付目录名"。
# 作用是区分「上次运行自己留下的同名目录」与「用户本来就在那里的东西」：
# 前者可以清掉复用（同名输入重跑要幂等），后者一律让位绝不删。
_DELIVERY_LEDGER = ".rtools-deliveries.json"
# 交付目录里的归属标记：登记表可能过时（用户删了我们的目录、又在同名位置
# 放了自己的东西），所以删除前还要看到这个标记才认。标记在回包之后才写，
# 绝不会进交付包。
_DELIVERY_MARKER = ".rtools-delivered"


def _same_path(a: str | Path, b: str | Path) -> bool:
    """同一个路径的宽松比较（Windows 大小写不敏感，符号链接不展开）。"""
    return os.path.normcase(os.path.abspath(str(a))) == \
        os.path.normcase(os.path.abspath(str(b)))


def _load_owned_deliveries(work_root: Path) -> set[str]:
    """读登记表：返回本工具在 work_root 下产出过的交付目录名。

    只收纯名字（不含路径分隔符、不是 . / ..），防止被改写的登记表把
    清理动作引到 work_root 之外。读失败一律当空表——登记表只是台账，
    丢了顶多下次让位改名，绝不阻断任务。
    """
    try:
        payload = json.loads((work_root / _DELIVERY_LEDGER).read_text(
            encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    names = payload.get("delivered") if isinstance(payload, dict) else None
    if not isinstance(names, list):
        return set()
    owned: set[str] = set()
    for name in names:
        if not isinstance(name, str) or not name:
            continue
        if name in (".", "..") or Path(name).name != name:
            continue
        owned.add(name)
    return owned


def _mark_delivery(work_root: Path, delivered: Path) -> None:
    """标记"这个交付目录是本工具产出的"：目录内留归属标记 + 记登记表。

    必须在回包之后调用——标记文件不能被打进交付包。任一步失败都只告警：
    最坏结果是下次重跑让位改名（不幂等），绝不影响本次交付。
    """
    try:
        (delivered / _DELIVERY_MARKER).write_text(delivered.name,
                                                  encoding="utf-8")
    except OSError as exc:
        logger.warning("交付目录归属标记写入失败（%s）：%s", delivered, exc)
    owned = _load_owned_deliveries(work_root)
    owned.add(delivered.name)
    payload = {"version": 1, "delivered": sorted(owned)}
    tmp = work_root / f"{_DELIVERY_LEDGER}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, work_root / _DELIVERY_LEDGER)
    except OSError as exc:
        logger.warning("交付目录登记表写入失败（%s）：%s", work_root, exc)
        tmp.unlink(missing_ok=True)


def _claim_output_dir(target: Path, out: Path) -> Path:
    """输出目录里给交付目录挑位置：本工具上次交付的原地复用，其余让位改名。

    ⛔ 这里不往交付目录写归属标记（.rtools-delivered）：目录输入时这个目录
    就是用户要发布的成品，多一个点文件会被一起打进包里。改为在输出目录自己
    记一本台账，并且额外要求目标里存在 game/ 才认作自家产物——两道都满足才删。
    """
    if not target.exists():
        return target
    if target.name in _load_owned_deliveries(out) and (target / "game").is_dir():
        try:
            shutil.rmtree(target)
            return target
        except OSError:
            pass
    return _unique_dir(target)


def _mark_output_delivery(out: Path, delivered: Path) -> None:
    """把本次交付记进输出目录的台账。失败只告警：最坏是下次让位改名，不影响交付。"""
    owned = _load_owned_deliveries(out)
    owned.add(delivered.name)
    payload = {"version": 1, "delivered": sorted(owned)}
    tmp = out / f"{_DELIVERY_LEDGER}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, out / _DELIVERY_LEDGER)
    except OSError as exc:
        logger.warning("输出目录台账写入失败（%s）：%s", out, exc)
        tmp.unlink(missing_ok=True)


def _deliver_dir(result: dict, src: str, work_root: str, output_dir: str,
                 p: Progress) -> None:
    """目录输入的成品交付：把工作副本搬进输出目录，名字沿用输入目录名。

    压缩包输入由 run_dist_smart 的回包步骤交付；目录输入以前**没有交付动作**，
    成品只留在 work_root 的 `xxx-working-<时间戳>-<hash>` 里，输出目录只有
    analyze/changelog 两个 JSON —— 用户会以为工具没干活（2026-12-10 KSRE 实测）。
    同一块盘上是 rename，瞬时且不多占空间；跨盘由 shutil.move 退化为复制。
    """
    wd = Path(result.get("working_dir") or "")
    if not wd.is_dir():
        return
    out = Path(output_dir)
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PipelineError(f"无法创建输出目录 {out}：{exc}") from exc
    proper = Path(src).name
    if _same_path(wd.parent, out) and wd.name == proper:
        result["archive_output"] = str(wd)
        return
    target = _claim_output_dir(out / proper, out)
    p.emit("repack", f"正在把瘦身成品搬到输出目录 {target.name}……",
           code="repack_start", params={"path": str(target)})
    try:
        shutil.move(str(wd), str(target))
    except OSError as exc:
        raise PipelineError(
            f"瘦身结果已生成，但无法搬到输出目录 {target}：{exc}"
            f"（工作副本仍在 {wd}，可直接取用）") from exc
    result["working_dir"] = str(target)
    result["archive_output"] = str(target)
    _mark_output_delivery(out, target)
    p.emit("done", f"瘦身成品已交付：{target}", code="repack_done",
           params={"path": str(target)})

def _is_own_delivery(path: Path, owned: set[str]) -> bool:
    """这个目录是不是本工具自己产出的（有归属标记才认）。"""
    return path.name in owned and (path / _DELIVERY_MARKER).is_file()


def _claim_delivery_dir(target: Path, owned: set[str],
                        created_by_run: list[Path]) -> Path:
    """给交付目录挑一个能安全使用的位置，返回该路径。

    规则（安全红线：target.name 来自压缩包内容，不可信）：
    - 目录不存在 → 直接用（最常见）；
    - 目录是**本次运行自己产出的**（解压目录 / 工作副本）→ 清空后复用；
    - 目录是本工具**上次交付留下的**（登记表里有名、且目录内有归属标记）
      → 清空后复用，所以同名输入连跑两次，交付目录名稳定不变；
    - 其余（用户预置的同名目录）→ 调 _unique_dir 让位，绝不删除；
    - 是自家的但清不掉（被占用）→ 同样让位，不抛错。

    只认标记不认名字：登记表可能过时（用户删了我们的目录又在同名位置放了
    自己的东西），单看名字就把用户的东西删了。shutil.rmtree 本身不会跟随
    目录内的 junction/符号链接（实测目标内容不受影响），口径与备份一致。
    """
    if not target.exists():
        return target
    mine = _is_own_delivery(target, owned) or any(
        _same_path(target, p) for p in created_by_run)
    if mine:
        try:
            shutil.rmtree(target)
            return target
        except OSError:
            pass
    return _unique_dir(target)


def _load_rules(src_dir: str, options: OptimizeOptions) -> config.ProjectConfig:
    """加载工程根 renpyslim.toml 规则并合入 options.exclude_globs。"""
    try:
        cfg = config.load_project_config(src_dir)
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc
    extra = [str(x).replace("\\", "/")
             for x in (getattr(options, "exclude_globs", None) or []) if x]
    if extra:
        cfg.exclude.extend(extra)
    return cfg


def _matches_any(rel: str, patterns: list[str]) -> bool:
    if not patterns:
        return False
    norm = rel.replace("\\", "/").lstrip("/").lower()
    return any(fnmatch.fnmatch(norm, pat) for pat in patterns)


def _apply_ast_protections(
    game_dir: str | Path, options: OptimizeOptions, report
) -> tuple[set[str], list[str], list[str]]:
    """扫描 Live2D/Spine 与动态脚本模板，返回 (受保护图片集合, 图片模板通配, 音频模板通配)。"""
    patterns = ast_scanner.scan_script_patterns(game_dir)
    if "protected_textures" in patterns:
        protected_textures = set(patterns.get("protected_textures") or [])
    else:
        protected_textures = ast_scanner.find_protected_external_textures(game_dir)
    if protected_textures:
        report.warnings.append(
            f"检测到 {len(protected_textures)} 个 Live2D/Spine 纹理（清单文件引用），"
            "已跳过改名与换格式，仅做同名无损压缩。")
    auto_tpls = patterns.get("auto_templates") or []
    auto_img_pats = [
        t.replace("\\", "/").replace("%s", "*").lstrip("/").lower()
        for t in auto_tpls
    ]
    if auto_img_pats:
        report.warnings.append(
            f"检测到 {len(auto_img_pats)} 条 imagebutton auto 动态图片模板，"
            "匹配图片已保护，跳过改名转换以防按钮状态失效。")
    auto_voices = patterns.get("auto_voice") or []
    auto_aud_pats = [
        re.sub(r"\{[^}]+\}", "*", t.replace("\\", "/")).lstrip("/").lower()
        for t in auto_voices
    ]
    if auto_aud_pats:
        report.warnings.append(
            f"检测到 {len(auto_aud_pats)} 条 config.auto_voice 动态语音模板，"
            "非重映射模式下已跳过改名转换，确保自动配音不断链。")
    side_masks = patterns.get("side_mask_files") or []
    if side_masks and options.do_videos:
        report.warnings.append(
            f"检测到 {len(side_masks)} 个脚本含 Movie(side_mask=True) 透明遮罩视频"
            f"（如 {', '.join(side_masks[:3])}）；重编码可能引起绿边或错位，建议压缩后实机确认。")
    if patterns.get("uses_list_files") and options.convert_png_webp:
        report.warnings.append(
            "脚本使用了 renpy.list_files() 动态遍历目录：换格式后请启动游戏确认动态加载资源正常。")
    return protected_textures, auto_img_pats, auto_aud_pats


def _resolve_image_params(
    rel: str, options: OptimizeOptions, preset, project_cfg: config.ProjectConfig
) -> tuple[int, int]:
    """按资产规则 > options 覆写 > 档位默认值 解析图片质量与长边上限。"""
    rule = project_cfg.resolve_for_asset(rel)
    q_ov = getattr(options, "image_quality_override", None)
    quality = int(rule.get("image_quality") or q_ov or preset.image_quality)
    if rule.get("max_image_dim") is not None:
        max_dim = int(rule["max_image_dim"] or 0)
    else:
        max_dim = int(getattr(options, "max_image_dim", 0) or 0)
    return quality, max_dim


def _resolve_audio_params(
    rel: str, options: OptimizeOptions, preset,
    project_cfg: config.ProjectConfig, use_opus: bool,
) -> tuple[str, int, int]:
    """解析单条音频的目标编码、码率与声道。"""
    rule = project_cfg.resolve_for_asset(rel)
    codec = rule.get("audio_codec") or ("opus" if use_opus else "vorbis")
    if codec == "opus" and not use_opus:
        codec = "vorbis"
    if rule.get("audio_channels") is not None:
        channels = int(rule["audio_channels"] or 0)
    else:
        channels = int(getattr(options, "audio_channels", 0) or 0)
        # 语音目录在 Opus 模式下默认自动单声道 + 紧码率（规则未显式覆写时）
        if channels == 0 and codec == "opus" and is_voice_path(rel):
            channels = 1
    br_ov = (rule.get("audio_bitrate_k")
             if rule.get("audio_bitrate_k") is not None
             else getattr(options, "audio_bitrate_override", None))
    if codec == "opus":
        bitrate_k = opus_bitrate_for_preset(options.preset, br_ov, channels)
    elif br_ov and int(br_ov) > 0:
        bitrate_k = int(br_ov)
    else:
        bitrate_k = preset.audio_bitrate_k
    return codec, bitrate_k, channels


def _distribute_rpa_net(saved_by_kind: dict[str, int],
                        kind_weights: dict[str, int],
                        net_delta: int) -> None:
    """按封包内各类型暂记收益占比，把封包净变化分摊进 saved_by_kind。"""
    total_w = sum(max(0, w) for w in kind_weights.values())
    if total_w <= 0:
        saved_by_kind["other"] = saved_by_kind.get("other", 0) + net_delta
        return
    allocated = 0
    best_kind = max(kind_weights.items(), key=lambda kv: kv[1])[0]
    for k, w in kind_weights.items():
        if w <= 0:
            continue
        share = int(net_delta * (w / total_w))
        saved_by_kind[k] = saved_by_kind.get(k, 0) + share
        allocated += share
    saved_by_kind[best_kind] = saved_by_kind.get(best_kind, 0) + (net_delta - allocated)


def _dist_soft_lint(working: str, game_dir_p: Path, output_dir: str,
                    sdk: Optional[str], p: Progress, report) -> dict:
    """成品模式智能软 lint：仅在存在可用 SDK 且主版本匹配时执行，永不阻断交付。"""
    local_sdk = packager.find_sdk(sdk)
    if not local_sdk:
        return {"ran": False, "ok": False, "summary": "未找到 Ren'Py SDK，跳过软验证", "suspects": []}
    sv_file = game_dir_p / "script_version.txt"
    if sv_file.is_file():
        try:
            sv_tuple = tuple(int(x) for x in ast.literal_eval(
                sv_file.read_text(encoding="utf-8", errors="ignore").strip()))
        except Exception:
            sv_tuple = ()
        sdk_ver = packager.parse_sdk_version(packager.sdk_version(local_sdk))
        if sv_tuple and sdk_ver and sv_tuple[0] != sdk_ver[0]:
            msg = (f"本机 SDK 主版本（Ren'Py {sdk_ver[0]}）与成品版本"
                   f"（Ren'Py {sv_tuple[0]}）不一致，已跳过成品 lint，避免跨版本误报。")
            report.warnings.append(msg)
            return {"ran": False, "ok": False, "summary": msg, "suspects": []}
    p.emit("verify", "正在用官方 lint 复核成品脚本……", code="lint_start")
    validation = verifier.lint_project(local_sdk, working)
    try:
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        (Path(output_dir) / "validation.txt").write_text(
            validation.get("output", ""), encoding="utf-8")
    except OSError:
        pass
    p.emit("verify", f"lint 结果：{validation['summary']}",
           code="lint_result",
           params={"ok": validation["ok"], "summary": validation["summary"]})
    if not validation["ok"]:
        report.warnings.append(
            f"成品软 lint 发现异常提示：{validation['summary']}。"
            f"完整输出见 {Path(output_dir) / 'validation.txt'}，请启动游戏实测确认。")
    return {k: validation.get(k) for k in ("ran", "ok", "summary", "suspects")}


_SIZE_PART_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|KiB|MiB|GiB)\s*->\s*"
    r"(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|KiB|MiB|GiB)",
    re.I,
)
_UNIT_MULT = {
    "B": 1, "KB": 1024, "KIB": 1024,
    "MB": 1024 ** 2, "MIB": 1024 ** 2,
    "GB": 1024 ** 3, "GIB": 1024 ** 3,
}


def _write_html_report_safe(
    title: str, total_before: int, saved: int,
    records: list[ChangeRecord], out_dir: Path, report, *,
    saved_by_kind: Optional[dict[str, int]] = None,
    validation: Optional[dict] = None,
    preset: str = "",
    mode: str = "",
) -> Optional[str]:
    """写出离线单文件 HTML 差异报告；写失败只记 warning，不阻断任务。"""
    top_changes = []
    for r in records:
        m = _SIZE_PART_RE.search(r.detail or "")
        if not m:
            continue
        old_b = int(float(m.group(1)) * _UNIT_MULT.get(m.group(2).upper(), 1))
        new_b = int(float(m.group(3)) * _UNIT_MULT.get(m.group(4).upper(), 1))
        if old_b > new_b:
            top_changes.append({
                "src": r.src, "action": r.action,
                "old_size": old_b, "new_size": new_b,
            })
    top_changes.sort(key=lambda x: x["old_size"] - x["new_size"], reverse=True)
    new_total = max(0, int(total_before) - max(0, int(saved)))
    try:
        return report_html.generate_html_report(
            {"title": title, "old_bytes": int(total_before),
             "new_bytes": new_total, "top_changes": top_changes[:30],
             "saved_by_kind": saved_by_kind or {},
             "lint": validation,
             "warnings": getattr(report, "warnings", []),
             "preset": preset, "mode": mode},
            out_dir / "report.html",
        )
    except Exception as exc:
        report.warnings.append(f"生成离线 HTML 报告失败（不影响产物交付）：{exc}")
        return None


def _worker_count(n_jobs: int, override: Optional[int] = None) -> int:
    """并行度决策（用户拍板放开多核）。

    小批量串行即可；否则用满可用核心（留 2 个给系统），
    上限 16 防超多核机器 IO 踩踏。旧版写死最高 6 路，
    28 核机器上大部分核心在睡觉。
    """
    if override is not None and int(override) > 0:
        return max(1, min(16, int(override)))
    if n_jobs < 4:
        return 1
    return max(2, min(16, (os.cpu_count() or 4) - 2))


def _safe_job(kind: str, item: tuple) -> tuple:
    """job 级异常兜底（第二波修复）：优化器内部异常以前被 _run_jobs 吞掉
    且不计账，失败数虚低；这里按所属类型归因计 failed。
    记账以返回 dict 的 failed/skipped 字段为准。
    """
    label, fn = item

    def wrapped():
        try:
            return fn()
        except procutil.TaskCancelled:
            # issue #39：取消不是失败——已取消的任务被拦下/终止属于预期，
            # 交给 _run_jobs 按取消收尾，不能计成“文件处理失败”。
            raise
        except Exception as e:
            return {"records": [], "saved": 0, "rename": None, "remap": None,
                    "rpa": None, "warn": None, "failed": kind,
                    "skipped": None, "exception": str(e)}
    return label, wrapped


def _run_jobs(p: Progress, stage: str, jobs: list,
              cancel: "Optional[Callable[[], bool]]" = None,
              workers_override: Optional[int] = None) -> list:
    """并行执行一批独立优化任务（BACKLOG B4）。

    jobs: [(标签, 无参callable)]，callable 自己负责 try/except 并返回 dict 或 None。
    小批量退化为串行；进度按完成数 + 累计节省字节汇报（F6）；
    取消时不再等待未开始的任务（F4），短超时轮询保证取消秒级生效（第二波修复）。
    """
    if not jobs:
        return []
    # 不经过 Web 的直接调用方也要有独立令牌：否则两个并发流水线的
    # scope 都是 None，取消其中一个仍会按“全杀”误伤另一个。
    if procutil.current_scope() is None:
        with procutil.task_scope():
            if workers_override is None:
                return _run_jobs(p, stage, jobs, cancel)
            return _run_jobs(p, stage, jobs, cancel,
                             workers_override=workers_override)
    workers = _worker_count(len(jobs), override=workers_override)
    results: list = []
    state = {"done": 0, "saved": 0}
    lock = threading.Lock()

    def _harvest(fut, report: bool = True, lenient: bool = False):
        """把一个已结束的 future 并进 results（异常按失败兜底计账）。

        report=False 用于取消收尾：任务已停，再报“处理中 n/m”只会让
        用户以为还在跑，但成果仍要一条不落地收进 partial_results。
        lenient=True 同用于取消收尾：被取消拦下的任务没有成果可收，
        跳过即可——收尾阶段绝不能再往外抛异常（issue #39）。
        """
        with lock:
            state["done"] += 1
            if report and (state["done"] % 5 == 0
                           or state["done"] == len(futures)):
                p.emit(stage, f"处理中 {state['done']}/{len(futures)}"
                              f" · 累计已省 {_fmt(state['saved'])}",
                       code="optimize_progress",
                       params={"done": state["done"],
                               "total": len(futures),
                               "saved": _fmt(state["saved"])})
        try:
            r = fut.result()
        except procutil.TaskCancelled as e:
            # issue #39：取消导致的终止不算失败、也不算成果——任务自己
            # 决定“别再加新活”了，整批按取消收尾；收尾阶段遇到同类
            # 情况直接跳过，绝不能在收尾中途再抛一次。
            if lenient:
                return
            p.emit(stage, f"任务因取消提前结束：{e}",
                   code="job_cancelled", params={"error": str(e)})
            raise
        except Exception as e:
            # 审核修复（中-2）：吞异常可以，但至少要留条日志；
            # 第二波修复：异常也计入失败（此前丢弃导致失败数虚低），
            # 归因由 _safe_job 包装层完成，这里是最后兜底。
            p.emit(stage, f"任务执行异常，已跳过：{e}",
                   code="job_error", params={"error": str(e)})
            # 收口修复：兜底归因用字符串 "internal"——旧版写布尔
            # True，在成品模式 isinstance(fk, str) 过滤下不计数，
            # 失败数虚低。
            r = {"records": [], "saved": 0, "rename": None,
                 "remap": None, "rpa": None, "warn": None,
                 "skipped": None, "failed": "internal"}
        if r:
            with lock:
                state["saved"] += r.get("saved", 0)
            results.append(r)

    def _collect_all():
        """取消收尾：撤掉没开始的、杀掉在跑的、等池子收干净，再全量收集。

        issue #39：旧版只对“取消瞬间已经完成”的 future 拍一次快照就抛
        异常，还在跑的纯 Python 优化器之后照样写完落盘——产物有、
        partial_results 与 changelog 却没有，两边对不上。现在改成：
        1) kill_children 先落下取消标记并杀掉此刻在跑的子进程，
           之后才轮到启动的 worker 会在 run_quiet 里被直接拒绝；
        2) shutdown(wait=True, cancel_futures=True) 撤掉未开始的、
           等已开始的退出——被撤掉的不落盘，已落盘的成果留在 future 里；
        3) 最后把所有真正跑完的 future 收进来，partial_results 才完整。
        本函数跑在调度线程里、不在池内，等池子退出不会自锁。
        """
        # 审核修复（中-3）：杀掉正在跑的外部程序（ffmpeg 等），
        # 否则线程池退出要等它们自然跑完，取消形同虚设。
        # 2026-11-27：只杀本任务名下的进程，别误伤并发只读分析的 ffprobe。
        procutil.kill_children(scope=procutil.current_scope())
        ex.shutdown(wait=True, cancel_futures=True)
        for fut in futures:
            if fut.cancelled() or not fut.done():
                continue
            if fut in harvested:
                continue
            harvested.add(fut)
            _harvest(fut, report=False, lenient=True)

    # 已并入 results 的 future（防重复记账）
    harvested: set = set()
    completed_q: queue.SimpleQueue = queue.SimpleQueue()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        # 每个 worker 复制一份当前 context，任务令牌才能跟着进入子线程，
        # 取消时按令牌筛选自己启动的外部进程（2026-11-27 交叉审计）。
        futures = []
        for _label, fn in jobs:
            fut = ex.submit(contextvars.copy_context().run, fn)
            fut.add_done_callback(completed_q.put)
            futures.append(fut)
        remaining = len(futures)
        try:
            # 第二波修复 + 2026-12-29 O(N) 调度：
            # 用 SimpleQueue + done_callback 替代 wait(pending, FIRST_COMPLETED)，
            # 既保留 0.5s 短超时取消检查，又避免万级任务下每完成 1 个遍历整个 pending 集合。
            while remaining > 0:
                if cancel and cancel():
                    _collect_all()
                    raise PipelineCancelled(results)
                try:
                    fut = completed_q.get(timeout=0.5)
                except queue.Empty:
                    continue
                remaining -= 1
                if fut not in harvested:
                    harvested.add(fut)
                    _harvest(fut)
                while remaining > 0:
                    if cancel and cancel():
                        _collect_all()
                        raise PipelineCancelled(results)
                    try:
                        fut = completed_q.get_nowait()
                    except queue.Empty:
                        break
                    remaining -= 1
                    if fut not in harvested:
                        harvested.add(fut)
                        _harvest(fut)
        except (PipelineCancelled, procutil.TaskCancelled) as e:
            # 取消收尾（issue #39）：无论信号来自轮询、某个 job 内部的
            # run_quiet 拦截，还是优化器落盘前的检查点，都按同一口径
            # 把已完成成果收全。已收过的 future 不会重复记账，
            # _collect_all 可以安全地重复调用。
            _collect_all()
            if isinstance(e, PipelineCancelled) and e.partial_results:
                raise PipelineCancelled(e.partial_results) from None
            raise PipelineCancelled(results) from None
    return results


# ===========================================================================
# 模式 A：工程优化
# ===========================================================================

def _font_slim_plan(rel: str, build_chars: set, buckets: dict,
                    tag_buckets: dict, scope_langs,
                    ref_index, cs,
                    tainted_keys: set | None = None) -> tuple[set, str]:
    """单字体瘦身计划：(字符集, 模式)。三档精度，拿不准就保守。

    瘦身永远按“多语言大包”口径（build_chars = 全语言合集），
    语言级的精确靠逐字体定向实现。
    红线：引用的静态坐标只是服务范围的必要证据而非充分证据，
    任何拿不准都必须回退全量，绝不剃掉可能显示的字。

    precise     —— 所有引用都落在闭合的 {font=…} 行内标签里、归属到了字符、
                   且标签体不含 [插值]：只留实际显示过的字 + 保底集；
    lang_scoped —— 字体引用只出现在部分语言的翻译目录里（tl 外零引用）：
                   收窄到这些语言 + 主剧本桶（未翻译字符串仍会以该字体
                   渲染原文，主剧本字符绝不能丢）；
    global      —— 拿不准（主对话字体/混合引用/归属不可知）：
                   保留全语言字符集。
    """
    base_text = {c for c in cs.base_text()}
    tagged, total = ref_index.refs_in_font_tags(rel)
    if total > 0 and tagged == total:
        merged_map: dict[str, set[str]] = {}
        for lang_map in tag_buckets.values():
            for key, got in lang_map.items():
                merged_map.setdefault(key, set()).update(got)
        attributed = charset.tag_chars_for_font(rel, merged_map)
        # 有任一标签体带插值的字体不进精确档：插值处运行时显示什么无法静态预知，
        # 只留字面字符必出方框（聊天系统/动态称号类游戏常见）。
        tainted = bool(tainted_keys) and charset.font_keys_match(rel, tainted_keys)
        if attributed and not tainted:
            return attributed | base_text, "precise"
    if scope_langs is not None and charset.BASE_BUCKET not in scope_langs:
        # 语言定向仅对“只被部分语言翻译引用、tl 外零引用”的字体生效；
        # 含 base 引用（主剧本/菜单/样式定义）的字体可能服务任何语言，禁止收窄。
        # 即便收窄，也永远并入主剧本桶：翻译不完整时未翻译串仍用该字体渲染原文。
        scoped = set(base_text) | set(buckets.get(charset.BASE_BUCKET, set()))
        for l in scope_langs:
            scoped |= buckets.get(l, set())
        if scoped < build_chars:
            return scoped, "lang_scoped"
    return build_chars, "global"


def _font_subset_enabled(options, preset) -> bool:
    """字体瘦身总开关：界面/配置关闭、档位关闭或 --no-font-subset 都不做。"""
    return bool(options.do_fonts and preset.font_subset
                and not getattr(options, "no_font_subset", False))


def _append_font_audit_warnings(report) -> None:
    """瘦身后统一核对字形数：PUA/图标码位被删或保留字形骤减都明确告警。"""
    for rel in sorted(report.font_glyph_audit):
        entry = report.font_glyph_audit[rel]
        if entry.get("reason") == "subset":
            report.warnings.extend(font_guard.subset_result_warnings(rel, entry))


def _assess_font_asset(a, *, rel: str, game_rel: str, excluded: bool,
                       ref_index, chars: set[str], font_subset_on: bool,
                       options, report,
                       warn_below_threshold: bool = True) -> tuple[str, str, dict | None]:
    """统一评估字体是否应排除/保护/跳过瘦身，并同步写入 report 审计字段。

    返回 (status, reason, profile)，status 取值：
    - "excluded": renpyslim.toml 显式排除
    - "icon":     图标/符号字体，默认保护保留原样
    - "disabled": 字体瘦身开关关闭（--no-font-subset 或档位关闭）
    - "small":    低于 256 KB 阈值，跳过瘦身
    - "subset":   正常文本字体，继续走后续瘦身计划
    """
    if excluded:
        prof = font_guard.profile_path(a.path)
        report.font_slim_modes[rel] = "excluded"
        report.font_glyph_audit[rel] = font_guard.audit_entry(
            "excluded", "project_exclude", prof, prof)
        return "excluded", "project_exclude", prof

    # 图标/符号字体保护：cmap 画像（PUA/兼容表意符/符号占比）+
    # displayable 的 font 属性引用且几乎不覆盖游戏文本。宁可少瘦一个，
    # 也不能把图标码位剃掉导致按钮空白（青芽季遇 tabler-icons 事故）。
    is_icon, icon_reason, prof = font_guard.classify_font(
        a.path, rel=game_rel, ref_index=ref_index, scanned_chars=chars)
    if is_icon:
        report.font_slim_modes[rel] = "preserved"
        report.font_glyph_audit[rel] = font_guard.audit_entry(
            "preserved", icon_reason, prof, prof)
        if font_subset_on and (warn_below_threshold or a.size >= 256 * 1024):
            report.warnings.append(
                font_guard.preserve_warning(rel, icon_reason, prof))
        return "icon", icon_reason, prof

    if not font_subset_on:
        reason = ("no_font_subset" if getattr(options, "no_font_subset", False)
                  else "fonts_disabled")
        report.font_slim_modes[rel] = "preserved"
        report.font_glyph_audit[rel] = font_guard.audit_entry(
            "preserved", reason, prof, prof)
        return "disabled", reason, prof

    if a.size < 256 * 1024:
        report.font_glyph_audit[rel] = font_guard.audit_entry(
            "skipped", "below_size_threshold", prof, prof)
        return "small", "below_size_threshold", prof

    return "subset", "", prof


def _av1_enabled_warning(source: str | None) -> str:
    """启用 AV1 时的提示：写清这次是按什么判定引擎版本的（issue #42）。"""
    basis = f"（依据：{source}）" if source else ""
    return ("已启用 AV1 视频编码（实验性）：官方支持且体积更小，"
            "但只有 Ren'Py 8.0 及以上构建的游戏能播放，老引擎会放不出来。"
            f"{basis}发布前请确认目标引擎就是 8.0 及以上。")


def run_project(project_dir: str, options: OptimizeOptions,
                work_root: str, output_dir: str,
                progress: Progress | None = None,
                cancel: Callable[[], bool] | None = None,
                sdk: str | None = None) -> dict:
    """优化一个 Ren'Py 工程。返回汇总 dict（含报告路径）。"""
    p = progress or Progress()
    records: list[ChangeRecord] = []
    preset = options.preset_obj()

    _find_game_dir(project_dir)  # 先验证，避免白复制
    project_cfg = _load_rules(project_dir, options)

    # --- 第 1 步：工作副本 / 直接改原件（C 选项） ---
    if options.in_place:
        p.emit("backup", "直接修改原工程模式：正在生成强制备份压缩包……",
               code="backup_start")
        zip_path = str(Path(project_dir).parent /
                       f"{Path(project_dir).name}-备份-{time.strftime('%Y%m%d-%H%M%S')}.zip")
        backup.make_backup_zip(project_dir, zip_path)
        records.append(ChangeRecord(action="backup", src=project_dir, dst=zip_path,
                                    detail="直接修改原工程前的强制完整备份"))
        working = project_dir
        p.emit("backup", f"备份完成：{zip_path}",
               code="backup_done", params={"path": zip_path})
    else:
        p.emit("copy", "正在复制工程到工作副本（原件保持不动）……",
               code="copy_start")
        working = backup.make_working_copy(project_dir, work_root)
        records.append(ChangeRecord(action="copy", src=project_dir, dst=working,
                                    detail="在副本上操作，原件未改动"))
        p.emit("copy", f"工作副本就绪：{working}",
               code="copy_done", params={"path": working})

    game_dir = str(_find_game_dir(working))
    # AV1 引擎门控（issue #42）：工程模式多半还没有 script_version.txt
    # （它通常在打包后生成），没有该文件时按本机 SDK 版本兜底；两者都拿
    # 不到就停用——放行等于赌玩家那边的引擎，产出的 AV1 可能根本放不出来。
    # 判定与成品模式共用 packager.av1_decision，两条线口径必须一致，
    # 不准各写一份 if。
    use_av1, av1_source = packager.av1_decision(options, game_dir, sdk)
    want_any_opus = (getattr(options, "audio_codec", "vorbis") == "opus"
                     or any(r.audio_codec == "opus" for r in project_cfg.rules))
    if want_any_opus:
        _opus_probe = OptimizeOptions(audio_codec="opus")
        use_opus, _opus_source = packager.opus_decision(_opus_probe, game_dir, sdk)
    else:
        use_opus = False

    # --- 第 2 步：扫描 + 分析 ---
    p.emit("analyze", "正在扫描资源文件……", code="scan_start")
    assets = scanner.scan_assets(
        game_dir, probe=True,
        progress=lambda i, t, n: p.emit(
            "scan", f"扫描资源 {i}/{t}：{n}", code="scan_progress",
            params={"i": i, "total": t, "name": n}),
        cancel=cancel)
    report = analyzer.analyze(assets, root=game_dir, mode="project")

    # --- 第 3 步：字符集（一遍扫描产出全部多语言字表，供字体定向瘦身共用） ---
    buckets, tag_buckets, tainted_keys, dyn_files = charset.scan_charset_tables(
        game_dir)
    chars, charset_warnings = charset.merge_charset(
        buckets, dyn_files, options.charset)
    report.warnings.extend(charset_warnings)
    report.charset_size = len(chars)
    report.languages = charset.detect_languages(game_dir)
    charlist_path = font_tool.write_charlist(
        chars, str(Path(output_dir) / "charlist.txt"))
    p.emit("analyze", f"扫描到 {len(assets)} 个资源文件，实际使用字符 {len(chars)} 个",
           code="scan_done",
           params={"files": len(assets), "chars": len(chars)})

    # --- 第 4 步：优化 ---
    ref_index = RefIndex(game_dir, (a.rel for a in assets))
    protected_textures, auto_img_pats, auto_aud_pats = _apply_ast_protections(
        game_dir, options, report)
    rename_map: dict[str, str] = {}
    saved = 0
    saved_by_kind = {"image": 0, "audio": 0, "video": 0, "font": 0, "other": 0}
    # 取消/异常出口的落清单视图（见 _ChangelogFlush）：一次运行只用一个，
    # 保证"saved 快照 + 本批已吸收收益"不会在多个出口被重复写。
    flush_view = _ChangelogFlush(output_dir, records, lambda: saved)
    min_bytes = preset.min_size_kb * 1024

    # --- 附加检测（只报告，不动手）：废资源 / 重复文件 / 缺字 ---
    unused = cleanup.find_unused_assets(assets, ref_index)
    if unused:
        report.warnings.append(
            f"发现 {len(unused)} 个完全找不到引用的音频/视频/字体（见结果 unused 字段）。"
            "默认不处理；勾选「隔离无用资源」后也只是移入隔离文件夹，不会删除。"
            "图片不参与此项检测：Ren'Py 会按文件名自动加载图片，查不到引用不等于没用。")
    duplicates = cleanup.find_duplicates(assets)
    if duplicates:
        total_waste = sum(d["size"] * (len(d["files"]) - 1) for d in duplicates)
        report.warnings.append(
            f"发现 {len(duplicates)} 组内容完全相同的重复文件，多余副本共占 "
            f"{_fmt(total_waste)}（见结果 duplicates 字段）。请自行确认后手动处理。")

    todo_images = [a for a in assets if a.kind == AssetKind.IMAGE
                   and not project_cfg.is_excluded(a.rel)]
    todo_audio = [a for a in assets if a.kind == AssetKind.AUDIO
                  and not project_cfg.is_excluded(a.rel)]
    todo_videos = [a for a in assets if a.kind == AssetKind.VIDEO
                   and not project_cfg.is_excluded(a.rel)]
    all_fonts = [a for a in assets if a.kind == AssetKind.FONT
                 and a.ext in (".ttf", ".otf")]
    todo_fonts = [a for a in all_fonts if not project_cfg.is_excluded(a.rel)]
    font_subset_on = _font_subset_enabled(options, preset)
    if getattr(options, "no_font_subset", False) and todo_fonts:
        report.warnings.append(
            "已按 --no-font-subset 跳过全部字体瘦身，字体文件保持原样。")
    # 字体使用处数统计（只报告不动手）：少用字体点名，供用户知情，
    # 其中的语言归属字段是“语言定向瘦身”的依据。
    report.font_usage, usage_warns = cleanup.font_usage_report(
        ref_index, todo_fonts)
    report.warnings.extend(usage_warns)
    # 标签归属与插值污染已随第 3 步的一遍扫描产出（不再重复扫）。
    # 逐字体预先定好瘦身计划（三档：精确/语言定向/全量兜底），
    # 缺字对账与实际瘦身共用同一计划，保证两处口径一致。
    font_plans: dict[str, tuple] = {}
    font_profiles: dict[str, dict] = {}
    icon_font_reasons: dict[str, str] = {}
    for a in all_fonts:
        status, reason, prof = _assess_font_asset(
            a, rel=a.rel, game_rel=a.rel,
            excluded=project_cfg.is_excluded(a.rel),
            ref_index=ref_index, chars=chars,
            font_subset_on=font_subset_on, options=options, report=report,
            warn_below_threshold=True)
        if prof:
            font_profiles[a.rel] = prof
        if status == "excluded":
            continue
        if status == "icon":
            icon_font_reasons[a.rel] = reason
            font_plans[a.rel] = (chars, "preserved")
            continue
        scope = report.font_usage.get(a.rel, {}).get("langs")
        scope_set = set(scope) if scope is not None else None
        plan = _font_slim_plan(
            a.rel, chars, buckets, tag_buckets, scope_set,
            ref_index, options.charset, tainted_keys)
        # rpy/rpyc 不一致防护：编译脚本里另有引用时，精确档与语言定向档
        # 同样证据不足（一个遗留编译样式引用就能让字体渲染所有语言），降级全量
        if plan[1] in ("precise", "lang_scoped") and \
                cleanup.compiled_font_ref_mismatch(game_dir, a.rel):
            plan = (chars, "global")
        font_plans[a.rel] = plan

    # 缺字对账：按每个字体“实际生效的字符集”查（而非整个发行字符集），
    # 压掉“交叉用字体的游戏里字体缺无关语言字”的假警报；图标/符号字体
    # 的用途是图标码位，拿正文/标点去对账只会给出误导性的“缺字”警告，跳过。
    missing_glyphs: dict[str, list[str]] = {}
    for a in todo_fonts:
        if a.rel in icon_font_reasons:
            continue
        slim_chars, _mode = font_plans[a.rel]
        miss = charset.find_missing_glyphs(a.path, slim_chars)
        if miss:
            missing_glyphs[a.rel] = miss
            report.warnings.append(
                f"{a.rel}：脚本用到了 {len(miss)} 个该字体里没有的字，"
                f"如「{''.join(miss[:12])}」等——这些字会显示方框（除非配置了回退字体），"
                "与瘦身无关，瘦身前就存在。")
    # 失败计数（BACKLOG B3：报告口径诚实化）；第二波：skipped 单独分桶，
    # “压完没变小/格式不支持”不再混入失败（旧版一律记 failed 导致失败数虚高）
    failed = {"image": 0, "audio": 0, "video": 0, "font": 0}
    skipped = {"image": 0, "audio": 0, "video": 0, "font": 0}

    def _img_job(a):
        def job():
            out = {"records": [], "saved": 0, "rename": None, "warn": None,
                   "failed": False, "skipped": False}
            img_q, img_max_dim = _resolve_image_params(
                a.rel, options, preset, project_cfg)
            norm_rel = a.rel.replace("\\", "/")
            is_protected = (norm_rel in protected_textures
                            or _matches_any(norm_rel, auto_img_pats))
            if img_max_dim and not is_protected:
                _downscale_step(a, a.rel, out, img_max_dim, img_q)
            if a.size < min_bytes:
                return out
            current_size = a.size - out["saved"]
            # 同一张图在不同分支（quant -> webp -> same）间复用一次 SHA-256，避免重复读盘
            _hash_done = False
            _cached_h: Optional[str] = None

            def _img_hash() -> Optional[str]:
                nonlocal _hash_done, _cached_h
                if not _hash_done:
                    _cached_h = cache.hash_for_cache(a.path) if options.use_cache else None
                    _hash_done = True
                return _cached_h

            # 实验性深度压缩（有损量化）：成功即收工，失败落到常规路径
            if options.png_quant and a.ext == ".png" and a.size >= 64 * 1024 and not is_protected:
                h = _img_hash()
                hit = cache.lookup_hash(h, "img|quant256") if h else None
                if hit and cache.apply_cached(hit, a.path):
                    new = Path(a.path).stat().st_size
                    out["saved"] += current_size - new
                    out["records"].append(ChangeRecord(
                        action="quantize", src=a.rel,
                        detail=f"{_fmt(current_size)} -> {_fmt(new)}（量化·缓存命中）"))
                    return out
                res = quantize_png(a.path, a.path)
                if res:
                    if h:
                        cache.store_hash(h, "img|quant256", a.path)
                    out["saved"] += res["old_size"] - res["new_size"]
                    out["records"].append(ChangeRecord(
                        action="quantize", src=a.rel,
                        detail=f"{_fmt(res['old_size'])} -> {_fmt(res['new_size'])}（有损量化）"))
                    return out
            want_webp = (preset.png_to_webp and options.convert_png_webp
                         and a.ext in (".png", ".jpg", ".jpeg"))
            # 审核修复：转换目标与另一资源撞名时降级原地压缩（防互覆）
            if want_webp and str(Path(a.rel).with_suffix(".webp")).replace("\\", "/") in clash_webp:
                want_webp = False
                out["warn"] = (f"{a.rel}：换格式后与另一资源同名，"
                               "已降级为原地压缩，避免互覆。")
            if want_webp and is_protected:
                # Live2D/Spine 图集或 imagebutton auto 模板：按原文件名加载，改名即崩
                want_webp = False
            if want_webp:
                if ref_index.find(a.rel):
                    new_rel = str(Path(a.rel).with_suffix(".webp")).replace("\\", "/")
                    new_path = str(Path(game_dir) / new_rel)
                    if Path(new_path).exists():
                        # 审核修复（高-3）：转换目标已被现存资源占用（撞名
                        # 预检有盲区），绝不覆写，降级原地压缩
                        out["warn"] = (f"{a.rel}：换格式目标 {new_rel} 已存在，"
                                       "为避免覆盖已降级为原地压缩。")
                    else:
                        h = _img_hash()
                        key = f"img|q{img_q}|webp"
                        hit = cache.lookup_hash(h, key) if h else None
                        if hit and cache.apply_cached(hit, new_path):
                            Path(a.path).unlink()
                            new_sz = Path(new_path).stat().st_size
                            out["rename"] = (a.rel, new_rel)
                            out["saved"] += current_size - new_sz
                            out["records"].append(ChangeRecord(
                                action="convert", src=a.rel, dst=new_rel,
                                detail=f"{_fmt(current_size)} -> {_fmt(new_sz)}（缓存命中）"))
                            return out
                        res = optimize_image(a.path, new_path, img_q,
                                             convert_webp=True)
                        # 记账以 status 为准；非 ok（skipped/failed）落到下方原地压缩
                        if res["status"] == "ok":
                            Path(a.path).unlink()
                            if h:
                                cache.store_hash(h, key, new_path)
                            out["rename"] = (a.rel, new_rel)
                            out["saved"] += res["old_size"] - res["new_size"]
                            out["records"].append(ChangeRecord(
                                action="convert", src=a.rel, dst=new_rel,
                                detail=f"{_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"))
                            return out
                else:
                    out["warn"] = (f"{a.rel}：脚本里找不到字面引用（可能是目录自动加载"
                                   "或变量拼接），为安全起见只原地压缩、不转 WebP。")
            if out["records"]:
                return out  # 已按当前画质重编码并缩放，无需再做同名有损压缩。
            # 常规/兜底：原地压缩
            h = _img_hash()
            key = f"img|q{img_q}|same"
            hit = cache.lookup_hash(h, key) if h else None
            if hit and cache.apply_cached(hit, a.path):
                new_sz = Path(a.path).stat().st_size
                if new_sz < current_size:
                    out["saved"] += current_size - new_sz
                    out["records"].append(ChangeRecord(
                        action="compress", src=a.rel,
                        detail=f"原地压缩（缓存命中）{_fmt(current_size)} -> {_fmt(new_sz)}"))
                return out
            res = optimize_image(a.path, a.path, img_q)
            if res["status"] == "ok":
                if h:
                    cache.store_hash(h, key, a.path)
                # 审核修复（中-10）：登记产物自映射，防 in_place 反复
                # 运行时有损重编码代际累积
                if options.use_cache:
                    cache.store_self(a.path, key)
                out["saved"] += res["old_size"] - res["new_size"]
                out["records"].append(ChangeRecord(action="compress", src=a.rel,
                                                   detail="原地无损/低损压缩"))
            elif res["status"] == "skipped":
                out["skipped"] = True
            else:
                out["failed"] = True
            return out
        return a.rel, job

    def _aud_job(a):
        def job():
            out = {"records": [], "saved": 0, "rename": None, "warn": None,
                   "failed": False, "skipped": False}
            codec, target_br, channels = _resolve_audio_params(
                a.rel, options, preset, project_cfg, use_opus)
            voice_mode = (codec == "opus" and is_voice_path(a.rel))
            target_ext = ".opus" if codec == "opus" else ".ogg"
            convert_exts = (".wav", ".mp3", ".flac", ".m4a")
            if target_ext == ".opus":
                convert_exts = (*convert_exts, ".ogg")
            clash_set = clash_opus if target_ext == ".opus" else clash_ogg
            aud_protected = _matches_any(a.rel, auto_aud_pats)

            if a.ext in convert_exts and not aud_protected:
                new_rel = str(Path(a.rel).with_suffix(target_ext)).replace("\\", "/")
                if new_rel in clash_set:
                    out["warn"] = (f"{a.rel}：换格式后与另一资源同名，"
                                   "已跳过格式转换，保留原样。")
                elif ref_index.find(a.rel):
                    new_path = str(Path(game_dir) / new_rel)
                    if Path(new_path).exists():
                        # 审核修复（高-3）：目标已存在（如 wav 源与 ogg 发布版
                        # 并存），绝不覆写，保留原样
                        out["warn"] = (f"{a.rel}：换格式目标 {new_rel} 已存在，"
                                       "为避免覆盖已跳过格式转换。")
                        return out
                    h = cache.hash_for_cache(a.path) if options.use_cache else None
                    key = f"aud|{codec}|{target_br}|ch{channels}|v{int(voice_mode)}|to-{target_ext[1:]}"
                    hit = cache.lookup_hash(h, key) if h else None
                    if hit and cache.apply_cached(hit, new_path):
                        Path(a.path).unlink()
                        new_sz = Path(new_path).stat().st_size
                        out["rename"] = (a.rel, new_rel)
                        out["saved"] = a.size - new_sz
                        out["records"].append(ChangeRecord(
                            action="convert", src=a.rel, dst=new_rel,
                            detail=f"{_fmt(a.size)} -> {_fmt(new_sz)}（缓存命中）"))
                        return out
                    res = convert_audio(a.path, new_path, target_br,
                                        channels=channels,
                                        **({"voice_mode": True} if voice_mode else {}))
                    if res["status"] == "ok":
                        Path(a.path).unlink()
                        if h:
                            cache.store_hash(h, key, new_path)
                        out["rename"] = (a.rel, new_rel)
                        out["saved"] = res["old_size"] - res["new_size"]
                        out["records"].append(ChangeRecord(
                            action="convert", src=a.rel, dst=new_rel,
                            detail=f"{_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"))
                    elif res["status"] == "skipped":
                        out["skipped"] = True
                    else:
                        out["failed"] = True
                        out["warn"] = f"{a.rel}：{res['reason']}"
                else:
                    out["warn"] = f"{a.rel}：找不到字面引用，无法安全换格式，已跳过。"
            elif a.ext in (".ogg", ".opus", ".mp3") and (
                (a.bitrate and a.bitrate > target_br + 32) or channels == 1
            ):
                re_codec = "opus" if a.ext == ".opus" else (
                    "vorbis" if a.ext == ".ogg" else "mp3")
                re_br = (opus_bitrate_for_preset(options.preset, None, channels)
                         if a.ext == ".opus" else target_br)
                h = cache.hash_for_cache(a.path) if options.use_cache else None
                key = f"aud|{re_codec}|{re_br}|ch{channels}|v{int(voice_mode)}|re-{a.ext[1:]}"
                hit = cache.lookup_hash(h, key) if h else None
                if hit and cache.apply_cached(hit, a.path):
                    new_sz = Path(a.path).stat().st_size
                    if new_sz < a.size:
                        out["saved"] = a.size - new_sz
                        out["records"].append(ChangeRecord(
                            action="compress", src=a.rel,
                            detail=f"{a.ext[1:].upper()} 降码率（缓存命中）"))
                    return out
                res = reencode_audio(
                    a.path, a.path, re_br, channels=channels,
                    **({"voice_mode": True} if (a.ext == ".opus" and is_voice_path(a.rel)) else {}))
                if res["status"] == "ok":
                    if h:
                        cache.store_hash(h, key, a.path)
                    if options.use_cache:
                        cache.store_self(a.path, key)
                    out["saved"] = res["old_size"] - res["new_size"]
                    out["records"].append(ChangeRecord(
                        action="compress", src=a.rel,
                        detail=f"{a.ext[1:].upper()} 降码率重编码"))
                elif res["status"] == "skipped":
                    out["skipped"] = True
                else:
                    out["failed"] = True
                    out["warn"] = f"{a.rel}：{res['reason']}"
            return out
        return a.rel, job

    def _vid_job(a):
        def job():
            out = {"records": [], "saved": 0, "rename": None, "warn": None,
                   "failed": False, "skipped": False}
            h = cache.hash_for_cache(a.path) if options.use_cache else None
            key = f"vid|{options.preset}|{int(use_av1)}|{a.ext}"
            hit = cache.lookup_hash(h, key) if h else None
            if hit and cache.apply_cached(hit, a.path):
                new_sz = Path(a.path).stat().st_size
                if new_sz < a.size:
                    out["saved"] = a.size - new_sz
                    out["records"].append(ChangeRecord(
                        action="compress", src=a.rel,
                        detail=f"视频重编码（缓存命中）{_fmt(a.size)} -> {_fmt(new_sz)}"))
                return out
            try:
                res = compress_video(a.path, a.path, options.preset,
                                     use_av1=use_av1)
            except procutil.TaskCancelled:
                raise          # issue #39：取消不是“无法压缩”，别吞成警告
            except RuntimeError as e:
                out["warn"] = str(e)
                return out
            if res["status"] == "ok":
                if h:
                    cache.store_hash(h, key, a.path)
                # 审核修复（中-10）：同上，防视频反复重编码代际退化
                if options.use_cache:
                    cache.store_self(a.path, key)
                out["saved"] = res["old_size"] - res["new_size"]
                out["records"].append(ChangeRecord(
                    action="compress", src=a.rel,
                    detail=f"视频重编码 {_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"))
            elif res["status"] == "skipped":
                out["skipped"] = True
                if res.get("reason"):
                    out["warn"] = f"{a.rel}：{res['reason']}"
            else:
                out["failed"] = True
                if res.get("reason"):
                    out["warn"] = f"{a.rel}：视频压缩失败（{res['reason']}）"
            return out
        return a.rel, job

    def _aggregate(results, kind):
        """把一批结果并进总账，返回本批新增的节省字节。

        既是成功路径的记账函数，也作为 flush 视图的 aggregate——
        取消/异常时由视图用它把本批已完成成果补记进来（issue #39），
        两条路径同一个函数，不会重复计数。
        """
        nonlocal saved
        before = saved
        for r in results:
            records.extend(r["records"])
            saved += r["saved"]
            saved_by_kind[kind] = saved_by_kind.get(kind, 0) + r["saved"]
            if r["rename"]:
                rename_map[r["rename"][0]] = r["rename"][1]
            if r["warn"]:
                report.warnings.append(r["warn"])
            # 第二波记账口径：以字段为准，skipped 不计失败、单独累计
            if r["failed"]:
                failed[kind] += 1
            if r.get("skipped"):
                skipped[kind] += 1
            if r.get("font_mode"):
                # 字体瘦身模式随记账一起进报告：取消时已完成的字体
                # 同样要说明"它是怎么被瘦的"（否则报告说没变、实际变了）
                report.font_slim_modes[r["font_rel"]] = r["font_mode"]
            if r.get("font_audit") and r.get("font_rel"):
                report.font_glyph_audit[r["font_rel"]] = r["font_audit"]
        return saved - before

    # 审核修复：换后缀转换的同名撞车预检（foo.png 与 foo.jpg 都会
    # 变 foo.webp，并行转换会互覆）；并入全部既有资产名防遮蔽现存文件
    all_proj_rels = [a.rel for a in assets]
    clash_webp = find_suffix_clashes(
        [a.rel for a in todo_images if a.ext in (".png", ".jpg", ".jpeg")],
        ".webp", existing=all_proj_rels)
    clash_ogg = find_suffix_clashes(
        [a.rel for a in todo_audio if a.ext in (".wav", ".mp3", ".flac", ".m4a")],
        ".ogg", existing=all_proj_rels)
    clash_opus = find_suffix_clashes(
        [a.rel for a in todo_audio
         if a.ext in (".wav", ".mp3", ".flac", ".m4a", ".ogg")],
        ".opus", existing=all_proj_rels)

    # 记账唯一入口：成功与取消/异常两条路径都经 flush_view.absorb()
    # 转发到 _aggregate，谁都不会漏账，也不会被并两次（issue #39）。
    flush_view.with_aggregate(_aggregate)

    def _run_batch(jobs, kind, *, workers_cap: Optional[int] = None):
        w_ov = getattr(options, "workers", None)
        if workers_cap is not None:
            w_ov = min(w_ov, workers_cap) if w_ov else workers_cap
        return _run_jobs_or_flush(
            p, "optimize", jobs, cancel, flush_view.with_kind(kind),
            workers_override=w_ov)

    if options.do_images:
        jobs = [_safe_job("image", _img_job(a)) for a in todo_images
                if (_resolve_image_params(a.rel, options, preset, project_cfg)[1]
                    or a.size >= min_bytes)
                and a.ext not in (".gif", ".bmp", ".avif")]
        _run_batch(jobs, "image")

    if options.do_audio:
        if not find_ffmpeg():
            report.warnings.append(
                "未找到 FFmpeg，音频优化已跳过。安装方法（任选其一）："
                "① 打开 PowerShell 运行 winget install Gyan.FFmpeg（推荐，装完重启工具）；"
                "② 到 https://www.ffmpeg.org/download.html 下载，把 ffmpeg.exe 放到本工具旁边的 bin 文件夹。")
        else:
            if want_any_opus and not use_opus:
                report.warnings.append(packager.OPUS_DISABLED_WARNING)
            jobs = [_safe_job("audio", _aud_job(a)) for a in todo_audio
                    if a.size >= min_bytes]
            _run_batch(jobs, "audio")

    if options.do_videos:
        if not find_ffmpeg():
            report.warnings.append("未找到 FFmpeg，视频压缩已跳过。")
        else:
            report.warnings.append(
                "视频压缩为实验性功能：同名重编码，若个别播放器出现兼容问题，"
                "请在高级选项关闭后重跑。")
            if options.experimental_av1 and not use_av1:
                report.warnings.append(packager.AV1_DISABLED_WARNING)
            elif use_av1:
                report.warnings.append(_av1_enabled_warning(av1_source))
            jobs = [_safe_job("video", _vid_job(a)) for a in todo_videos
                    if a.ext in (".mp4", ".webm", ".ogv", ".mkv")]
            from . import video_optimizer as _vo
            vid_cap = max(1, (os.cpu_count() or 4) // max(1, _vo._V_THREADS))
            _run_batch(jobs, "video", workers_cap=vid_cap)

    if font_subset_on:
        def _font_job(a):
            def job():
                out = {"records": [], "saved": 0, "rename": None, "warn": None,
                       "failed": None, "skipped": None,
                       "font_rel": a.rel, "font_mode": None}
                slim_chars, mode = font_plans.get(a.rel, (chars, "global"))
                try:
                    res = subset_font(a.path, a.path, slim_chars)
                except FontNotSmaller:
                    out["skipped"] = "font"
                    out["font_audit"] = font_guard.audit_entry(
                        mode, "not_smaller", font_profiles.get(a.rel))
                    return out
                except procutil.TaskCancelled:
                    raise      # issue #39：取消不是“瘦身失败”
                except Exception as e:
                    out["failed"] = "font"
                    out["warn"] = f"{a.rel}：字体瘦身失败，保留原文件（{e}）"
                    out["font_audit"] = font_guard.audit_entry(
                        mode, "failed", font_profiles.get(a.rel))
                    return out
                out["saved"] = res["old_size"] - res["new_size"]
                out["font_mode"] = mode
                out["font_audit"] = font_guard.subset_audit_entry(mode, res)
                mode_note = {"precise": "，精确模式（只留该字体实际显示过的字）",
                             "lang_scoped": "，语言定向（只留该字体服务的语言的字）"
                             }.get(mode, "")
                out["records"].append(ChangeRecord(
                    action="subset_font", src=a.rel,
                    detail=f"字形 {res['glyphs_before']} -> {res['glyphs_after']}，"
                           f"{_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"
                           f"{mode_note}"))
                return out
            return a.rel, job

        # 字体文件互不相干、瘦身计划又已逐字预先定好，任务只执行不决策，
        # 与图片/音频同款并行（含取消/异常落部分清单）；小于 256KB 的
        # 字体瘦身收益有限直接跳过。字体不走缓存：结果依赖字符集，
        # 命中率低、意义小。
        jobs = [_safe_job("font", _font_job(a)) for a in todo_fonts
                if a.size >= 256 * 1024
                and font_plans.get(a.rel, (chars, "global"))[1] != "preserved"]
        _run_batch(jobs, "font")

    _append_font_audit_warnings(report)

    # 第二波记账口径：failed（真错误）与 skipped（已是最优/不支持）分开；
    # “压完没变小”不再计失败，但两者都原样保留、不计节省。
    total_failed = sum(failed.values())
    if total_failed:
        report.warnings.append(
            f"{total_failed} 个文件处理失败（详见日志），已原样保留，未计入节省体积。")
    total_skipped = sum(skipped.values())
    if total_skipped:
        report.warnings.append(
            f"{total_skipped} 个文件处理后未能进一步压缩（可能已是最优或格式不适合），"
            "已原样保留，未计入节省体积。")

    # --- 第 5 步：改写脚本引用 ---
    # 审核修复（高-5）：从这里开始每一步都可能改盘（引用改写/垃圾清理/
    # 隔离/写报告），任何异常都要先把已发生的改动落清单
    try:
        # 第二波：后段每个磁盘变更步骤前都检查取消，取消时抛异常走下方
        # except 落部分清单，不再拖到下一步才发现。
        _check_cancel(cancel)
        if rename_map:
            p.emit("rewrite", f"正在改写 {len(rename_map)} 个资源的脚本引用……",
                   code="rewrite_refs", params={"n": len(rename_map)})
            records.extend(ref_index.rewrite(rename_map))

        _check_cancel(cancel)
        # --- 第 5.5 步：垃圾清理与废资源隔离 ---
        junk = {"freed_bytes": 0, "removed": []}
        if options.in_place:
            report.warnings.append(
                "直接修改原件模式下跳过了垃圾清理（为保护你的存档和缓存）。")
        else:
            p.emit("clean", "正在清理缓存、日志等可再生垃圾……",
                   code="clean_junk")
            junk = cleanup.clean_junk(working)
            if junk["removed"]:
                saved += junk["freed_bytes"]
                saved_by_kind["other"] += junk["freed_bytes"]
                records.append(ChangeRecord(
                    action="junk_clean", src=working,
                    detail=f"清理 {len(junk['removed'])} 项可再生垃圾，"
                           f"释放 {_fmt(junk['freed_bytes'])}"))

        quarantined: list[str] = []
        if options.quarantine_unused and unused:
            p.emit("clean", f"正在把 {len(unused)} 个无引用资源移入隔离区……",
                   code="quarantine", params={"n": len(unused)})
            # 审核修复：unused 的相对路径以 game/ 为基准，隔离路径也得按
            # game/ 拼——以前按工程根拼，路径对不上，隔离静默失效
            quarantined = cleanup.quarantine_files(game_dir, unused)
            for rel in quarantined:
                records.append(ChangeRecord(action="quarantine", src=rel,
                                            dst=str(Path(game_dir) / "_rtools_quarantine" / rel),
                                            detail="确认无引用，已隔离而非删除"))

        _check_cancel(cancel)
        # --- 第 5.8 步：官方 lint 自动验证（--lint-fix 时带自动修复闭环） ---
        validation = {"ran": False, "ok": False, "summary": "未执行", "suspects": []}
        lint_fix_result = None
        sdk = packager.find_sdk(sdk)
        if sdk:
            p.emit("verify", "正在用官方 lint 验证优化后的工程……",
                   code="lint_start")
            validation = verifier.lint_project(sdk, working)
            if not validation["ok"] and options.lint_fix:
                if options.in_place:
                    report.warnings.append(
                        "直接修改原件模式下跳过了 lint 自动修复：原件已被改动，无法回滚。")
                else:
                    # BACKLOG F5：只回滚本次 rename_map 登记过的资源，复跑 lint 直到干净
                    from . import lintfix
                    p.emit("verify", "lint 未通过，开始自动修复闭环……",
                           code="lint_fix_start")
                    current_names = ({a.rel for a in assets} - set(rename_map)) \
                        | set(rename_map.values())
                    lint_fix_result = lintfix.LoopResult()
                    try:
                        lintfix.run_repair_loop(
                            sdk, working, game_dir,
                            str(_find_game_dir(project_dir)),
                            rename_map, asset_names=current_names, progress=p,
                            initial_lint=validation, cancel=cancel, result=lint_fix_result)
                    finally:
                        # 复跑 lint 取消或异常时，已落盘的回滚也要进入部分清单。
                        records.extend(lint_fix_result.records)
                        saved -= lint_fix_result.reverted_saved_bytes
                        for kind, delta in lint_fix_result.reverted_by_kind.items():
                            saved_by_kind[kind] = saved_by_kind.get(kind, 0) - delta
                    validation = {"ran": True, "ok": lint_fix_result.ok,
                                  "summary": lint_fix_result.summary,
                                  "suspects": lint_fix_result.suspects,
                                  "output": lint_fix_result.output}
                    if lint_fix_result.repaired:
                        report.warnings.append(
                            f"lint 自动修复：回滚 {len(lint_fix_result.repaired)} 个资源、"
                            f"复跑 {lint_fix_result.rounds} 轮，结果：{lint_fix_result.summary}")
                    for why in lint_fix_result.skipped:
                        report.warnings.append(f"lint 自动修复跳过：{why}")
            Path(output_dir).mkdir(parents=True, exist_ok=True)
            validation_text = validation.get("output", "")
            if lint_fix_result is not None and lint_fix_result.repaired:
                validation_text += "\n\n=== lint 自动修复记录 ===\n" + "\n".join(
                    f"{r.old} -> {r.new}"
                    f"（{'撤销引用改写' if r.revert_refs else '仅补回原件'}）：{r.reason}"
                    for r in lint_fix_result.repaired)
            (Path(output_dir) / "validation.txt").write_text(
                validation_text, encoding="utf-8")
            p.emit("verify", f"lint 结果：{validation['summary']}",
                   code="lint_result",
                   params={"ok": validation["ok"],
                           "summary": validation["summary"]})
            if not validation["ok"]:
                report.warnings.append(
                    f"官方 lint 验证未完全通过：{validation['summary']}。"
                    f"完整输出见 {Path(output_dir) / 'validation.txt'}")
        else:
            report.warnings.append("未找到 Ren'Py SDK，跳过了自动 lint 验证。")

        _check_cancel(cancel)
        # --- 第 6 步：产出报告与修改清单 ---
        out = Path(output_dir)
        _write_json(out / "analysis.json", report.to_dict())
        # 与部分出口同一份口径（见 _ChangelogFlush.total_saved）。
        _write_json(out / "changelog.json",
                    {"records": [r.to_dict() for r in records],
                     "saved_bytes": flush_view.total_saved()})
        html_report_path = _write_html_report_safe(
            f"{Path(project_dir).name} 瘦身审计报告",
            report.total_size, saved, records, out, report,
            saved_by_kind=saved_by_kind, validation=validation,
            preset=options.preset, mode="project")
    except BaseException:
        # 与成功出口同一口径：saved 在落盘那一刻现取，
        # 不会把已吸收的成果写丢。
        flush_view.flush()
        raise
    p.emit("done", f"工程优化完成，共节省约 {_fmt(saved)}",
           code="project_done", params={"saved": _fmt(saved)})

    return {
        "mode": "project",
        "working_dir": working,
        "game_dir": game_dir,
        "total_before_bytes": report.total_size,
        "saved_bytes": saved,
        "saved_by_kind": saved_by_kind,
        "html_report": html_report_path,
        "report": out / "analysis.json",
        "changelog": out / "changelog.json",
        "warnings": report.warnings,
        "unused": unused,
        "quarantined": quarantined,
        "duplicates": duplicates,
        "missing_glyphs": missing_glyphs,
        "font_slim_modes": report.font_slim_modes,
        "font_glyph_audit": report.font_glyph_audit,
        "junk": junk,
        "failed": failed,
        "skipped": skipped,
        "charlist": charlist_path,
        # 审核修复（高-1）：verifier 各返回分支键集不完全一致
        # （超时/异常分支无 suspects 等），一律用 get 防 KeyError
        "validation": {k: validation.get(k) for k in ("ran", "ok", "summary", "suspects")},
        "report_dict": report.to_dict(),
    }


# ===========================================================================
# 模式 B：已打包成品瘦身
# ===========================================================================

def _with_delta(out: dict, action: str, rel: str, detail: str, saved: int) -> None:
    """记一笔优化成果（增量口径：调用方给的是「这一步省了多少」）。"""
    out["saved"] += saved
    out["records"].append(ChangeRecord(action=action, src=rel, detail=detail))


def _downscale_step(a, game_rel: str, out: dict, max_dim: int,
                    quality: int) -> None:
    """分辨率上限：只缩不放、同名写回（不改引用 ⇒ 封包内的图照样生效）。

    不提前 return：缩过的图还能再转 WebP，两刀叠加才是一张图的全部收益
    （2026-12-10 KSRE 实测：叠加后比只降采样多省约 100MB）。
    """
    try:
        dres = safe_downscale_image(a.path, int(max_dim), rel=game_rel,
                                    quality=quality, enforce_limit=True)
    except procutil.TaskCancelled:
        raise                      # issue #39：取消不是“无法压缩”
    except Exception:
        return
    if not (dres and dres.get("ok")):
        return
    _with_delta(out, "downscale", game_rel,
                f"{_fmt(dres['old_size'])} -> {_fmt(dres['new_size'])}"
                f"（{dres['old_dim'][0]}×{dres['old_dim'][1]} -> "
                f"{dres['new_dim'][0]}×{dres['new_dim'][1]}）"
                + ("（为满足分辨率上限，文件体积增加）" if dres["new_size"] > dres["old_size"] else ""),
                dres["old_size"] - dres["new_size"])
    if a.in_rpa:
        # 封包内的图：重建封包时用同名的降采样版本替换原条目
        out["rpa"] = (a.rpa_name, a.rel, a.path)


def _convert_step(a, game_rel: str, out: dict, *, preset, remap_usable: bool,
                  ref_index, clash_webp: set, game_dir, protected_textures,
                  quality: Optional[int] = None,
                  is_protected: bool = False) -> bool:
    """把一张图换成 WebP，返回 True 表示「这张图到此为止，别再压」。

    两条通道合成一条：无源码走运行时重映射（封包内也能用，重建封包时改名替换），
    有源码且查得到引用走改名 + 引用改写。以前是两段几乎逐字相同的代码，
    改一处漏一处（2026-12-10 就是这样漏掉了 rpa 内资源的目标目录）。
    """
    if not (preset.png_to_webp and a.ext in (".png", ".jpg", ".jpeg")):
        return False
    protected = (is_protected
                 or game_rel.replace("\\", "/") in protected_textures)
    if protected:
        return False
    use_remap = bool(remap_usable)
    use_rename = bool(ref_index is not None and ref_index.find(game_rel))
    if not (use_remap or use_rename):
        return False

    # 防互覆：目标已作为独立资产存在时不转（映射/改写都会打架）
    clash_key = (("game/" + game_rel) if a.in_rpa else a.rel).replace("\\", "/")
    if Path(clash_key).with_suffix(".webp").as_posix() in clash_webp:
        return False

    new_rel = str(Path(game_rel).with_suffix(".webp")).replace("\\", "/")
    new_path = str(Path(game_dir) / new_rel)
    if Path(new_path).exists():
        out["warn"] = (f"{a.rel}：换格式目标 {new_rel} 已存在，"
                       "为避免覆盖已降级为同名压缩。")
        return False

    # 封包内资源的目标目录往往在盘上没建（game/bgs/ 这种），必须先建，
    # 否则写失败且失败被静默吞掉（2026-12-10 实测：转换 0 张）
    Path(new_path).parent.mkdir(parents=True, exist_ok=True)
    img_q = quality if quality is not None else preset.image_quality
    res = optimize_image(a.path, new_path, img_q, convert_webp=True)
    if res["status"] == "skipped":
        # 转出来反而更大：记一笔给收尾告警，落回同名压缩再试一次
        out["conv_skip"] = True
        return False
    if res["status"] != "ok":
        out["failed"] = "image"
        return True

    if a.in_rpa:
        # 新文件先留在工作副本，重建封包时入包并删掉；重建失败它还在盘上，
        # 引擎照样能加载（兜底）
        out["rpa"] = (a.rpa_name, a.rel, (new_rel, new_path))
    else:
        Path(a.path).unlink()
    if use_remap:
        out["remap"] = (game_rel, new_rel)
    else:
        out["rename"] = (game_rel, new_rel)
    _with_delta(out, "convert", game_rel,
                f"{_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"
                + ("（运行时重映射）" if use_remap else "（改写引用）"),
                res["old_size"] - res["new_size"])
    return True


def _compress_step(a, out: dict, *, preset, options,
                   quality: Optional[int] = None) -> None:
    """同名压缩（带增量缓存）。基准取「这一步开始前的大小」——降采样过
    的图不能拿扫描时的原始大小当基准，否则两头一起算会重复记账。"""
    img_q = quality if quality is not None else preset.image_quality
    pre = Path(a.path).stat().st_size
    h = cache.hash_for_cache(a.path) if options.use_cache else None
    key = f"img|q{img_q}|same"
    hit = cache.lookup_hash(h, key) if h else None
    if hit and cache.apply_cached(hit, a.path):
        new_sz = Path(a.path).stat().st_size
        if new_sz < pre:
            _with_delta(out, "compress", a.rel,
                        f"{pre} B -> {new_sz} B 同名压缩（缓存命中）"
                        + (f"（{a.rpa_name}）" if a.in_rpa else ""),
                        pre - new_sz)
            if a.in_rpa:
                out["rpa"] = (a.rpa_name, a.rel, a.path)
        return
    res = optimize_image(a.path, a.path, img_q, convert_webp=False)
    if res["status"] == "ok":
        if h:
            cache.store_hash(h, key, a.path)
        # 审核修复（中-10）：登记产物自映射，防 in_place 反复运行时有损重编码
        if options.use_cache:
            cache.store_self(a.path, key)
        _with_delta(out, "compress", a.rel,
                    f"{res['old_size']} B -> {res['new_size']} B 同名压缩"
                    + (f"（{a.rpa_name}）" if a.in_rpa else ""),
                    res["old_size"] - res["new_size"])
        if a.in_rpa:
            out["rpa"] = (a.rpa_name, a.rel, a.path)
    elif res["status"] == "skipped":
        out["skipped"] = "image"
    else:
        out["failed"] = "image"

def run_dist(dist_dir: str, options: OptimizeOptions,
             work_root: str, output_dir: str,
             progress: Progress | None = None,
             cancel: Callable[[], bool] | None = None,
             sdk: str | None = None,
             *,
             _owned_working_dir: bool = False) -> dict:
    """对一个已打包的 Ren'Py 成品做安全瘦身。不改文件名、不换格式。

    _owned_working_dir=True 仅由 run_dist_smart 传入：输入来自刚解压出的
    临时目录（原始压缩包原封不动），直接就地优化，跳过整份成品的二次拷贝。
    """
    p = progress or Progress()
    records: list[ChangeRecord] = []
    preset = options.preset_obj()
    dist_p = Path(dist_dir)
    if not dist_p.is_dir():
        raise PipelineError(f"成品目录不存在：{dist_dir}")
    project_cfg = _load_rules(dist_dir, options)

    # --- 第 1 步：工作副本 ---
    if _owned_working_dir:
        working = dist_dir
    elif options.in_place:
        p.emit("backup", "直接修改原成品模式：正在生成强制备份压缩包……",
               code="backup_start")
        zip_path = str(dist_p.parent /
                       f"{dist_p.name}-备份-{time.strftime('%Y%m%d-%H%M%S')}.zip")
        backup.make_backup_zip(dist_dir, zip_path)
        records.append(ChangeRecord(action="backup", src=dist_dir, dst=zip_path,
                                    detail="直接修改原成品前的强制完整备份"))
        working = dist_dir
    else:
        p.emit("copy", "正在复制成品到工作副本（原件保持不动）……",
               code="copy_start")
        working = backup.make_working_copy(dist_dir, work_root)
        records.append(ChangeRecord(action="copy", src=dist_dir, dst=working,
                                    detail="在副本上操作，原件未改动"))
    working_p = Path(working)

    # --- 第 2 步：扫描（散落文件 + RPA 封包） ---
    p.emit("analyze", "正在扫描成品资源……", code="scan_start")
    extract_dir = working_p / "_rtools_extract"
    scan_log = lambda i, t, n: p.emit(
        "scan", f"扫描资源 {i}/{t}：{n}", code="scan_progress",
        params={"i": i, "total": t, "name": n})
    loose = scanner.scan_assets(working, probe=True, progress=scan_log,
                                cancel=cancel)
    has_any_max_dim = bool(
        getattr(options, "max_image_dim", 0)
        or any(getattr(r, "max_image_dim", None) for r in project_cfg.rules)
    )
    min_img_bytes = preset.min_size_kb * 1024

    def _rpa_should_extract(rel_name: str, kind: AssetKind, sz: int) -> bool:
        """只把本轮确实需要处理的封包条目解出到磁盘，跳过未启用类别（如 GB 级视频）。"""
        ext = Path(rel_name).suffix.lower()
        if kind == AssetKind.VIDEO:
            return bool(options.do_videos and ext in (".mp4", ".webm", ".ogv", ".mkv"))
        if kind == AssetKind.FONT:
            return bool(not options.no_font_subset and ext in (".ttf", ".otf")
                        and sz >= 256 * 1024)
        if kind == AssetKind.IMAGE:
            if not options.do_images or ext in (".gif", ".bmp", ".avif"):
                return False
            if sz < min_img_bytes and not has_any_max_dim:
                return False
            return True
        if kind == AssetKind.AUDIO:
            return bool(options.do_audio)
        return False

    # extract_scripts=True（审核修复）：一并解出封包内脚本，供字符集
    # 提取扫描，否则标准成品（无源码、脚本封 rpa）字体会被剃成保底集
    packed_root_names: set[str] = set()
    packed = scanner.scan_rpa_assets(working, str(extract_dir), probe=True,
                                     progress=scan_log, cancel=cancel,
                                     extract_scripts=True,
                                     extract_filter=_rpa_should_extract,
                                     root_names=packed_root_names if options.experimental_remap else None)
    all_assets = loose + packed
    report = analyzer.analyze(all_assets, root=working, mode="dist")

    # --- 第 3 步：字符集（成品模式：原始字节扫描法） ---
    chars, warnings = charset.extract_charset_dist(working, options.charset)
    report.warnings.extend(warnings)
    report.charset_size = len(chars)
    report.languages = charset.detect_languages(working)
    p.emit("analyze", f"扫描到 {len(loose)} 个散落资源、{len(packed)} 个封包内资源，"
                      f"实际使用字符 {len(chars)} 个",
           code="dist_scan",
           params={"loose": len(loose), "packed": len(packed),
                   "chars": len(chars)})

    # --- 第 3.4 步：反编译解锁（实验性，用户拍板 2026-08-17） ---
    # 无源码成品的引用被焊死在 rpyc 里；用 vendored unrpyc（MIT）
    # 反编译出 rpy 后，既有的引用改写/格式转换机制全部解锁；
    # 引擎启动时发现 rpy 比 rpyc 新会自动重编译，玩家无感
    game_dir_p = working_p / "game"
    # 与工程模式同一个门控（issue #42）：成品优先看 game/script_version.txt，
    # 缺失时按本机 SDK 版本兜底，都拿不到就停用。
    use_av1, av1_source = packager.av1_decision(options, game_dir_p, sdk)
    want_any_opus = (getattr(options, "audio_codec", "vorbis") == "opus"
                     or any(r.audio_codec == "opus" for r in project_cfg.rules))
    if want_any_opus:
        use_opus, _opus_source = packager.opus_decision(
            OptimizeOptions(audio_codec="opus"), game_dir_p, sdk)
    else:
        use_opus = False
    generated_scripts: set[Path] = set()
    dec_stats = None
    if options.experimental_decompile and game_dir_p.is_dir():
        from . import decompile as _decompile
        import shutil as _sh_dec
        p.emit("decompile", "正在反编译编译脚本（解锁格式转换能力）……",
               code="decompile_start")
        dec_stats = _decompile.decompile_scripts(str(game_dir_p), created=generated_scripts)
        # 封包内脚本：解出的 rpyc 也反编译，产物拷回 game/ 对应位置，
        # 让引用索引扫得到，且引擎加载时优先于封包内同名 rpyc
        if extract_dir.exists():
            packed_stats = _decompile.decompile_scripts(str(extract_dir))
            dec_stats["decompiled"] += packed_stats["decompiled"]
            dec_stats["skipped"] += packed_stats["skipped"]
            dec_stats["failed"].extend(packed_stats["failed"])
            for f in (list(extract_dir.rglob("*.rpy"))
                      + list(extract_dir.rglob("*.rpym"))):
                parts = f.relative_to(extract_dir).parts[1:]  # 去掉封包名层
                if not parts:
                    continue
                dst = safe_join(game_dir_p, "/".join(parts))
                if dst is not None and not dst.exists() and not dst.is_symlink():      # 已有真实源码的永不覆盖
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    _sh_dec.move(str(f), str(dst))
                    generated_scripts.add(dst)
        p.emit("decompile", f"反编译完成：{dec_stats['decompiled']} 个成功，"
                            f"{len(dec_stats['failed'])} 个失败，"
                            f"{dec_stats['skipped']} 个已有源码跳过",
               code="decompile_done",
               params={"ok": dec_stats["decompiled"],
                       "failed": len(dec_stats["failed"]),
                       "skipped": dec_stats["skipped"]})

    # --- 第 3.5 步：rpy 源码检测（带源码发布，或刚反编译出来） ---
    # 有源码 = 可以安全地改引用、换格式；引擎下次启动会自动重编译
    rpy_files = list(game_dir_p.rglob("*.rpy")) if game_dir_p.is_dir() else []
    has_rpy = bool(rpy_files)
    ref_index = None
    rename_map: dict[str, str] = {}
    # 同 project 分支：Live2D/Spine 与动态脚本模板受保护集合
    if game_dir_p.is_dir():
        protected_textures, auto_img_pats, auto_aud_pats = _apply_ast_protections(
            game_dir_p, options, report)
    else:
        protected_textures, auto_img_pats, auto_aud_pats = set(), [], []
    if has_rpy:
        p.emit("analyze", f"检测到成品里带有 {len(rpy_files)} 个 .rpy 源码，"
                          "已解锁格式转换能力")
        # RefIndex 的裸名判定需要完整资产清单：散文件去掉 game/ 前缀，
        # 封包内资源本身就是相对 game/ 的路径，不能只统计磁盘文件。
        ref_asset_names: list[str] = []
        for a in all_assets:
            if a.in_rpa:
                ref_asset_names.append(a.rel)
                continue
            try:
                ref_asset_names.append(
                    Path(a.rel).relative_to("game").as_posix())
            except ValueError:
                pass
        ref_index = RefIndex(str(game_dir_p), ref_asset_names)
    if dec_stats is not None:
        report.warnings.append(
            "已启用实验性功能：反编译了编译脚本以解锁格式转换，转换后的资源"
            "已按原样包回封包。反编译产物不保证与原代码 100% 等价，"
            "请务必在处理完后启动游戏确认正常；若有异常，关掉该选项重跑即可。")
        if dec_stats["failed"]:
            report.warnings.append(
                f"{len(dec_stats['failed'])} 个脚本反编译失败（可能混淆或未知语法），"
                "它们引用的资源已按保守策略同名处理。")

    saved = 0
    saved_by_kind = {"image": 0, "audio": 0, "video": 0, "font": 0, "other": 0}
    rpa_replacements: dict[str, dict[str, str]] = {}   # rpa文件名 -> {内部路径: 优化后文件}
    # 封包内资产的记账事务（issue #37）：优化完先挂在这本账上，
    # 重建成功才提交进 records / saved，否则整体丢弃。见 _RpaLedger 的文档。
    rpa_ledger = _RpaLedger()
    # 取消/异常出口的落清单视图（一次运行只用一个，出口口径统一）。
    flush_view = _ChangelogFlush(output_dir, records, lambda: saved, rpa_ledger)
    # 第二波：skipped 与 failed 分桶，口径同工程模式
    failed = {"image": 0, "audio": 0, "video": 0, "font": 0}
    skipped = {"image": 0, "audio": 0, "video": 0, "font": 0}
    remap_map: dict[str, str] = {}   # 实验性运行时重映射（BACKLOG B9）
    conv_skipped = 0                 # 转 WebP 反而更大的张数（收尾告警）
    if options.do_videos and not find_ffmpeg():
        report.warnings.append("未找到 FFmpeg，视频压缩已跳过。")
    if options.do_videos and options.experimental_av1 and not use_av1:
        report.warnings.append(packager.AV1_DISABLED_WARNING)
    elif options.do_videos and use_av1 and find_ffmpeg():
        report.warnings.append(_av1_enabled_warning(av1_source))

    # --- 第 4 步：优化（默认同名同格式；带源码的成品可换格式；B4 并行） ---
    def _dist_job(a):
        def job():
            out = {"records": [], "saved": 0, "rename": None, "remap": None,
                   "rpa": None, "failed": None, "skipped": None, "warn": None,
                   "kind": _DIST_KIND.get(a.kind, "other")}
            if not a.path:
                return out
            # 脚本引用用的是相对 game/ 的路径，换算一下再查
            try:
                game_rel = Path(a.rel).relative_to("game").as_posix()
            except ValueError:
                game_rel = a.rel
            if a.kind == AssetKind.IMAGE:
                if a.ext in (".gif", ".bmp", ".avif"):
                    return out
                img_q, img_max_dim = _resolve_image_params(
                    game_rel, options, preset, project_cfg)
                is_protected = (game_rel.replace("\\", "/") in protected_textures
                                or _matches_any(game_rel, auto_img_pats))

                # ① 分辨率上限：同名写回、不改引用 ⇒ 封包内的图也生效
                if img_max_dim and not is_protected:
                    _downscale_step(a, game_rel, out, img_max_dim, img_q)
                if a.size < preset.min_size_kb * 1024:
                    return out

                # ② PNG 有损量化（实验项，含封包内资源）
                if (options.png_quant and a.ext == ".png"
                        and a.size >= 64 * 1024 and not is_protected):
                    qres = quantize_png(a.path, a.path)
                    if qres:
                        _with_delta(out, "quantize", a.rel,
                                    f"{_fmt(qres['old_size'])} -> "
                                    f"{_fmt(qres['new_size'])}（有损量化）",
                                    qres["old_size"] - qres["new_size"])
                        if a.in_rpa:
                            out["rpa"] = (a.rpa_name, a.rel, a.path)
                        return out

                # ③ 换格式（重映射 / 改写引用），成功即收工
                if _convert_step(a, game_rel, out, preset=preset,
                                 remap_usable=remap_usable, ref_index=ref_index,
                                 clash_webp=clash_webp, game_dir=game_dir_p,
                                 protected_textures=protected_textures,
                                 quality=img_q, is_protected=is_protected):
                    return out

                if out["records"]:
                    # 已按当前画质降采样重编码，不再叠加第二次同名有损压缩（与工程模式对齐）
                    return out

                # ④ 兜底：同名压缩
                _compress_step(a, out, preset=preset, options=options,
                               quality=img_q)
            elif a.kind == AssetKind.AUDIO:
                codec, target_br, channels = _resolve_audio_params(
                    game_rel, options, preset, project_cfg, use_opus)
                voice_mode = (codec == "opus" and is_voice_path(game_rel))
                target_ext = ".opus" if codec == "opus" else ".ogg"
                convert_exts = (".wav", ".mp3", ".flac", ".m4a")
                if target_ext == ".opus":
                    convert_exts = (*convert_exts, ".ogg")
                clash_set = clash_opus if target_ext == ".opus" else clash_ogg
                clash_key = (("game/" + game_rel) if a.in_rpa else a.rel
                             ).replace("\\", "/")
                aud_protected = _matches_any(game_rel, auto_aud_pats)

                has_ref = (ref_index is not None and not aud_protected
                           and ref_index.find(game_rel))
                use_remap = bool(remap_usable)
                if a.ext in convert_exts and (has_ref or use_remap):
                    new_rel = str(Path(game_rel).with_suffix(target_ext)).replace("\\", "/")
                    new_path = str(game_dir_p / new_rel)
                    if Path(clash_key).with_suffix(target_ext).as_posix() in clash_set:
                        out["warn"] = (f"{a.rel}：换格式后与另一资源同名，"
                                       "已跳过格式转换。")
                    elif Path(new_path).exists():
                        out["warn"] = (f"{a.rel}：换格式目标 {new_rel} 已存在，"
                                       "为避免覆盖已跳过格式转换。")
                    else:
                        Path(new_path).parent.mkdir(parents=True, exist_ok=True)
                        res = convert_audio(a.path, new_path, target_br,
                                            channels=channels,
                                            **({"voice_mode": True} if voice_mode else {}))
                        if res["status"] == "ok":
                            if not a.in_rpa:
                                Path(a.path).unlink()
                            if use_remap:
                                out["remap"] = (game_rel, new_rel)
                            else:
                                out["rename"] = (game_rel, new_rel)
                            out["saved"] = res["old_size"] - res["new_size"]
                            out["records"].append(ChangeRecord(
                                action="convert", src=game_rel, dst=new_rel,
                                detail=f"{_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"
                                       + ("（运行时重映射）" if use_remap
                                          else ("（包回 rpa）" if a.in_rpa else ""))))
                            if a.in_rpa:
                                out["rpa"] = (a.rpa_name, a.rel,
                                              (new_rel, new_path))
                            return out
                        elif res["status"] == "skipped":
                            out["skipped"] = "audio"
                        else:
                            out["failed"] = "audio"
                            out["warn"] = f"{a.rel}：{res['reason']}"
                if a.ext in (".ogg", ".opus", ".mp3") and (
                    (a.bitrate and a.bitrate > target_br + 32) or channels == 1
                ):
                    re_codec = "opus" if a.ext == ".opus" else (
                        "vorbis" if a.ext == ".ogg" else "mp3")
                    re_br = (opus_bitrate_for_preset(options.preset, None, channels)
                             if a.ext == ".opus" else target_br)
                    # 同名同格式重编码，成品模式下安全（带增量缓存）
                    h = cache.hash_for_cache(a.path) if options.use_cache else None
                    key = f"aud|{re_codec}|{re_br}|ch{channels}|v{int(voice_mode)}|re-{a.ext[1:]}"
                    hit = cache.lookup_hash(h, key) if h else None
                    if hit and cache.apply_cached(hit, a.path):
                        new_sz = Path(a.path).stat().st_size
                        if new_sz < a.size:
                            out["saved"] = a.size - new_sz
                            out["records"].append(ChangeRecord(
                                action="compress", src=a.rel,
                                detail=f"{a.ext[1:].upper()} 降码率（缓存命中）"))
                            if a.in_rpa:
                                out["rpa"] = (a.rpa_name, a.rel, a.path)
                        return out
                    res = reencode_audio(
                        a.path, a.path, re_br, channels=channels,
                        **({"voice_mode": True} if (a.ext == ".opus" and is_voice_path(game_rel)) else {}))
                    if res["status"] == "ok":
                        if h:
                            cache.store_hash(h, key, a.path)
                        if options.use_cache:
                            cache.store_self(a.path, key)
                        out["saved"] = res["old_size"] - res["new_size"]
                        out["records"].append(ChangeRecord(
                            action="compress", src=a.rel,
                            detail=f"{a.ext[1:].upper()} 降码率（保持格式）"))
                        if a.in_rpa:
                            out["rpa"] = (a.rpa_name, a.rel, a.path)
                    elif res["status"] == "skipped":
                        out["skipped"] = "audio"
                    else:
                        out["failed"] = "audio"
                        out["warn"] = f"{a.rel}：{res['reason']}"
                elif a.ext == ".wav" and not use_remap:
                    if ref_index is not None:
                        out["warn"] = (f"{a.rel}：成品带源码但没查到它的字面引用，"
                                       "可能被变量拼接调用，为安全起见不换格式。")
                    else:
                        out["warn"] = (f"{a.rel}：成品内的 WAV 不能换格式（引用被焊死），"
                                       "无法安全压缩。")
            elif a.kind == AssetKind.VIDEO:
                # 视频压缩（BACKLOG B7，实验性，默认关）：同名同格式重编码
                if (options.do_videos
                        and a.ext in (".mp4", ".webm", ".ogv", ".mkv")
                        and find_ffmpeg()):
                    try:
                        res = compress_video(a.path, a.path, options.preset,
                                             use_av1=use_av1)
                    except procutil.TaskCancelled:
                        raise      # issue #39：取消不是“无法压缩”
                    except RuntimeError as e:
                        res = None
                        out["warn"] = str(e)
                    if res is not None and res["status"] == "ok":
                        out["saved"] = res["old_size"] - res["new_size"]
                        out["records"].append(ChangeRecord(
                            action="compress", src=a.rel,
                            detail=f"视频重编码 {_fmt(res['old_size'])} -> {_fmt(res['new_size'])}"))
                        if a.in_rpa:
                            out["rpa"] = (a.rpa_name, a.rel, a.path)
                    elif res is not None:
                        if res["status"] == "skipped":
                            out["skipped"] = "video"
                            if res.get("reason"):
                                out["warn"] = f"{a.rel}：{res['reason']}"
                        else:
                            out["failed"] = "video"
                            if res.get("reason"):
                                out["warn"] = f"{a.rel}：视频压缩失败（{res['reason']}）"
            elif a.kind == AssetKind.FONT and a.ext in (".ttf", ".otf"):
                if a.size < 256 * 1024:
                    return out
                try:
                    res = subset_font(a.path, a.path, chars)
                    out["saved"] = res["old_size"] - res["new_size"]
                    out["font_rel"] = a.rel
                    out["font_mode"] = "global"
                    out["font_audit"] = font_guard.subset_audit_entry(
                        "global", res)
                    out["records"].append(ChangeRecord(
                        action="subset_font", src=a.rel,
                        detail=f"字形 {res['glyphs_before']} -> {res['glyphs_after']}"))
                    if a.in_rpa:
                        out["rpa"] = (a.rpa_name, a.rel, a.path)
                except FontNotSmaller:
                    out["skipped"] = "font"
                    out["font_rel"] = a.rel
                    out["font_audit"] = font_guard.audit_entry(
                        "global", "not_smaller", dist_font_profiles.get(a.rel))
                except procutil.TaskCancelled:
                    raise      # issue #39：取消不是“瘦身失败”
                except Exception as e:
                    out["failed"] = "font"
                    out["warn"] = f"{a.rel}：字体瘦身失败，保留原文件（{e}）"
                    out["font_rel"] = a.rel
                    out["font_audit"] = font_guard.audit_entry(
                        "global", "failed", dist_font_profiles.get(a.rel))
            return out
        return a.rel, job

    # 审核修复：换后缀转换的同名撞车预检（同工程模式）
    # 审核修复（中-33）：参照集合并入封包内全部资源名——散文件加载
    # 优先级高于封包，转换产物若与封包内资源同名会静默遮蔽它
    def _working_rel(a):
        # 统一到"相对工作目录"坐标系：封包内资源的 rel 是相对
        # game/ 的，物理位置在 game/ 下，需补前缀
        rel = a.rel.replace("\\", "/")
        return f"game/{rel}" if a.in_rpa else rel

    all_rels = [_working_rel(a) for a in all_assets]
    # 反编译解锁后封包内资源也能转换，撞名预检源集不再排除 in_rpa
    clash_webp = find_suffix_clashes(
        [_working_rel(a) for a in all_assets if a.kind == AssetKind.IMAGE
         and a.ext in (".png", ".jpg", ".jpeg")], ".webp",
        existing=all_rels)
    clash_ogg = find_suffix_clashes(
        [_working_rel(a) for a in all_assets if a.kind == AssetKind.AUDIO
         and a.ext in (".wav", ".mp3", ".flac", ".m4a")], ".ogg",
        existing=all_rels)
    clash_opus = find_suffix_clashes(
        [_working_rel(a) for a in all_assets if a.kind == AssetKind.AUDIO
         and a.ext in (".wav", ".mp3", ".flac", ".m4a", ".ogg")], ".opus",
        existing=all_rels)

    # 审核修复（中-2）：音频补 FFmpeg 预检（以前只有视频查），
    # 否则缺 FFmpeg 时音频优化被静默吞掉，用户完全不知情
    if options.do_audio and not find_ffmpeg():
        report.warnings.append("未找到 FFmpeg，音频优化已跳过。")
    elif options.do_audio and want_any_opus and not use_opus:
        report.warnings.append(packager.OPUS_DISABLED_WARNING)

    # --- remap 预检（第二波接线）---
    # 实验性运行时重映射必须在任务执行前通过两道预检，否则整批降级为
    # 同名压缩（复用既有降级路径）。转换发生在 job 里、改名后无法挽回，
    # 所以预检必须放在构建任务之前：
    # ① 引擎支持（script_version ≥ 8.0.0 且无回调冲突）；
    # ② 已有注入脚本（若存在）必须仍可解析，否则合并会丢旧映射。
    remap_usable = bool(options.experimental_remap)
    if remap_usable:
        _ok_support, _reason = remap_mod.check_remap_support(game_dir_p)
        if not _ok_support:
            remap_usable = False
            report.warnings.append(
                f"运行时重映射暂不可用（{_reason}），"
                "本次图片改走安全的同名压缩。")
    previous = None
    if remap_usable:
        previous = remap_mod.read_installed_mapping(game_dir_p)
        if previous is None:
            remap_usable = False
            report.warnings.append(
                "旧映射解析失败，为避免丢失映射已跳过注入，"
                "请检查 rtools_remap.rpy 及其配套 JSON。本次图片改走安全的同名压缩。")
        elif {remap_mod.REMAP_SCRIPT_NAME, remap_mod.REMAP_SCRIPT_NAME + "c"} & packed_root_names:
            remap_usable = False
            report.warnings.append("封包内已有同名映射脚本，本次跳过重映射。")

    # 字体瘦身计划（成品模式）：图标/符号字体默认保护、--no-font-subset 全局跳过、
    # renpyslim.toml exclude 逐字体排除；不跑任务的字体在这里一次判断完。
    font_subset_on = _font_subset_enabled(options, preset)
    dist_font_skip: set[str] = set()
    dist_font_profiles: dict[str, dict] = {}
    if getattr(options, "no_font_subset", False) and any(
            a.kind == AssetKind.FONT and a.ext in (".ttf", ".otf")
            for a in all_assets):
        report.warnings.append(
            "已按 --no-font-subset 跳过全部字体瘦身，字体文件保持原样。")
    for a in all_assets:
        if a.kind != AssetKind.FONT or a.ext not in (".ttf", ".otf"):
            continue
        rel_lower = a.rel.replace("\\", "/").lower()
        top_dir = rel_lower.split("/", 1)[0]
        if (top_dir in ("renpy", "lib")
                or rel_lower.startswith("assets/x-renpy/")
                or top_dir == "_rtools_extract"):
            continue
        game_rel = a.rel if a.in_rpa else a.rel.replace("game/", "", 1)
        excluded = (project_cfg.is_excluded(game_rel)
                    or project_cfg.is_excluded(a.rel))
        status, _reason, prof = _assess_font_asset(
            a, rel=a.rel, game_rel=game_rel, excluded=excluded,
            ref_index=ref_index, chars=chars,
            font_subset_on=font_subset_on, options=options, report=report,
            warn_below_threshold=False)
        if prof:
            dist_font_profiles[a.rel] = prof
        if status != "subset":
            dist_font_skip.add(a.rel)

    _DIST_KIND = {AssetKind.IMAGE: "image", AssetKind.AUDIO: "audio",
                  AssetKind.VIDEO: "video", AssetKind.FONT: "font"}
    dist_jobs = []
    for a in all_assets:
        # 引擎自带目录（renpy/common 等）里的资源不碰：
        # 内置界面/报错文本用的字符和文件扫描不到，瘦身会出事
        rel_lower = a.rel.replace("\\", "/").lower()
        top_dir = rel_lower.split("/", 1)[0]
        if top_dir in ("renpy", "lib") or rel_lower.startswith("assets/x-renpy/"):
            continue
        # 审核修复（中-7）：_rtools_extract 是解包工作区（上次运行
        # 残留时会被扫进来），绝不参与优化
        if top_dir == "_rtools_extract":
            continue
        # 审核修复（严重-1）：用户开关在成品模式也必须被尊重——
        # 此前 do_images/do_audio/do_fonts 在成品模式全部失效，
        # 用户关掉字体瘦身字体照样被不可逆剃掉
        if a.kind == AssetKind.IMAGE and not options.do_images:
            continue
        if a.kind == AssetKind.AUDIO and not options.do_audio:
            continue
        if a.kind == AssetKind.FONT and not (options.do_fonts
                                             and preset.font_subset):
            continue
        if a.kind == AssetKind.FONT and a.rel in dist_font_skip:
            continue
        if a.kind == AssetKind.VIDEO and not options.do_videos:
            continue
        _rule_rel = a.rel if a.in_rpa else a.rel.replace("game/", "", 1)
        if project_cfg.is_excluded(_rule_rel) or project_cfg.is_excluded(a.rel):
            continue
        # 第二波：_safe_job 包装兜底异常并按资源类型归因计 failed；
        # 记账以返回 dict 的 failed/skipped 字段为准
        dist_jobs.append(_safe_job(_DIST_KIND.get(a.kind, "image"),
                                   _dist_job(a)))

    def _aggregate(results, _kind=""):
        """成品模式的记账函数：唯一入口，成功与取消/异常都走它。

        封包内资产不进总账，只挂 RPA 账本（issue #37：重建成功才提交）；
        其余资产与散落资源直接并进 records / saved。
        返回值是本批新增的节省字节，供 flush 视图算总数。
        成品模式按结果自带的 failed/skipped 字段归因（类型名在字段里），
        不像工程模式那样按批次标签分桶，所以 kind 形参不参与计算，
        只为与工程模式共用同一个 flush 视图契约。
        """
        nonlocal saved, conv_skipped
        before = saved
        for r in results:
            r_kind = r.get("kind") or "other"
            if r["rpa"]:
                # 封包内资产：先进账本，重建成功那一刻才决定要不要过账
                rpa_name = r["rpa"][0]
                rpa_replacements.setdefault(
                    rpa_name, {})[r["rpa"][1]] = r["rpa"][2]
                rpa_ledger.stage(rpa_name, r["records"], r["saved"],
                                 kind=r_kind)
            else:
                records.extend(r["records"])
                saved += r["saved"]
                saved_by_kind[r_kind] = saved_by_kind.get(r_kind, 0) + r["saved"]
            if r["rename"]:
                rename_map[r["rename"][0]] = r["rename"][1]
            if r["remap"]:
                remap_map[r["remap"][0]] = r["remap"][1]
            # 记账以字段为准（第二波）：failed/skipped 均为类型名字符串；
            # isinstance 防御兜底记录（极端路径下可能不是字符串），
            # 绝不让记账环节抛 KeyError 把整批成果带崩。
            fk = r.get("failed")
            if isinstance(fk, str):
                if fk in failed:
                    failed[fk] += 1
                else:
                    # 收口修复：兜底归因 "internal" 等非类型名失败也计数，
                    # 不再被 isinstance 过滤静默吞掉（失败数虚低）。
                    failed[fk] = failed.get(fk, 0) + 1
            sk = r.get("skipped")
            if isinstance(sk, str) and sk in skipped:
                skipped[sk] += 1
            if r.get("conv_skip"):
                conv_skipped += 1
            if r["warn"]:
                report.warnings.append(r["warn"])
            if r.get("font_mode") and r.get("font_rel"):
                report.font_slim_modes[r["font_rel"]] = r["font_mode"]
            if r.get("font_audit") and r.get("font_rel"):
                report.font_glyph_audit[r["font_rel"]] = r["font_audit"]
        return saved - before

    # 接上记账入口：正常返回与取消/异常两条路径都经 flush_view.absorb()。
    flush_view.with_aggregate(_aggregate)
    _run_jobs_or_flush(p, "optimize", dist_jobs, cancel, flush_view,
                       workers_override=getattr(options, "workers", None))
    _append_font_audit_warnings(report)


    # 有源码、开了转换，却一张也没转成：说明脚本里没有可静态识别的图片引用
    # （动态拼名 / 外部资源表）。必须说清楚，否则用户以为「转了只是没省」
    # （2026-12-10 KSRE：316 个脚本、1897 张图，ref_index 命中 0）。
    if (has_rpy and preset.png_to_webp
            and not rename_map and not remap_map):
        _img_candidates = sum(
            1 for a in all_assets
            if a.kind == AssetKind.IMAGE
            and a.ext in (".png", ".jpg", ".jpeg")
            and a.size >= preset.min_size_kb * 1024)
        if _img_candidates:
            report.warnings.append(
                f"本次没有转换任何图片：{_img_candidates} 张图在脚本里找不到可静态识别的引用"
                "（成品用字符串拼路径、或图片清单放在外部表里时必然如此），"
                "只做了同名压缩与字体瘦身。要换格式，请改用工程模式在源码上处理。")
    if conv_skipped:
        _preset_zh = {"conservative": "保守", "balanced": "均衡",
                      "aggressive": "极限"}.get(options.preset, options.preset)
        report.warnings.append(
            f"本次有 {conv_skipped} 张图转成 WebP 后比原文件还大，已按原图保留。"
            f"当前画质档「{_preset_zh}」下换格式常常吃不到体积——保守档（画质 95）"
            "基本必然如此；想靠换格式省体积请改用均衡或极限档。")


    # --- 第 4.3 步：实验性运行时重映射脚本注入（BACKLOG B9） ---
    # 审核修复（高-5）：从这里开始每一步都可能改盘（remap 注入/引用改写/
    # 封包重建/隔离/写报告），任何异常都要先把已发生的改动落清单
    try:
        _check_cancel(cancel)
        if remap_map:
            # 转换完成后复核输入，不能把变化或损坏的旧映射覆盖掉。
            if previous is None or remap_mod.read_installed_mapping(game_dir_p) != previous:
                report.warnings.append(
                    "remap 映射写入失败：本次已转换的 "
                    f"{len(remap_map)} 张图片映射未写入，请勿发布该产物。"
                    "旧映射发生变化或无法解析，已停止合并。")
                failed["image"] = failed.get("image", 0) + len(remap_map)
            else:
                old_map, external = previous
                occupied = packed_root_names | {f.name.casefold() for f in game_dir_p.iterdir()}
                script, data = remap_mod.build_remap_files(
                    {**old_map, **remap_map}, already_external=external,
                    external_allowed=remap_mod.REMAP_V2_DATA_NAME not in occupied)
                remap_mod.write_remap_files(game_dir_p, script, data, already_external=external)
                generated_scripts.discard(game_dir_p / remap_mod.REMAP_SCRIPT_NAME)
                if data is not None:
                    records.append(ChangeRecord(
                        action="remap_data", src=remap_mod.REMAP_V2_DATA_NAME,
                        detail="运行时映射表，须与 rtools_remap.rpy 一起保留"))
                    report.warnings.append("请随成品保留 game/rtools_remap.json 和映射脚本。")
                records.append(ChangeRecord(
                    action="remap_inject", src=remap_mod.REMAP_SCRIPT_NAME,
                    detail=f"{len(remap_map)} 个资源请求将在运行时被透明重定向（实验性功能）"))
                report.warnings.append(
                    "已启用实验性功能：注入了运行时重映射脚本 game/"
                    f"{remap_mod.REMAP_SCRIPT_NAME}。原图已被转换后的文件替换，"
                    "单删该脚本只能还原引用、不能还原图片；要回滚请用备份包或原始成品重跑。"
                    "转换后请先启动一次成品确认无异常（自写代码直接读图片文件的游戏可能不兼容）。")

        # 「开了开关却没生效」必须说清楚，否则用户以为转了、其实一张没转
        # （2026-12-10 KSRE 实测：1897 张图全封在 RPA 里，而 --remap 只处理散图，
        #  该成品又没有 .rpy 源码 ⇒ 转换路径整条不通，报告里却只有一句「已注入脚本」）
        _packed_img_candidates = sum(
            1 for a in all_assets
            if a.in_rpa and a.kind == AssetKind.IMAGE
            and a.ext in (".png", ".jpg", ".jpeg"))
        if (remap_usable and not remap_map and not has_rpy
                and _packed_img_candidates):
            report.warnings.append(
                f"『成品强行转 WebP』本次一张也没转：该成品没有可改写的 .rpy 源码，"
                f"且 {_packed_img_candidates} 张图封在 RPA 封包里——这个开关只对散图生效。"
                "要转换封包内的图，请同时开启『反编译脚本』（--decompile）解锁引用改写，"
                "或改用工程模式在源码上转换。")

        # 失败口径诚实化（BACKLOG B3）；第二波：failed/skipped 分桶，
        # 口径与工程模式一致——失败与“没变小/格式不适合”分开报。
        total_failed = sum(failed.values())
        if total_failed:
            report.warnings.append(
                f"{total_failed} 个文件处理失败（详见日志），"
                "已原样保留，未计入节省体积。")
        total_skipped = sum(skipped.values())
        if total_skipped:
            report.warnings.append(
                f"{total_skipped} 个文件处理后未能进一步压缩"
                "（可能已是最优或格式不适合），已原样保留，未计入节省体积。")

        # --- 第 4.5 步：带源码的成品，改写脚本引用 ---
        _check_cancel(cancel)
        if rename_map and ref_index is not None:
            p.emit("rewrite", f"正在改写 {len(rename_map)} 个资源的脚本引用……",
                   code="rewrite_refs", params={"n": len(rename_map)})
            records.extend(ref_index.rewrite(rename_map))

        # --- 第 5 步：重建含优化内容的 RPA 封包 ---
        rpa_by_name: dict[str, list[Path]] = {}
        if rpa_replacements:
            for cand_p in scanner.iter_files(working_p):
                if cand_p.suffix.lower() == ".rpa":
                    rpa_by_name.setdefault(cand_p.name, []).append(cand_p)
        for rpa_name, repl in rpa_replacements.items():
            _check_cancel(cancel)
            rpa_files = rpa_by_name.get(rpa_name, [])
            if not rpa_files:
                # 原包已不在工作副本，资产收益与记录都不可能落地，整体丢弃。
                rpa_ledger.discard(rpa_name)
                report.warnings.append(
                    f"{rpa_name}：未找到待重建的封包，相关资产节省未计入。")
                continue
            # 第二波：同名封包多份时不能盲取第一个重建——另外几份里的
            # 同名条目仍旧，会产生不一致的兄弟副本；跳过重建并警告。
            if len(rpa_files) > 1:
                rpa_ledger.discard(rpa_name)
                report.warnings.append(
                    f"{rpa_name}：在工作副本里找到 {len(rpa_files)} 份同名封包，"
                    "无法确定该重建哪一份，已跳过该批重建并保留原包；"
                    "改名转换的散落副本（如有）已保留，游戏仍可加载，"
                    "相关资产节省未计入。")
                continue
            src_rpa = rpa_files[0]
            p.emit("rpa", f"正在重建封包 {rpa_name}（替换 {len(repl)} 个文件）……",
                   code="rpa_rebuild",
                   params={"rpa": rpa_name, "n": len(repl)})
            tmp_rpa = src_rpa.with_name(
                f"{src_rpa.name}.rtools.{uuid.uuid4().hex[:8]}.tmp")
            archive_replaced = False
            try:
                replaced, total = rpa.rebuild_archive(str(src_rpa), str(tmp_rpa), repl)
                old_size, new_size = src_rpa.stat().st_size, tmp_rpa.stat().st_size
                committed = False
                if new_size < old_size or rpa_ledger.has_downscale(rpa_name):
                    tmp_rpa.replace(src_rpa)
                    archive_replaced = True
                    # 提交这笔记账事务：该封包名下的资产记录过账，
                    # 真实节省按封包净变化单独记——暂记的资产收益作废，
                    # 两者相加会重复记账。
                    kind_weights = rpa_ledger.commit(rpa_name, records)
                    net_delta = old_size - new_size
                    saved += net_delta
                    _distribute_rpa_net(saved_by_kind, kind_weights, net_delta)
                    records.append(ChangeRecord(
                        action="rpa_rebuild", src=rpa_name,
                        detail=f"封包内 {total} 个文件，替换 {replaced} 个，"
                               f"{_fmt(old_size)} -> {_fmt(new_size)}"))
                    committed = True
                    # 改名替换的散落副本已入包，删掉避免双份存在；若重建失败
                    # 或未变小则保留——引用已改写，散文件照样能加载，是兜底。
                    for v in repl.values():
                        if isinstance(v, tuple):
                            Path(v[1]).unlink(missing_ok=True)
                else:
                    # 重建后未变小：保留原包、删临时包；改名转换的散落副本
                    # 不动。这笔记账事务整体丢弃——原包一个字节都没变，
                    # 资产记录与收益都不该出现在清单里（issue #37）。
                    tmp_rpa.unlink(missing_ok=True)
                    rpa_ledger.discard(rpa_name)
                    report.warnings.append(
                        f"{rpa_name}：封包重建后未变小（{_fmt(old_size)} -> "
                        f"{_fmt(new_size)}），已保留原封包；改名转换的散落副本"
                        "（如有）仍保留，游戏仍可加载，未计入节省体积。")
            except Exception as e:
                tmp_rpa.unlink(missing_ok=True)
                if archive_replaced and not committed:
                    # 原包已被新包换掉，改动确实落地了：照常提交并记账，
                    # 不能让一个后续异常把真实收益吞掉。
                    kind_weights = rpa_ledger.commit(rpa_name, records)
                    net_delta = old_size - new_size
                    saved += net_delta
                    _distribute_rpa_net(saved_by_kind, kind_weights, net_delta)
                    records.append(ChangeRecord(
                        action="rpa_rebuild", src=rpa_name,
                        detail=f"封包内 {total} 个文件，替换 {replaced} 个，"
                               f"{_fmt(old_size)} -> {_fmt(new_size)}"))
                    report.warnings.append(
                        f"{rpa_name}：封包已重建，但后续清理或记账失败（{e}）")
                else:
                    # 重建失败：原包原样保留，事务整体丢弃。
                    rpa_ledger.discard(rpa_name)
                    report.warnings.append(
                        f"{rpa_name}：封包重建失败，保留原封包（{e}），"
                        "相关资产节省未计入。")

        # --- 第 6 步：无引用冗余文件（默认只标记，不删除） ---
        unreferenced = _find_unreferenced(working_p, loose)
        # 反编译副本只供分析。仅交付真正改写过引用的脚本，避免未改动的
        # 翻译在引擎启动时被重新编译、重复注册。原有散落源码永不移除。
        if generated_scripts:
            rewritten = {game_dir_p / rec.ref_file for rec in records
                         if rec.action == "rename_ref" and rec.ref_file}
            for script_path in generated_scripts - rewritten:
                script_path.unlink(missing_ok=True)
        if unreferenced:
            report.warnings.append(
                f"发现 {len(unreferenced)} 个疑似无任何引用的文件（见 analysis.json "
                f"unreferenced 字段）。默认不删除；如需清理请在选项里开启。")
        if options.delete_unreferenced and unreferenced:
            quarantine = working_p / "_rtools_quarantine"
            for rel in unreferenced:
                src = safe_join(working_p, rel)
                dst = safe_join(quarantine, rel)
                # 审核修复（高-5）：文件可能已被前序步骤动过，逐项防御并禁止跨越链接
                if (src is None or dst is None or not src.exists()
                        or archives.is_link_or_junction(src)):
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    src.rename(dst)
                except OSError:
                    continue
                records.append(ChangeRecord(action="quarantine", src=rel,
                                            dst=str(dst), detail="疑似无引用，已隔离而非删除"))

        # --- 第 6.5 步：清掉成品里带的可再生垃圾（真实样本发现：发布包竞带着 cache） ---
        # 审核修复：in_place 时绝不能清——JUNK_DIRS 含 saves，而玩家存档不可再生；
        # 与工程模式（第 5.5 步）保持一致的保护策略。
        junk = {"freed_bytes": 0, "removed": []}
        if options.in_place and not _owned_working_dir:
            report.warnings.append(
                "直接修改原件模式下跳过了垃圾清理（为保护你的存档和缓存）。")
        else:
            junk = cleanup.clean_junk(working)
            if junk["removed"]:
                saved += junk["freed_bytes"]
                saved_by_kind["other"] += junk["freed_bytes"]
                records.append(ChangeRecord(
                    action="junk_clean", src=working,
                    detail=f"清理 {len(junk['removed'])} 项可再生垃圾，"
                           f"释放 {_fmt(junk['freed_bytes'])}"))

        # --- 第 6.8 步：智能软 lint（仅在动过脚本/格式/重映射且主版本匹配时执行） ---
        validation = {"ran": False, "ok": False, "summary": "未改动脚本，跳过 lint", "suspects": []}
        if rename_map or remap_map or options.experimental_decompile:
            validation = _dist_soft_lint(
                working, game_dir_p, output_dir, sdk, p, report)

        # --- 第 7 步：报告 ---
        _check_cancel(cancel)
        out = Path(output_dir)
        d = report.to_dict()
        d["unreferenced"] = unreferenced
        _write_json(out / "analysis.json", d)
        # 成功出口与部分出口共用同一份 records / saved 口径
        # （暂存账此时必然已清空：每个封包要么提交要么丢弃）。
        _write_json(out / "changelog.json",
                    {"records": [r.to_dict() for r in records],
                     "saved_bytes": flush_view.total_saved()})
        html_report_path = _write_html_report_safe(
            f"{dist_p.name} 成品瘦身审计报告",
            report.total_size, saved, records, out, report,
            saved_by_kind=saved_by_kind, validation=validation,
            preset=options.preset, mode="dist")
    except BaseException:
        # 与成功出口同一口径：saved 在落盘那一刻现取，
        # 不会把已吸收的成果写丢。
        flush_view.flush()
        raise
    finally:
        # 审核修复（中-7）：解包临时目录任何路径上都不能残留，
        # in_place 时它就在用户原成品目录里，残留会被下次运行当资源处理
        import shutil as _sh
        if extract_dir.exists():
            _sh.rmtree(extract_dir, ignore_errors=True)

    p.emit("done", f"成品瘦身完成，共节省约 {_fmt(saved)}",
           code="dist_done", params={"saved": _fmt(saved)})
    return {
        "mode": "dist",
        "working_dir": working,
        "total_before_bytes": report.total_size,
        "saved_bytes": saved,
        "saved_by_kind": saved_by_kind,
        "html_report": html_report_path,
        "validation": validation,
        "has_rpy": has_rpy,
        "report": str(out / "analysis.json"),
        "changelog": str(out / "changelog.json"),
        "warnings": report.warnings,
        "unreferenced": unreferenced,
        "failed": failed,
        "skipped": skipped,
        "remapped": len(remap_map),
        "font_slim_modes": report.font_slim_modes,
        "font_glyph_audit": report.font_glyph_audit,
        "junk": junk,
        "report_dict": d,
    }


# ===========================================================================
# 模式 B 自动流：压缩包直接进，瘦身后再打包成压缩包出
# ===========================================================================

def run_dist_smart(path: str, options: OptimizeOptions,
                   work_root: str, output_dir: str,
                   progress: Progress | None = None,
                   password: str | None = None,
                   cancel: Callable[[], bool] | None = None,
                   sdk: str | None = None) -> dict:
    """输入可以是成品目录，也可以是 zip/7z/rar 压缩包。

    压缩包输入时：解压 -> 定位成品目录 -> 瘦身 -> 重新打包成
    "原名-瘦身版.zip"（放在输出目录）。目录输入时：瘦身 -> 把成品目录
    搬进输出目录（同名），输出目录里一定有可交付的东西。
    """
    p = progress or Progress()
    if not archives.is_archive(path):
        # 审核修复：目录分支也得把取消开关传下去，否则取消按钮失灵
        result = run_dist(path, options, work_root, output_dir, p,
                          cancel=cancel, sdk=sdk)
        # 目录输入同样要交付：否则成品只留在工作副本里，输出目录只有报告
        _deliver_dir(result, path, work_root, output_dir, p)
        return result

    _arc_ext = archives.archive_suffix(path)
    _p_name = Path(path).name
    src_name = _p_name[:-len(_arc_ext)] if _arc_ext and _p_name.lower().endswith(_arc_ext) else Path(path).stem
    extract_dir = str(Path(work_root) / f"{src_name}-解压")
    # 第二波：解压前先删除上次运行残留的同名目录——上次若崩溃在清理前，
    # 残留会被本次扫描混入（重复记账/误打包）；删不掉时改用唯一后缀备用目录，
    # 绝不在脏目录上继续。
    if Path(extract_dir).exists():
        try:
            shutil.rmtree(extract_dir, ignore_errors=False)
        except OSError:
            p.emit("unpack",
                   f"警告：无法删除残留解压目录 {Path(extract_dir).name}"
                   "（可能被其他程序占用），已改用新临时目录继续。")
            extract_dir = str(Path(work_root)
                              / f"{src_name}-解压-{uuid.uuid4().hex[:8]}")
    p.emit("unpack", f"正在解压压缩包 {Path(path).name}……",
           code="unpack_start", params={"name": Path(path).name})
    try:
        archives.extract_archive(path, extract_dir, password)
    except BaseException:
        # 损坏/密码错误时不留半截解压目录：下次运行会把它当残留重建，
        # 白占空间也可能混入扫描。
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise
    try:
        # 审核修复（高-4）：取全部候选成品根——旧版只拿第一个，
        # 多平台发布包（PC+Mac 三合一等）里其余平台被静默丢弃
        dist_roots = archives.find_dist_roots(extract_dir)
    except archives.ArchiveError:
        # F8：压缩包里装的是 APK 而不是成品目录 → 自动转入 APK 安全瘦身。
        # 走保守的同名压缩档（不换格式不签名，不引入运行时钩子）；
        # 想要全力瘦身/签名请用专门的 APK 瘦身入口直接选这个 APK。
        apk_files = [f for f in Path(extract_dir).rglob("*")
                     if f.is_file() and f.suffix.lower() == ".apk"]
        if not apk_files:
            raise
        src_apk = sorted(apk_files, key=lambda f: len(f.parts))[0]
        p.emit("apk", f"压缩包里装的是 APK，自动转入 APK 瘦身：{src_apk.name}",
               code="apk_forward", params={"name": src_apk.name})
        # F8 设计：走保守的同名压缩档（不换格式不签名）——与注释名实相符
        r = apk.slim_apk(str(src_apk), "conservative", progress=p)
        r = dict(r)
        # 审核修复（中-5）：产物不能埋在临时解压目录深处，挪到输出目录
        try:
            import shutil as _sh_apk
            Path(output_dir).mkdir(parents=True, exist_ok=True)
            moved = Path(output_dir) / Path(r["output"]).name
            _sh_apk.move(str(r["output"]), str(moved))
            r["output"] = str(moved)
        except OSError:
            pass
        r["mode"] = "apk"
        r["archive_input"] = path
        r.setdefault("warnings", []).append(
            "压缩包内是 APK：已按安全档瘦身（同名压缩、不换格式、未签名）。"
            "如需最大瘦身（图转 WebP/音转 OGG）或签名安装，"
            "请改用“APK 瘦身”页面直接选择这个 APK。")
        # 第二波：APK 转入分支结束前也清掉解压目录（产物已挪到输出目录）
        shutil.rmtree(extract_dir, ignore_errors=True)
        return r
    if len(dist_roots) > 1:
        names = "；".join(Path(x).name for x in dist_roots)
        raise PipelineError(
            f"压缩包里找到 {len(dist_roots)} 个成品目录（{names}）。"
            "本工具一次只处理一个成品，请把各平台拆开分别瘦身——"
            "否则只会输出其中一个平台，其余内容会丢失。")
    dist_root = dist_roots[0]
    p.emit("unpack", f"已定位成品目录：{Path(dist_root).name}",
           code="unpack_done", params={"name": Path(dist_root).name})

    result = run_dist(dist_root, options, work_root, output_dir, p,
                      cancel=cancel, sdk=sdk, _owned_working_dir=True)

    # 第二波：run_dist 之后的收尾步骤（改名/回包）同样尊重取消
    _check_cancel(cancel)

    # 交付包里的文件夹用原成品目录名，不带时间戳，好认又整洁
    import shutil as _shutil
    proper_name = Path(dist_root).name
    work_root_p = Path(work_root)
    wd = Path(result["working_dir"])
    if wd.parent != work_root_p or wd.name != proper_name:
        target = work_root_p / proper_name
        # 安全修复（2026-11-27）：proper_name 取自压缩包内容，不可信，
        # 绝不能无条件 rmtree。幂等修复（2026-11-28 评审阻断 3）：也不能
        # 一律让位——那样同名输入重跑会得到 MyGame-2，交付目录名开始漂移。
        # 现在只清「本工具自己产出的目录」（本次运行的解压目录/工作副本，
        # 或登记表里记着的上次交付），用户预置的同名目录一律让位。
        claimed = _claim_delivery_dir(
            target, _load_owned_deliveries(work_root_p), [Path(extract_dir)])
        if claimed != target:
            p.emit("repack",
                   f"{target.name} 已存在且不是本工具产出的，"
                   f"为免覆盖已有内容，交付目录改用 {claimed.name}")
            target = claimed
        try:
            wd.rename(target)
        except OSError as e:
            raise PipelineError(
                f"无法把工作目录改名为 {target.name}"
                f"（目标目录可能被其他程序占用）：{e}") from e
        result["working_dir"] = str(target)

    # 瘦身后的成品重新打包；输出沿用输入的压缩包格式与名字，好认
    # v0.18.0（issue #26）：Linux 官方发布包默认是 .tar.bz2，旧版一律回成
    # zip，等于把用户的东西换了壳。现在按 _archive_suffix 还回同格式；
    # 格式拿不准（不认识的组合）时仍回 zip——zip 兼容性最好，是安全默认。
    _check_cancel(cancel)
    in_suffix = archives.archive_suffix(path)
    out_suffix = archives.repack_suffix(in_suffix) if in_suffix else ".zip"
    if in_suffix and out_suffix != in_suffix:
        p.emit("repack",
               f"{in_suffix} 只支持解包、不支持回写，"
               f"交付包改用 {out_suffix} 输出；瘦身内容不变。")
    p.emit("repack", f"正在把瘦身成品重新打包成 {out_suffix}……",
           code="repack_start", params={"ext": out_suffix})
    out_zip = str(Path(output_dir) / f"{src_name}-瘦身版{out_suffix}")
    archives.create_archive(result["working_dir"], out_zip)
    result["archive_output"] = out_zip
    result["archive_input"] = path
    # 标记本次交付目录（归属标记 + 登记表）：下次同名输入重跑时，
    # _claim_delivery_dir 据它认出"这是本工具自己留下的"从而原地复用，
    # 交付目录名不会漂移。必须在回包之后，标记不能进交付包。
    delivered = Path(result["working_dir"])
    if delivered.parent == work_root_p:
        _mark_delivery(work_root_p, delivered)
    # 审核修复（中-6）：回包成功后解压目录不再需要——不清理的话
    # _rtools_work 每次运行都会累积一份全量解压拷贝。
    # 安全修复（2026-11-27）：没有顶层 wrapper 时工作副本会被改名到
    # extract_dir 这个位置，此时删解压目录等于删掉刚产出的工作副本。
    extract_p = Path(extract_dir).resolve()
    work_p = Path(result["working_dir"]).resolve()
    if extract_p != work_p and extract_p not in work_p.parents:
        _shutil.rmtree(extract_dir, ignore_errors=True)
    p.emit("done", f"交付包已生成：{out_zip}",
           code="repack_done", params={"path": out_zip})
    return result


def _find_unreferenced(working_p: Path, loose: list) -> list[str]:
    """在所有编译脚本的原始字节里查找文件名，查不到的视为疑似无引用。

    保守策略，四重排除：
    - 只针对 game/ 目录内的资源（引擎运行时文件一律不碰）；
    - 字体永不标记（常由配置动态指定，误删后果严重）；
    - 图片永不标记（GUI 系统按目录约定动态加载，字面搜索假阳性极高）；
    - 名字太短的不标记（容易误判）。
    因此实际只标记音频/视频类文件，且仅作为报告提示。
    """
    blobs: list[bytes] = []
    for pat in ("*.rpyc", "*.rpymc"):
        for p in working_p.rglob(pat):
            # .rpyc 是 zlib 压缩存储，必须先解压才能搜到文本
            text = charset.read_rpyc_text(p)
            if text:
                blobs.append(text.encode("utf-8", "ignore"))
    # 带源码的成品（或刚反编译过）也必须计入：只搜 rpyc 会把 rpy 里
    # 明确引用的资源误判成无引用，--delete-unreferenced 一开就丢文件。
    for pat in ("*.rpy", "*.rpym"):
        for p in working_p.rglob(pat):
            try:
                text = charset.read_text_robust(p)
            except Exception:
                continue
            if text:
                blobs.append(text.encode("utf-8", "ignore"))
    if not blobs:
        return []

    result = []
    for a in loose:
        rel = a.rel.replace("\\", "/")
        if a.kind in (AssetKind.FONT, AssetKind.IMAGE):
            continue
        top = rel.split("/")[0].lower()
        if top != "game":        # renpy/、lib/ 等引擎目录一律不动
            continue
        name = Path(rel).name.encode("utf-8", "ignore")
        if len(name) < 5:
            continue
        if not any(name in b for b in blobs):
            result.append(rel)
    return result
