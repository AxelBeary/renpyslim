"""音频优化：通过 FFmpeg 转 OGG / 重编码。"""
from __future__ import annotations

import functools
import uuid
from pathlib import Path
from typing import Optional

from . import toolpath
from .image_optimizer import OptimizeResult
from .procutil import TaskCancelled, check_cancelled, run_quiet


def find_ffmpeg() -> Optional[str]:
    """按统一口径找 ffmpeg：PATH -> App Paths -> 程序旁 bin -> 常见安装位。"""
    return toolpath.find_ffmpeg()


@functools.lru_cache(maxsize=1)
def _encoder_listing() -> str:
    """`ffmpeg -encoders` 的输出（找不到 ffmpeg 或调用失败时为空串）。"""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return ""
    try:
        proc = run_quiet([ffmpeg, "-hide_banner", "-encoders"],
                         capture_output=True, timeout=60)
    except Exception:
        return ""
    return (proc.stdout or b"").decode("utf-8", "replace")


def has_vorbis_encoder() -> bool:
    """当前 FFmpeg 是否带 libvorbis 编码器。

    不是所有 FFmpeg 都有：macOS 的 Homebrew ffmpeg（9.1 实测）只带 opus/lame，
    没有 libvorbis——此时 `-c:a libvorbis` 会以 Unknown encoder 失败，OGG
    相关任务全灭。调用方据此给可执行的提示，测试据此跳过（环境不具备，
    而不是代码坏了）。
    """
    return "libvorbis" in _encoder_listing()


def has_opus_encoder() -> bool:
    """当前 FFmpeg 是否带 libopus 编码器。"""
    return "libopus" in _encoder_listing()


def clear_encoder_cache() -> None:
    """清掉 ffmpeg 编码器探测缓存：一键装好 FFmpeg 后必须调用，
    否则进程内仍沿用安装前的空结果（界面显示就绪、任务却说没有 FFmpeg）。"""
    _encoder_listing.cache_clear()


def opus_bitrate_for_preset(preset_name: str,
                            override: Optional[int] = None,
                            channels: int = 0) -> int:
    """按档位计算 Opus 目标码率（kbps）；单声道时进一步收紧。"""
    if override and int(override) > 0:
        br = int(override)
    else:
        br = {"conservative": 96, "balanced": 64, "aggressive": 48}.get(
            preset_name, 64)
    if channels == 1:
        br = max(32, int(round(br * 0.75)))
    return br


def convert_audio(src: str, dst: str, bitrate_k: int, *,
                  channels: int = 0, voice_mode: bool = False) -> OptimizeResult:
    """转码音频（如 WAV/MP3/FLAC/M4A -> OGG/Opus）。三态返回（见 OptimizeResult）：
    成功 ok；压完没变小归 skipped；FFmpeg 出错等真错误归 failed。"""
    ext = Path(dst).suffix.lower() or ".ogg"
    return _transcode(src, dst, bitrate_k, ext=ext,
                      channels=channels, voice_mode=voice_mode)


def reencode_audio(src: str, dst: str, bitrate_k: int, *,
                   channels: int = 0, voice_mode: bool = False) -> OptimizeResult:
    """同格式重编码（模式 B 用：保持扩展名不变，只压体积）。"""
    ext = Path(src).suffix.lower()
    return _transcode(src, dst, bitrate_k, ext=ext,
                      channels=channels, voice_mode=voice_mode)


_VOICE_DIRS = frozenset({"voice", "voices", "vo", "dub", "dubbing", "seiyuu", "cv"})


def is_voice_path(rel: str) -> bool:
    """按目录段识别对白语音（audio/voice/、vo/ 等），排除文件名误匹配。"""
    parts = [seg.lower() for seg in rel.replace("\\", "/").split("/")[:-1] if seg]
    return any(seg in _VOICE_DIRS for seg in parts)


def _vorbis_codec_args(bitrate_k: int) -> list[str]:
    """Vorbis 动态质量档（VBR）：同听感下比固定平均码率更省体积。"""
    if bitrate_k >= 192:
        q = "6"
    elif bitrate_k >= 128:
        q = "4"
    else:
        q = "2"
    return ["-c:a", "libvorbis", "-q:a", q]


def _transcode(src: str, dst: str, bitrate_k: int, ext: str, *,
               channels: int = 0, voice_mode: bool = False) -> OptimizeResult:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("找不到 FFmpeg，无法处理音频。请安装 FFmpeg 或放入 bin 目录。")

    if ext == ".ogg" and not has_vorbis_encoder():
        # 别让用户对着 Unknown encoder 的输出猜：这是环境缺编码器，
        # 不是文件坏了（macOS 的 Homebrew ffmpeg 默认不带 libvorbis）。
        return OptimizeResult(
            status="failed",
            reason="当前 FFmpeg 没有 libvorbis 编码器，无法输出 OGG"
                   "（macOS 的 Homebrew ffmpeg 默认不带 libvorbis）。"
                   "请换用带 libvorbis 的 FFmpeg 构建。")
    if ext == ".opus" and not has_opus_encoder():
        return OptimizeResult(
            status="failed",
            reason="当前 FFmpeg 没有 libopus 编码器，无法输出 Opus。")

    src_p, dst_p = Path(src), Path(dst)
    # 审核修复（高-3）：tmp 名带随机后缀——a.wav→a.ogg 的转换 job 与
    # a.ogg 原地重编码 job 曾共用同一 tmp 名，并行下互踩
    tmp = dst_p.with_name(f"{dst_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp{ext}")

    try:
        old_size = src_p.stat().st_size
        if ext == ".ogg":
            codec_args = _vorbis_codec_args(bitrate_k)
        elif ext == ".opus":
            codec_args = ["-vn", "-c:a", "libopus", "-b:a", f"{bitrate_k}k",
                          "-vbr", "on", "-application",
                          "voip" if voice_mode else "audio"]
        else:
            codec_args = ["-b:a", f"{bitrate_k}k"]
        if channels in (1, 2):
            codec_args = [*codec_args, "-ac", str(channels)]

        # 单线程是有意为之：libvorbis/libmp3lame 编码器天生不支持多线程，
        # 音频提速靠 _run_jobs 的多 worker 并行（最多 16 路），不靠单任务多线程
        cmd = [ffmpeg, "-y", "-v", "error", "-threads", "1",
               "-i", str(src_p), *codec_args, str(tmp)]
        proc = run_quiet(cmd, capture_output=True, timeout=600)
        if proc.returncode != 0 or not tmp.exists():
            tmp.unlink(missing_ok=True)
            err = proc.stderr.decode("utf-8", "replace").strip() if proc.stderr else ""
            return OptimizeResult(
                status="failed",
                reason=f"FFmpeg 转码失败（退出码 {proc.returncode}）{err[:200]}")

        new_size = tmp.stat().st_size
        if new_size >= old_size:
            tmp.unlink(missing_ok=True)
            return OptimizeResult(status="skipped",
                                  reason="已是最优，压不出更小")

        check_cancelled()        # 落盘前的协作式取消检查（issue #39）
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dst_p)
        return OptimizeResult(status="ok", path=str(dst_p),
                              old_size=old_size, new_size=new_size)
    except TaskCancelled:
        # 取消不是失败：临时文件清掉后原样上抛，别被下面归成 failed
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return OptimizeResult(status="failed", reason=str(e))


def check_opus_engine_compat(version_tuple: Optional[tuple[int, ...]]) -> bool:
    """Opus 引擎版本门控（fail-closed）：确认 Ren'Py >= 7.4 才放行，未知版本返回 False。"""
    if not version_tuple or len(version_tuple) < 2:
        return False
    return (version_tuple[0], version_tuple[1]) >= (7, 4)


def optimize_audio_opus(src: str, dest: str, *, bitrate_k: int = 48,
                        channels: int = 0, voice_mode: bool = False) -> OptimizeResult:
    """使用 FFmpeg libopus 转码为 .opus（严格遵守没变小不替换，支持取消检查点）。"""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return OptimizeResult(status="failed", ok=False, reason="no_ffmpeg")
    if not has_opus_encoder():
        return OptimizeResult(
            status="failed", ok=False,
            reason="当前 FFmpeg 没有 libopus 编码器，无法输出 Opus。")
    src_p, dest_p = Path(src), Path(dest)
    tmp = dest_p.with_name(
        f"{dest_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp.opus")
    try:
        old_size = src_p.stat().st_size
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
               "-threads", "1", "-i", str(src_p),
               "-vn", "-c:a", "libopus", "-b:a", f"{bitrate_k}k", "-vbr", "on",
               "-application", "voip" if voice_mode else "audio"]
        if channels in (1, 2):
            cmd += ["-ac", str(channels)]
        cmd.append(str(tmp))
        proc = run_quiet(cmd, capture_output=True, timeout=600)
        if proc.returncode != 0 or not tmp.exists():
            tmp.unlink(missing_ok=True)
            err = proc.stderr.decode("utf-8", "replace").strip() if proc.stderr else ""
            return OptimizeResult(
                status="failed", ok=False,
                reason=f"FFmpeg Opus 转码失败（退出码 {proc.returncode}）{err[:200]}")
        new_size = tmp.stat().st_size
        if new_size >= old_size:
            tmp.unlink(missing_ok=True)
            return OptimizeResult(
                status="skipped", ok=False, skipped=True,
                reason="已是最优，压不出更小")
        check_cancelled()
        dest_p.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dest_p)
        return OptimizeResult(
            status="ok", ok=True, path=str(dest_p),
            old_size=old_size, new_size=new_size)
    except TaskCancelled:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return OptimizeResult(status="failed", ok=False, reason=str(e))
