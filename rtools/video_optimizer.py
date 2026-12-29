"""视频压缩（BACKLOG B7，实验性，默认关闭）。

只做同名同格式重编码（mp4 仍 mp4、webm 仍 webm），不改文件名、
不换容器——工程与成品两种模式都安全。音频流原样保留。

编码选择依据 Ren'Py 官方文档（renpy.org/doc/html/movie.html，
2026-08-17 研究确认）——引擎内置 FFmpeg 支持的视频编码为：
AV1 / VP9 / VP8 / Theora / MPEG-4 part 2(Xvid/DivX) / MPEG-2 / MPEG-1；
官方**明确不支持 H.264 解码（和 AAC）**，H.264+MP4 组合仅在 Web
平台靠浏览器解码侥幸能放。因此本模块的安全原则是"同编码重编"：
先用 ffprobe 探测原视频编码，只有原编码在官方支持清单内才重编，
且 mp4 分支仅当原本就是 H.264 时才按 H.264 重编（不新增风险），
其余情况（如 HEVC/Xvid 的 mp4）一律不动并给出警告。
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Optional

from .audio_optimizer import find_ffmpeg
from .config import DEFAULT_PRESET
from .image_optimizer import OptimizeResult
from .procutil import TaskCancelled, check_cancelled, run_quiet

# 档位 → CRF（越大越省、画质越低）
CRF_BY_PRESET = {"conservative": 23, "balanced": 28, "aggressive": 32}
VP9_CRF_BY_PRESET = {"conservative": 30, "balanced": 34, "aggressive": 38}
# 审核修复（中-20）：.ogv 走 Ogg 容器，ffmpeg 的 ogg muxer 没有
# vp9 codec tag，必须用 theora（-q:v 越大画质越好，0~10）
THEORA_Q_BY_PRESET = {"conservative": 8, "balanced": 6, "aggressive": 4}
# AV1（SVT-AV1）：官方支持且官方推荐，同 CRF 比 VP9 再省 30% 左右；
# 但仅 Ren'Py 8.0+ 构建的游戏能放，故作为实验选项（用户拍板可自选）
AV1_CRF_BY_PRESET = {"conservative": 30, "balanced": 34, "aggressive": 38}
# 用户拍板放开多核：视频任务并发少而单个文件大，每个给一半核心
# （旧版 -threads 1，几百 MB webm 单线程编码必超时）
# 流水线本身已经 14 路并发，单个 ffmpeg 再吃满核只会互相抢；小视频 4 线程就到头了
#
# 2026-12-11 修正：原先按 cpu//6 取值、最小 1 线程，在 2 核的 CI runner 上
# 算成 1——单线程 VP9 编码慢到不划算，也踩红了钉住下限的老测试
# （test_video_threads_scale_with_cores）。改成按核心数分档：
# 始终 ≥2 路、≤4 路，中间线性取。多核机器上仍不会让单个 ffmpeg 抢走流水线资源。
def _video_threads() -> int:
    cores = os.cpu_count() or 4
    if cores <= 4:
        return 2
    if cores <= 8:
        return 3
    return 4


_V_THREADS = _video_threads()

# Ren'Py 官方支持清单内的视频编码（webm/mkv 容器常见取值）
_WEBM_SAFE_CODECS = {"vp9", "vp8", "av1"}


def probe_video_codec(path: str) -> Optional[str]:
    """用 ffprobe 探测视频流的编码名（如 h264/vp9/hevc），失败返回 None。"""
    from .scanner import find_ffprobe
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None
    try:
        proc = run_quiet(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-select_streams", "v:0",
             "-show_entries", "stream=codec_name", path],
            capture_output=True, timeout=30)
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
        streams = data.get("streams") or []
        return streams[0].get("codec_name") if streams else None
    except Exception:
        return None


def probe_audio_stream(path: str) -> Optional[dict]:
    """用 ffprobe 探测视频内首条音轨的编码与码率，失败或无音轨返回 None。"""
    from .scanner import find_ffprobe
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None
    try:
        proc = run_quiet(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-select_streams", "a:0",
             "-show_entries", "stream=codec_name,bit_rate", path],
            capture_output=True, timeout=30)
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
        streams = data.get("streams") or []
        if not streams:
            return None
        st = streams[0]
        br_raw = st.get("bit_rate")
        try:
            br = int(br_raw) if br_raw is not None else None
        except (TypeError, ValueError):
            br = None
        return {"codec_name": st.get("codec_name"), "bit_rate": br}
    except Exception:
        return None


def _probe_av_streams(path: str) -> tuple[Optional[str], Optional[dict]]:
    """一次 ffprobe 调用同时读取首条视频流编码与首条音轨信息，省去重复启动子进程。"""
    from .scanner import find_ffprobe
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None, None
    try:
        proc = run_quiet(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-show_entries", "stream=codec_type,codec_name,bit_rate", path],
            capture_output=True, timeout=30)
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
        streams = data.get("streams") or []
    except Exception:
        return None, None
    v_codec = None
    a_info = None
    for st in streams:
        ctype = st.get("codec_type")
        if ctype == "video" and v_codec is None:
            v_codec = st.get("codec_name")
        elif ctype == "audio" and a_info is None:
            br_raw = st.get("bit_rate")
            try:
                br = int(br_raw) if br_raw is not None else None
            except (TypeError, ValueError):
                br = None
            a_info = {"codec_name": st.get("codec_name"), "bit_rate": br}
        if v_codec is not None and a_info is not None:
            break
    return v_codec, a_info


def _video_audio_args(ext: str, path: str,
                      audio_info: Optional[dict] = None,
                      *, probed: bool = False) -> list[str]:
    """按容器与音轨状况决定是否压缩视频内的高码率/无损音轨。"""
    if ext == ".mp4":
        return ["-c:a", "copy"]
    info = audio_info if probed else probe_audio_stream(path)
    if not info:
        return ["-c:a", "copy"]
    acodec = (info.get("codec_name") or "").lower()
    br = info.get("bit_rate") or 0
    heavy = acodec.startswith("pcm_") or acodec in ("flac", "alac") or br > 192_000
    if not heavy:
        return ["-c:a", "copy"]
    if ext in (".webm", ".mkv"):
        if encoder_available("libopus"):
            return ["-c:a", "libopus", "-b:a", "128k"]
        if encoder_available("libvorbis"):
            return ["-c:a", "libvorbis", "-b:a", "128k"]
    elif ext == ".ogv" and encoder_available("libvorbis"):
        return ["-c:a", "libvorbis", "-b:a", "128k"]
    return ["-c:a", "copy"]


_ORIG_PROBE_VIDEO_CODEC = probe_video_codec
_ORIG_PROBE_AUDIO_STREAM = probe_audio_stream


def encoder_available(name: str) -> bool:
    """查本机 ffmpeg 是否带某个编码器（与 audio_optimizer 共用线程安全缓存）。"""
    from . import audio_optimizer
    return name in audio_optimizer._encoder_listing()


def clear_encoder_cache() -> None:
    """清理编码器探测缓存（与 audio_optimizer 共享同一缓存）。"""
    from . import audio_optimizer
    audio_optimizer.clear_encoder_cache()


def compress_video(src: str, dst: str, preset: str = DEFAULT_PRESET,
                   use_av1: bool = False) -> OptimizeResult:
    """重编码视频到 dst（可与 src 相同，原地）。三态返回（见 OptimizeResult）。

    安全原则（依据官方文档，见模块 docstring）：先探测原编码，
    不在 Ren'Py 官方支持清单内的不动（归 skipped 并带原因，由流水线
    转成用户可见的警告）；在清单内的按同族编码重编；压完没变小也归
    skipped；FFmpeg 执行出错等真错误归 failed。
    use_av1=True（实验选项）时 .webm 用 SVT-AV1 替代 VP9——AV1 更省
    且官方推荐，但仅 Ren'Py 8.0+ 引擎能放，界面侧已带警告。
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("找不到 FFmpeg，无法处理视频。")

    src_p, dst_p = Path(src), Path(dst)
    ext = src_p.suffix.lower()
    if (probe_video_codec is _ORIG_PROBE_VIDEO_CODEC
            and probe_audio_stream is _ORIG_PROBE_AUDIO_STREAM):
        codec, audio_info = _probe_av_streams(str(src_p))
        probed_audio = True
    else:
        codec = probe_video_codec(str(src_p))
        audio_info = None
        probed_audio = False

    def _refuse(why: str) -> OptimizeResult:
        # 保守拒绝：不盲编、不动目标文件，只留原因（第二波修复：统一归 skipped，
        # 不再抛 RuntimeError，流水线按“格式不适合”记账并转成用户可见警告）
        return OptimizeResult(status="skipped",
                              reason=f"{why}，转码有放不出来的风险，已保留原文件。")

    if ext == ".mp4":
        # 官方不支持 H.264 解码：仅当原文件本来就是 H.264（说明该
        # 游戏接受 H.264）才按 H.264 重编，不新增风险；其他编码
        # （mpeg4/hevc 等）转 H.264 可能让原本能放的变成放不出；
        # 探测返回 None（编码未知）同样保守拒绝，不猜（第二波修复）。
        if codec != "h264":
            return _refuse(
                f"原编码为 {codec or '未知'}：Ren'Py 官方仅支持特定编码")
        v_codec = ["-c:v", "libx264", "-crf", str(CRF_BY_PRESET.get(preset, 28)),
                   "-preset", "medium", "-pix_fmt", "yuv420p"]
    elif ext == ".webm":
        # 第二波修复：探测返回 None（编码未知）不再盲编，与 mp4 分支一致的
        # 保守拒绝——保持“先探测、不在清单内不动”的模块原则。
        if not codec or codec not in _WEBM_SAFE_CODECS:
            return _refuse(
                f"原编码为 {codec or '未知'}：不在 Ren'Py 官方支持清单内")
        # 原编码就是 AV1：维持 AV1 重编（游戏本来就放 AV1，零兼容风险，
        # 且 SVT-AV1 实测更快更省）——不需要用户勾选；只有把非 AV1
        # 转成 AV1 才算实验行为（需 use_av1，界面带 8.0+ 警告）
        want_av1 = codec == "av1" or use_av1
        if want_av1 and encoder_available("libsvtav1"):
            # AV1：官方支持且推荐，同 CRF 比 VP9 更省
            v_codec = ["-c:v", "libsvtav1",
                       "-crf", str(AV1_CRF_BY_PRESET.get(preset, 34)),
                       "-preset", "6"]
        else:
            # -row-mt 1：VP9 行级多线程，编码快数倍，画质/体积不变
            v_codec = ["-c:v", "libvpx-vp9",
                       "-crf", str(VP9_CRF_BY_PRESET.get(preset, 34)),
                       "-b:v", "0", "-row-mt", "1"]
    elif ext == ".mkv":
        # mkv 是「这个游戏本来就在用」的容器：只要原编码是它自己放得动的，
        # 同容器重编就不新增兼容风险（Ren'Py 走 libav 解码，容器不是限制）。
        # 2026-12-10 KSRE 实测：468MB 视频全是 mkv，旧版直接判「不支持的容器」，
        # 等于把商业成品的最大一块白白放过。
        if not codec or codec not in (_WEBM_SAFE_CODECS | {"h264"}):
            return _refuse(
                f"原编码为 {codec or '未知'}：无法在 mkv 里安全重编")
        if codec == "h264":
            v_codec = ["-c:v", "libx264",
                       "-crf", str(CRF_BY_PRESET.get(preset, 28)),
                       "-preset", "medium", "-pix_fmt", "yuv420p"]
        else:
            want_av1 = codec == "av1" or use_av1
            if want_av1 and encoder_available("libsvtav1"):
                v_codec = ["-c:v", "libsvtav1",
                           "-crf", str(AV1_CRF_BY_PRESET.get(preset, 34)),
                           "-preset", "6"]
            else:
                v_codec = ["-c:v", "libvpx-vp9",
                           "-crf", str(VP9_CRF_BY_PRESET.get(preset, 34)),
                           "-b:v", "0", "-row-mt", "1"]
    elif ext == ".ogv":
        # 第二波修复：同上，探测返回 None（编码未知）也保守拒绝，不盲编。
        if codec != "theora":
            return _refuse(
                f"原编码为 {codec or '未知'}：ogv 容器按官方支持清单应为 Theora")
        v_codec = ["-c:v", "libtheora", "-q:v",
                   str(THEORA_Q_BY_PRESET.get(preset, 6))]
    else:
        return OptimizeResult(status="skipped",
                              reason=f"不支持的视频容器格式 {ext}")

    # 审核修复（高-3）：tmp 名带随机后缀防并行踩踏；old_size 挪进 try：
    # 源文件不存在/被占用等真错误归 failed，不再裸抛（第二波修复）
    tmp = dst_p.with_name(f"{dst_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp{ext}")
    a_args = _video_audio_args(ext, str(src_p), audio_info, probed=probed_audio)
    try:
        old_size = src_p.stat().st_size
        cmd = [ffmpeg, "-y", "-v", "error", "-threads", str(_V_THREADS),
               "-i", str(src_p), *v_codec, *a_args, str(tmp)]
        proc = run_quiet(cmd, capture_output=True, timeout=7200)
        if proc.returncode != 0 or not tmp.exists():
            tmp.unlink(missing_ok=True)
            err = proc.stderr.decode("utf-8", "replace").strip() if proc.stderr else ""
            return OptimizeResult(
                status="failed",
                reason=f"FFmpeg 重编码失败（退出码 {proc.returncode}）{err[:200]}")
        # 取消发生在编码期间：任务已被杀掉，半成品绝不能替换原视频
        check_cancelled()
    except TaskCancelled:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return OptimizeResult(status="failed", reason=str(e))

    new_size = tmp.stat().st_size
    if new_size >= old_size:
        tmp.unlink(missing_ok=True)
        return OptimizeResult(status="skipped",
                              reason="已是最优，压不出更小")

    check_cancelled()            # 落盘前的协作式取消检查（issue #39）
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp.replace(dst_p)
    return OptimizeResult(status="ok", path=str(dst_p),
                          old_size=old_size, new_size=new_size)
