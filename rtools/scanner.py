"""扫描器：遍历工程或成品目录，收集资源文件清单与元数据。

扫描分两步：先快速数出有多少资源（给进度条一个总数），
再逐个读取元数据并汇报进度。所有外部程序调用静默无窗口。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Iterator, Optional

from .models import (
    AssetInfo, AssetKind, SKIP_DIRS, kind_of,
    IMAGE_EXTS, AUDIO_EXTS, VIDEO_EXTS, FONT_EXTS,
)
from .procutil import run_quiet
from .utils import safe_join
from . import rpa
from .pillow_guard import install_pillow_guard
from . import toolpath

ASSET_EXTS = IMAGE_EXTS | AUDIO_EXTS | VIDEO_EXTS | FONT_EXTS

# 字符集提取关心的脚本/文本扩展名（封包里属 OTHER，不会被当资源登记）
SCRIPT_EXTRACT_EXTS = {".rpyc", ".rpymc", ".rpy", ".txt"}

_ffprobe_cache: Optional[str] = None
_ffprobe_looked = False


def find_ffprobe() -> Optional[str]:
    """按顺序找 ffprobe：PATH -> 程序旁 bin 目录（与 find_ffmpeg 同目录）。

    找不到返回 None；结果模块级缓存（惰性查找，避免逐文件重复 which）。
    """
    global _ffprobe_cache, _ffprobe_looked
    if _ffprobe_looked:
        return _ffprobe_cache
    _ffprobe_cache = toolpath.find_ffprobe()
    _ffprobe_looked = True
    return _ffprobe_cache


def clear_tool_cache() -> None:
    """清掉 ffprobe 路径缓存：一键装好 FFmpeg 后调用，让扫描立即用上新工具。"""
    global _ffprobe_cache, _ffprobe_looked
    _ffprobe_cache = None
    _ffprobe_looked = False


# 进度回调签名：fn(已完成数, 总数, 当前文件相对路径)
ScanProgress = Optional[Callable[[int, int, str], None]]


class ScanCancelled(Exception):
    """扫描被用户取消。"""


def _progress_step(total: int) -> int:
    """小项目逐个报、大项目抽样报，兼顾实时感与性能。"""
    if total <= 50:
        return 1
    if total <= 500:
        return 5
    return 20


def _probe_media(path: str) -> tuple[Optional[float], Optional[int]]:
    """用 ffprobe 读取时长和音频码率；不可用时返回 (None, None)。"""
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None, None
    try:
        out = run_quiet(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, timeout=30,
        )
        data = json.loads(out.stdout.decode("utf-8", "replace"))
        duration = None
        bitrate = None
        fmt = data.get("format", {})
        if fmt.get("duration"):
            duration = float(fmt["duration"])
        for s in data.get("streams", []):
            if s.get("codec_type") == "audio" and s.get("bit_rate"):
                bitrate = int(int(s["bit_rate"]) / 1000)
                break
        # 审核修复：部分容器（如 WAV）流级没有 bit_rate，回退到容器级，
        # 否则码率探测永远为 None，降码率判断全被跳过
        if bitrate is None and fmt.get("bit_rate"):
            bitrate = int(int(fmt["bit_rate"]) / 1000)
        return duration, bitrate
    except Exception:
        return None, None


def _image_size(path: str) -> tuple[Optional[int], Optional[int]]:
    try:
        from PIL import Image
        install_pillow_guard()
        with Image.open(path) as im:
            return im.width, im.height
    except Exception:
        return None, None


def _image_size_bytes(data: bytes) -> tuple[Optional[int], Optional[int]]:
    import io
    try:
        from PIL import Image
        install_pillow_guard()
        with Image.open(io.BytesIO(data)) as im:
            return im.width, im.height
    except Exception:
        return None, None


def _ogg_nominal_bitrate_kbps(header: bytes) -> Optional[int]:
    """从 Ogg Vorbis 识别头直接读标称码率（kbps），无需落盘或起 ffprobe。"""
    import struct
    idx = header.find(b"\x01vorbis")
    if idx < 0 or idx + 24 > len(header):
        return None
    try:
        version, _ch, _sr, _bmax, bnom = struct.unpack_from("<IBIii", header, idx + 7)
    except struct.error:
        return None
    if version == 0 and bnom > 0:
        return bnom // 1000
    return None


def _probe_media_batch(infos: list[AssetInfo],
                       cancel: Optional[Callable[[], bool]] = None) -> None:
    """对多条音频/视频并发执行 ffprobe，减少数百次外部进程串行等待。"""
    targets = [info for info in infos
               if info.path and info.kind in (AssetKind.AUDIO, AssetKind.VIDEO)]
    if not targets or not find_ffprobe():
        return
    if len(targets) == 1:
        if cancel and cancel():
            raise ScanCancelled()
        targets[0].duration, targets[0].bitrate = _probe_media(targets[0].path)
        return
    import os
    from concurrent.futures import ThreadPoolExecutor

    max_workers = min(8, os.cpu_count() or 4, len(targets))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [(info, pool.submit(_probe_media, info.path)) for info in targets]
        for info, fut in futs:
            if cancel and cancel():
                for _, f in futs:
                    f.cancel()
                raise ScanCancelled()
            try:
                info.duration, info.bitrate = fut.result()
            except Exception:
                info.duration, info.bitrate = None, None


def iter_files(root: Path) -> Iterator[Path]:
    """递归遍历目录，跳过缓存类目录与符号链接/Windows junction（不跟随）。"""
    import os
    from .archives import is_link_or_junction

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and not is_link_or_junction(dp / d)
        ]
        for fn in filenames:
            p = dp / fn
            if is_link_or_junction(p):
                continue
            yield p


def scan_assets(root: str, probe: bool = True,
                progress: ScanProgress = None,
                cancel: Optional[Callable[[], bool]] = None) -> list[AssetInfo]:
    """扫描散落的资源文件。probe=True 时读取图片尺寸/音视频元数据。"""
    root_p = Path(root)
    candidates = []
    for p in iter_files(root_p):
        kind = kind_of(p.suffix.lower())
        if kind != AssetKind.OTHER:
            candidates.append((p, kind))

    total = len(candidates)
    step = _progress_step(total)
    results: list[AssetInfo] = []
    for i, (p, kind) in enumerate(candidates, start=1):
        if cancel and cancel():
            raise ScanCancelled()
        rel = p.relative_to(root_p).as_posix()
        if progress and (i % step == 1 or i == total):
            progress(i, total, rel)
        try:
            size = p.stat().st_size
        except OSError:
            continue
        info = AssetInfo(path=str(p), rel=rel, kind=kind, size=size)
        if probe and kind == AssetKind.IMAGE:
            info.width, info.height = _image_size(str(p))
        results.append(info)
    if probe:
        _probe_media_batch(results, cancel=cancel)
    return results


def scan_rpa_metadata(root: str, probe: bool = True,
                      progress: ScanProgress = None,
                      cancel: Optional[Callable[[], bool]] = None
                      ) -> tuple[list[AssetInfo], bool]:
    """零落盘只读扫描 RPA 封包元数据（供只读分析用，绝不把 GB 级封包解出到磁盘）。

    返回 (资产列表, 封包内是否含 .rpyc/.rpymc 编译脚本)。
    图片尺寸直接从内存读头部探测，OGG 码率直接解析 Vorbis 识别头。
    """
    root_p = Path(root)
    rpa_files = [p for p in iter_files(root_p) if p.suffix.lower() == ".rpa"]
    archives: list[tuple[Path, rpa.RpaArchive]] = []
    plan: list[tuple[Path, rpa.RpaArchive, str]] = []
    has_rpyc = False
    try:
        for p in rpa_files:
            try:
                arc = rpa.RpaArchive(str(p))
            except rpa.RpaError:
                continue
            archives.append((p, arc))
            for name in arc.names():
                ext = Path(name).suffix.lower()
                if ext in (".rpyc", ".rpymc"):
                    has_rpyc = True
                if kind_of(ext) != AssetKind.OTHER:
                    plan.append((p, arc, name))

        total = len(plan)
        step = _progress_step(total)
        results: list[AssetInfo] = []
        for i, (p, arc, name) in enumerate(plan, start=1):
            if cancel and cancel():
                raise ScanCancelled()
            if progress and (i % step == 1 or i == total):
                progress(i, total, f"{p.stem}/{name}")
            ext = Path(name).suffix.lower()
            kind = kind_of(ext)
            sz = arc.size(name)
            info = AssetInfo(
                path="", rel=name, kind=kind, size=sz,
                in_rpa=True, rpa_name=p.name,
            )
            if probe:
                if kind == AssetKind.IMAGE:
                    try:
                        hdr = arc.read_prefix(name, 65536)
                        w, h = _image_size_bytes(hdr)
                        if w is None and sz <= 8 * 1024 * 1024:
                            w, h = _image_size_bytes(arc.read(name))
                        info.width, info.height = w, h
                    except rpa.RpaError:
                        pass
                elif kind == AssetKind.AUDIO and ext == ".ogg":
                    try:
                        info.bitrate = _ogg_nominal_bitrate_kbps(
                            arc.read_prefix(name, 256))
                    except rpa.RpaError:
                        pass
            results.append(info)
        return results, has_rpyc
    finally:
        for _, arc in archives:
            arc.close()


def scan_rpa_assets(root: str, extract_dir: str, probe: bool = True,
                    progress: ScanProgress = None,
                    cancel: Optional[Callable[[], bool]] = None,
                    extract_scripts: bool = False,
                    extract_filter: Optional[Callable[[str, AssetKind, int], bool]] = None,
                    root_names: set[str] | None = None,
                    ) -> list[AssetInfo]:
    """扫描成品目录内的 RPA 封包，把封包里的资源解出到 extract_dir 并登记。

    返回的 AssetInfo.rel 使用封包内路径（即游戏内引用路径）。
    extract_scripts=True 时一并解出脚本/文本条目（不登记为资源）：
    成品模式字符集提取需要它们，否则脚本封在 rpa 里时扫不到
    实际使用字符，字体会被剃成保底集。（审核修复）
    root_names 可接收封包根目录文件名，用于检测注入文件重名。
    extract_filter 可按 (rel, kind, size) 选择性跳过本次不会优化的条目
    （如未开启视频压缩时跳过 GB 级视频解盘），未解出条目仍按元数据登记。
    """
    root_p = Path(root)
    extract_p = Path(extract_dir)

    rpa_files = [p for p in iter_files(root_p) if p.suffix.lower() == ".rpa"]
    archives: list[tuple[Path, rpa.RpaArchive]] = []
    plan: list[tuple[Path, rpa.RpaArchive, str]] = []   # (rpa路径, 封包, 内部名)
    try:
        for p in rpa_files:
            try:
                arc = rpa.RpaArchive(str(p))
            except rpa.RpaError:
                continue
            archives.append((p, arc))
            for name in arc.names():
                if root_names is not None and "/" not in name and "\\" not in name:
                    root_names.add(name.casefold())
                ext = Path(name).suffix.lower()
                if kind_of(ext) != AssetKind.OTHER:
                    plan.append((p, arc, name))
                elif extract_scripts and ext in SCRIPT_EXTRACT_EXTS:
                    # 只解出不登记；同名互覆无妨（字符集收集不怕重）
                    out = safe_join(extract_p / p.stem, name)
                    if out is None:
                        continue
                    out.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        arc.extract(name, str(out))
                    except rpa.RpaError:
                        continue

        total = len(plan)
        step = _progress_step(total)
        results: list[AssetInfo] = []
        for i, (p, arc, name) in enumerate(plan, start=1):
            if cancel and cancel():
                raise ScanCancelled()
            if progress and (i % step == 1 or i == total):
                progress(i, total, f"{p.stem}/{name}")
            ext = Path(name).suffix.lower()
            kind = kind_of(ext)
            sz = arc.size(name)
            if extract_filter is not None and not extract_filter(name, kind, sz):
                # 本次流程不会处理的条目（例如未开启视频压缩时的视频）跳过落盘，
                # 只按元数据登记以保留完整分析报告与总大小统计。
                info = AssetInfo(
                    path="", rel=name, kind=kind, size=sz,
                    in_rpa=True, rpa_name=p.name,
                )
                if probe and kind == AssetKind.IMAGE:
                    try:
                        hdr = arc.read_prefix(name, 65536)
                        w, h = _image_size_bytes(hdr)
                        if w is None and sz <= 8 * 1024 * 1024:
                            w, h = _image_size_bytes(arc.read(name))
                        info.width, info.height = w, h
                    except rpa.RpaError:
                        pass
                results.append(info)
                continue
            # 审核修复：封包内路径来自不可信输入，净化后再落盘（防 zip-slip）
            out = safe_join(extract_p / p.stem, name)
            if out is None:
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            try:
                arc.extract(name, str(out))
            except rpa.RpaError:
                continue
            info = AssetInfo(
                path=str(out), rel=name, kind=kind,
                size=out.stat().st_size,
                in_rpa=True, rpa_name=p.name,
            )
            if probe and kind == AssetKind.IMAGE:
                info.width, info.height = _image_size(str(out))
            results.append(info)
        if probe:
            _probe_media_batch(results, cancel=cancel)
        return results
    finally:
        for _, arc in archives:
            arc.close()
