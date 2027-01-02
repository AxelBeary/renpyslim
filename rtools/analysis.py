"""只读分析作业：Web 与 CLI 共用的唯一实现。

为什么要有这个模块：分析逻辑（扫描 → 分模式分析 → 字符集 → 字体使用
处数）本来在 `cli.cmd_analyze` 和 `web.app.api_analyze` 里**各写了一份**。
两份都能跑，但它们是两份会各自漂移的口径——实测已经漂了：压缩包输入
在 CLI 走 `find_dist_roots`（多个成品直接拒绝，要求拆包），Web 走
`find_dist_root`（只取第一个，其余平台静默丢弃）；同一条 zip 在 GUI
里被判定为 project、在 CLI 里被判定为 dist。

所以这里把"分析一个输入"整件事收成一个函数，两个入口只负责各自的
外壳（CLI 打 JSON、Web 交给后台线程 + 进度回调）。要改分析口径，
只改这一个文件。
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Callable, Optional

from . import analyzer, archives, charset, cleanup, config, font_guard, scanner
from .config import CharsetOptions
from .models import AnalysisReport, AssetKind
from .refs import RefIndex

# 进度回调签名：(stage, message, code, params)。两个入口都转成自己的
# 表现（CLI 写 stderr、Web 写任务日志），分析逻辑本身不关心。
LogFn = Callable[..., None]


class AnalyzeError(Exception):
    """分析失败（输入不合法、压缩包损坏、多成品未拆包等）。

    与 PipelineError 同等地位：调用方翻译成各自入口的错误形态
    （CLI 的 ok:false JSON、Web 的 job 失败），不属于"意外错误"。
    """


def _noop_log(stage: str, message: str, code: str = "",
              params: Optional[dict] = None) -> None:
    pass


def detect_mode(path: Path) -> str:
    """工程有 .rpy 源码脚本，成品只有编译后的 .rpyc，以此区分。"""
    game = Path(path) / "game"
    if game.is_dir() and any(game.rglob("*.rpy")):
        return "project"
    return "dist"


def _pick_dist_root(cleanup_dir: str) -> Path:
    """从解压目录里挑出唯一的成品根；多个成品一律拒绝。

    CLI 早就这么做（"本工具一次只处理一个成品，请把各平台拆开"），
    Web 旧版只取第一个、其余平台静默丢弃——同一份输入两个入口给出
    不同结果，属于必须消除的口径分叉。
    """
    roots = archives.find_dist_roots(cleanup_dir)
    if len(roots) > 1:
        names = "；".join(Path(x).name for x in roots)
        raise AnalyzeError(
            f"压缩包里找到 {len(roots)} 个成品目录（{names}）。"
            "本工具一次只分析一个成品，请把各平台拆开分别分析。")
    return Path(roots[0])


def _analyze_project(game: Path, progress) -> tuple[AnalysisReport, str]:
    """工程模式：扫描 + 分析 + 字符集 + 字体使用处数。

    返回 (报告, 可打印字符清单)。CLI 与 Web 用同一份清单，
    不再各算一遍（旧版只有 CLI 产出它，Web 单独拼字符串）。
    """
    scan_log = lambda i, t, n: progress("scan", f"扫描资源 {i}/{t}：{n}",
                                        "scan_progress",
                                        {"i": i, "total": t, "name": n})
    assets = scanner.scan_assets(str(game), probe=True, progress=scan_log,
                                 cancel=_cancel_of(progress))
    report = analyzer.analyze(assets, str(game), "project")
    progress("analyze", "正在提取字符集…", "charset_start")
    cs_opts = CharsetOptions()
    buckets, tag_buckets, tainted_keys, dyn_files = charset.scan_charset_tables(
        str(game))
    chars, warns = charset.merge_charset(buckets, dyn_files, cs_opts)
    report.warnings.extend(warns)
    report.charset_size = len(chars)
    report.languages = charset.detect_languages(str(game))

    # 字体使用处数与缺字对账：与优化路径共用同一份计划与保护规则
    try:
        project_cfg = config.load_project_config(str(game.parent))
    except ValueError as exc:
        raise AnalyzeError(f"项目配置 renpyslim.toml 无效：{exc}") from exc
    ref_index = RefIndex(str(game), (a.rel for a in assets))
    fonts = [a for a in assets if a.kind == AssetKind.FONT]
    todo_fonts = [a for a in fonts if not project_cfg.is_excluded(a.rel)]
    # 全部字体（含被 exclude 的）都保留在 font_usage 中供调用方查阅
    report.font_usage, usage_warns = cleanup.font_usage_report(ref_index, fonts)
    report.warnings.extend(usage_warns)

    # 实际脚本字符集（不含默认回退保底集）：防止“项目根本没用到的回退字符”让缺字闸门误报
    script_chars: set[str] = set()
    for b_chars in buckets.values():
        script_chars |= b_chars

    for a in todo_fonts:
        is_icon, _icon_reason, prof = font_guard.classify_font(
            a.path, rel=a.rel, ref_index=ref_index, scanned_chars=chars)
        if is_icon:
            continue
        if prof is None:
            report.unreadable_fonts.append(a.rel)
            report.warnings.append(
                f"{a.rel}：无法解析字体文件，未能完成缺字检查。")
            continue
        scope = report.font_usage.get(a.rel, {}).get("langs")
        scope_set = set(scope) if scope is not None else None
        slim_chars, plan_mode = charset.plan_font_charset(
            a.rel, chars, buckets, tag_buckets, scope_set,
            ref_index, cs_opts, tainted_keys)
        if (plan_mode in ("precise", "lang_scoped")
                and cleanup.compiled_font_ref_mismatch(str(game), a.rel)):
            slim_chars = chars
        used_chars = slim_chars & script_chars
        miss = charset.find_missing_glyphs(a.path, used_chars)
        if miss:
            report.missing_glyphs[a.rel] = miss
            report.warnings.append(
                f"{a.rel}：脚本用到了 {len(miss)} 个该字体里没有的字，"
                f"如「{''.join(miss[:12])}」等——这些字会显示方框（除非配置了回退字体），"
                "与瘦身无关，瘦身前就存在。")

    # 跨平台大小写一致性体检（Windows 不报错，Linux/Mac/Android 直接崩溃）
    mismatches = analyzer.find_case_mismatches(str(game), ref_index)
    if mismatches:
        report.case_mismatch_total = len(mismatches)
        report.case_mismatches = [
            {"ref": m["referenced"], "actual": m["actual"],
             "script": m["script"], "line": m["line"]}
            for m in mismatches[:100]
        ]
        samples = "、".join(
            f"{m['referenced']} ≠ {m['actual']}" for m in mismatches[:3]
        )
        report.warnings.append(
            f"检测到 {len(mismatches)} 处脚本引用与磁盘文件名大小写不一致"
            f"（{samples}）。Windows 可正常跑，打包给 Linux / Mac / Android 必崩，"
            "建议尽早修正。")

    charlist = "".join(sorted(c for c in chars if charset.is_text_char(c)))
    return report, charlist


def _analyze_dist(path: Path, progress, extract_scripts: bool, *,
                  max_image_dim: int = 0,
                  videos: bool = False) -> AnalysisReport:
    """成品模式：散落资源 + 封包内资源，全程只读且零封包落盘。

    封包内资源直接从 RPA 索引与头部字节流分析（不再把 GB 级封包解出到临时目录）；
    同时检查封包内是否含 .rpyc/.rpymc，避免全封包成品误报“未找到编译脚本”。
    """
    del extract_scripts  # 只读分析不落盘解包，保留参数签名兼容既有调用方
    scan_log = lambda i, t, n: progress("scan", f"扫描资源 {i}/{t}：{n}",
                                        "scan_progress",
                                        {"i": i, "total": t, "name": n})
    loose = scanner.scan_assets(str(path), probe=True, progress=scan_log,
                                cancel=_cancel_of(progress))
    packed, has_rpyc_in_rpa = scanner.scan_rpa_metadata(
        str(path), probe=True, progress=scan_log, cancel=_cancel_of(progress))
    report = analyzer.analyze(loose + packed, str(path), "dist",
                              max_image_dim=max_image_dim, videos=videos)
    report.languages = charset.detect_languages(str(path))
    # 防误用：散文件与 RPA 封包里都找不到编译脚本，很可能选错了目录
    has_loose_rpyc = any(
        f.suffix.lower() in (".rpyc", ".rpymc")
        for f in scanner.iter_files(path)
    )
    if not has_loose_rpyc and not has_rpyc_in_rpa:
        report.warnings.insert(
            0, "这个目录里没找到 .rpyc 编译脚本，看起来不像已打包的成品。"
               "请确认选的是解压后含 exe 和 game 文件夹的那个目录；"
               "如果你选的其实是工程目录，请切到左边的「超级打包器」标签。")
    return report


def _cancel_of(progress) -> Optional[Callable[[], bool]]:
    """进度回调对象自带的取消探针（Web 有、CLI 没有）。"""
    return getattr(progress, "cancel", None)


def analyze_input(path: str, mode: Optional[str] = None,
                  password: Optional[str] = None,
                  progress=None, *, max_image_dim: int = 0,
                  videos: bool = False) -> dict:
    """分析一个输入（工程目录 / 成品目录 / 压缩包），返回结果 dict。

    path     要分析的路径（.apk 请走 apk.analyze_apk，不经过这里）
    mode     显式模式 project / dist；None 表示自动判断。压缩包输入
             一律按成品（dist）处理——包内可能带源码，但输入形态是
             发布包，口径必须与 optimize 一致（AGENTS「压缩包一律按
             成品处理」）。
    password 压缩包密码
    progress 进度回调 (stage, message, code, params)；也用它携带
             取消探针（progress.cancel），Web 的取消按钮因此生效

    返回 {"mode": ..., "report": {...}, ["charlist": ...]}。
    失败抛 AnalyzeError（输入问题）或原样上抛其它异常。
    """
    raw_path = Path(path)
    if not raw_path.exists():
        raise AnalyzeError(f"路径不存在：{path}")

    progress = progress or _noop_log
    cleanup_dir: Optional[str] = None
    try:
        target = raw_path
        archive_input = archives.is_archive(str(raw_path))
        if archive_input:
            progress("unpack", f"正在解压压缩包 {raw_path.name}…",
                     "unpack_start", {"name": raw_path.name})
            cleanup_dir = tempfile.mkdtemp(prefix="rtools_unpack_")
            try:
                archives.extract_archive(str(raw_path), cleanup_dir, password)
                target = _pick_dist_root(cleanup_dir)
            except archives.ArchiveError as exc:
                raise AnalyzeError(str(exc)) from exc
            progress("unpack", f"已定位成品目录：{target.name}",
                     "unpack_done", {"name": target.name})

        if archive_input:
            # 压缩包一律 dist；显式传 project 只警告，不改行为
            if mode and mode != "dist":
                progress("warn",
                         f"{raw_path.name} 是压缩包，按成品（dist）分析，"
                         f"--mode {mode} 不适用，已自动改用 dist。",
                         "mode_corrected", {"from": mode, "to": "dist"})
            mode = "dist"
        elif not mode:
            mode = detect_mode(target)

        progress("analyze", f"扫描 {raw_path.name}（{mode} 模式）",
                 "analyze_start", {"mode": mode})
        if mode == "project":
            if not (target / "game").is_dir():
                raise AnalyzeError(f"{path} 缺少 game 目录，不是有效工程")
            report, charlist = _analyze_project(target / "game", progress)
            progress("done", "分析完成", "analyze_done")
            return {"mode": "project", "report": report.to_dict(),
                    "charlist": charlist}

        report = _analyze_dist(target, progress, extract_scripts=True,
                                max_image_dim=max_image_dim, videos=videos)
        progress("done", "分析完成", "analyze_done")
        return {"mode": "dist", "report": report.to_dict()}
    finally:
        if cleanup_dir:
            shutil.rmtree(cleanup_dir, ignore_errors=True)
