"""图片优化：PNG/JPG/WebP 压缩与格式转换（Pillow）。"""
from __future__ import annotations

import base64
import io
import math
import tempfile
import uuid
from pathlib import Path
from typing import Optional

from PIL import Image, ImageChops

from . import toolpath
from .pillow_guard import install_pillow_guard
from .procutil import TaskCancelled, check_cancelled, run_quiet

install_pillow_guard()


class OptimizeResult(dict):
    """优化器三态返回值（第二波修复，三个优化器共用）。

    契约（记账以 status 字段为准，不依赖真值判断）：
    - status="ok"：优化成功并已落盘。真值；含 path/old_size/new_size，
      兼容旧 dict 访问（res["old_size"] / res["new_size"] / res["converted"]）；
    - status="skipped"：未换格式且未动目标文件（压完没变小/已是最优/
      格式不支持/动图等）。假值；可含 reason 说明原因；
    - status="failed"：真错误，目标文件未动。假值；可含 reason。

    真值行为 = (status == "ok")：旧调用方（如 apk.py）的 `if res:`
    语义与旧版 Optional[dict] 完全一致（None → 假，成功字典 → 真），
    不会把 skipped/failed 误判为成功；但流水线记账必须显式读
    status，因为假值里也要区分 skipped（不计失败）与 failed。
    """

    def __bool__(self) -> bool:
        return self.get("status") == "ok"


def optimize_image(src: str, dst: str, quality: int,
                   convert_webp: bool = False) -> OptimizeResult:
    """优化单张图片。dst 可与 src 相同（原地）。

    convert_webp=True 时把 PNG/JPG 转成 WebP（dst 扩展名须为 .webp）。
    三态返回（见 OptimizeResult）：成功 ok（含 old_size/new_size/converted）；
    没变小/动图/格式不支持归 skipped；真错误归 failed。

    安全策略：永远先写到临时文件，确认体积确实变小后才替换目标，
    保证任何失败路径下原文件完好无损。

    取消（issue #39）：压缩是纯 Python 的、中途打断不了，所以落盘点
    前再查一次——已取消就丢掉临时文件不替换，保证“要么不留痕，
    要么留痕且记账”，不会出现产物有、changelog 无。
    """
    src_p, dst_p = Path(src), Path(dst)
    # 审核修复（高-3）：tmp 名带随机后缀——并行任务（如 a.wav 转换
    # 与 a.ogg 原地重编码）共用固定 tmp 名会互相踩踏
    tmp = dst_p.with_name(f"{dst_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp")

    try:
        old_size = src_p.stat().st_size
        ext = src_p.suffix.lower()
        with Image.open(src) as im:
            im.load()
            # 动图不处理：保存只会留下第一帧，会破坏游戏资源
            if getattr(im, "is_animated", False):
                return OptimizeResult(status="skipped",
                                      reason="动图不处理（只保存第一帧会弄坏资源）")

            if convert_webp and ext in (".png", ".jpg", ".jpeg"):
                if ext == ".png":
                    if has_effective_alpha(im):
                        out = im if im.mode == "RGBA" else im.convert("RGBA")
                    else:
                        out = im if im.mode == "RGB" else im.convert("RGB")
                else:
                    out = im if im.mode == "RGB" else im.convert("RGB")
                out.save(tmp, "WEBP", quality=quality, method=6)
                # PNG 转 WebP 智能无损抉择：高画质或 <=256 色扁平 UI 图常有无损更小/更锐利的表现
                if ext == ".png":
                    palette_like = (out.getcolors(maxcolors=256) is not None)
                    if quality >= 90 or palette_like:
                        ll_tmp = dst_p.with_name(
                            f"{dst_p.name}.rtools.{uuid.uuid4().hex[:8]}.ll.tmp.webp")
                        try:
                            out.save(ll_tmp, "WEBP", lossless=True,
                                     quality=100, method=6)
                            lossy_sz = tmp.stat().st_size
                            ll_sz = ll_tmp.stat().st_size
                            if ll_sz < old_size and (
                                ll_sz <= lossy_sz
                                or (palette_like and ll_sz <= int(lossy_sz * 1.05))
                            ):
                                ll_tmp.replace(tmp)
                        except Exception:
                            pass
                        finally:
                            ll_tmp.unlink(missing_ok=True)
            elif ext == ".png":
                # PNG 只做无损优化（量化有丢色风险，默认不做）；
                # 全 255 假透明剥离 Alpha，纯色/UI 图在像素 0 误差下无损转 8 位索引色
                out = (im.convert("RGB")
                       if im.mode == "RGBA" and not has_effective_alpha(im)
                       else im)
                out.save(tmp, "PNG", optimize=True, compress_level=9)
                if out.mode == "RGB":
                    colors = out.getcolors(maxcolors=256)
                    if colors is not None and len(colors) > 0:
                        pal_tmp = dst_p.with_name(
                            f"{dst_p.name}.rtools.{uuid.uuid4().hex[:8]}.pal.tmp.png")
                        try:
                            p_im = out.convert(
                                "P", palette=Image.Palette.ADAPTIVE,
                                colors=max(2, len(colors)))
                            if ImageChops.difference(
                                    out, p_im.convert("RGB")).getbbox() is None:
                                p_im.save(pal_tmp, "PNG", optimize=True,
                                          compress_level=9)
                                if (pal_tmp.exists() and pal_tmp.stat().st_size
                                        < tmp.stat().st_size):
                                    pal_tmp.replace(tmp)
                        except Exception:
                            pass
                        finally:
                            pal_tmp.unlink(missing_ok=True)
                # 可选无损极速加速：如果本机装有 oxipng，再压榨一遍 zlib 流与块（只删安全元数据）
                oxipng = toolpath.find_oxipng()
                if oxipng:
                    check_cancelled()
                    try:
                        run_quiet([oxipng, "-o", "4", "--strip", "safe",
                                   "--quiet", "--", str(tmp)],
                                  capture_output=True, timeout=120)
                    except TaskCancelled:
                        raise
                    except Exception:
                        pass
            elif ext in (".jpg", ".jpeg"):
                out = im.convert("RGB") if im.mode not in ("RGB", "L") else im
                # 自动剥离 EXIF/XMP/Photoshop 冗余元数据（只保留 <=4KB 的 ICC 色彩描述）
                save_jpg: dict = {
                    "quality": quality,
                    "optimize": True,
                    "progressive": True,
                    "subsampling": 0 if quality >= 90 else "4:2:0",
                }
                icc = im.info.get("icc_profile")
                if isinstance(icc, (bytes, bytearray)) and len(icc) <= 4096:
                    save_jpg["icc_profile"] = bytes(icc)
                out.save(tmp, "JPEG", **save_jpg)
            elif ext == ".webp":
                im.save(tmp, "WEBP", quality=quality, method=6)
            else:
                return OptimizeResult(status="skipped",
                                      reason=f"不支持的图片格式 {ext}")

        new_size = tmp.stat().st_size
        if new_size >= old_size:
            tmp.unlink(missing_ok=True)
            return OptimizeResult(status="skipped", reason="已是最优，压不出更小")

        check_cancelled()        # 落盘前的协作式取消检查（issue #39）
        # 审核补修（低）：与 quantize_png 对齐，目标父目录不存在时先建
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dst_p)
        return OptimizeResult(status="ok", path=str(dst_p),
                              old_size=old_size, new_size=new_size,
                              converted=dst_p.suffix.lower() != ext)
    except TaskCancelled:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return OptimizeResult(status="failed", reason=str(e))


def quantize_png(src: str, dst: str, max_colors: int = 256) -> Optional[dict]:
    """PNG 深度压缩（BACKLOG B5，实验性）：有损调色板量化。

    本地实现 TinyPNG 同类效果：真彩 PNG 精简到 ≤256 色，
    CG/立绘类大图通常再省 60%~80%。同名同格式，两种模式都安全。
    没变小或不适量化时返回 None，绝不动目标文件；任务已取消时抛
    TaskCancelled（落盘前检查，见 issue #39）。
    """
    src_p, dst_p = Path(src), Path(dst)
    if src_p.suffix.lower() != ".png":
        return None
    old_size = src_p.stat().st_size
    # 审核修复（高-3）：同 optimize_image，tmp 名带随机后缀防并行踩踏
    tmp = dst_p.with_name(f"{dst_p.name}.rtools.{uuid.uuid4().hex[:8]}.tmp.png")
    pq = toolpath.find_pngquant()
    if pq:
        try:
            check_cancelled()
            proc = run_quiet(
                [pq, "--quality=65-85", "--speed", "1", "--force",
                 "--output", str(tmp), "--", str(src_p)],
                capture_output=True, timeout=120,
            )
            if proc.returncode == 0 and tmp.exists():
                new_size = tmp.stat().st_size
                if 0 < new_size < old_size:
                    check_cancelled()
                    dst_p.parent.mkdir(parents=True, exist_ok=True)
                    tmp.replace(dst_p)
                    return {"old_size": old_size, "new_size": new_size,
                            "converted": False}
        except TaskCancelled:
            tmp.unlink(missing_ok=True)
            raise
        except Exception:
            pass
        tmp.unlink(missing_ok=True)

    try:
        with Image.open(src) as im:
            im.load()
            if getattr(im, "is_animated", False):
                return None
            if im.mode == "RGBA":
                # FASTOCTREE 支持带透明通道；LIBIMAGEQUANT 若可用则更优
                try:
                    q = im.quantize(colors=max_colors,
                                    method=Image.Quantize.LIBIMAGEQUANT)
                except Exception:
                    q = im.quantize(colors=max_colors,
                                    method=Image.Quantize.FASTOCTREE)
            elif im.mode == "P":
                # 本来就是调色板图，量化收益极小，不折腾
                return None
            else:
                q = im.convert("RGB").quantize(colors=max_colors)
            q.save(tmp, "PNG", optimize=True)
    except Exception:
        tmp.unlink(missing_ok=True)
        return None

    new_size = tmp.stat().st_size
    if new_size >= old_size:
        tmp.unlink(missing_ok=True)
        return None

    check_cancelled()            # 落盘前的协作式取消检查（issue #39）
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp.replace(dst_p)
    return {"old_size": old_size, "new_size": new_size, "converted": False}


def has_effective_alpha(im: "Image.Image") -> bool:
    """判断图片是否真的包含透明像素（全 255 假透明返回 False，可安全剥离 Alpha 省体积与显存）。"""
    if im.mode in ("RGB", "L", "1", "CMYK"):
        return False
    if im.mode in ("RGBA", "LA", "RGBa", "La"):
        lo, _hi = im.getchannel("A").getextrema()
        return lo < 255
    rgba = im.convert("RGBA")
    alpha = rgba.getchannel("A")
    lo, _hi = alpha.getextrema()
    return lo < 255


def safe_downscale_image(path: str, max_dim: int, *, rel: str = "",
                         exempt_gui: bool = True,
                         quality: Optional[int] = None,
                         enforce_limit: bool = False) -> dict:
    """等比降采样（LANCZOS）：只缩不放，默认豁免 gui/、>4:1 雪碧图与多帧动画。

    enforce_limit=True 时，即使重编码后的文件变大也保留缩小的图片。

    三条硬约束（都是“改坏游戏”级别的，别为了省体积放松）：

    1. **多帧动画一律跳过。** 只看第一帧 resize 再存回去会把 APNG/动画 WebP
       压成单帧——游戏照样启动，只是背景不动了，属于最难查的一类内伤。
       逐帧重采样要连帧延时/loop 一起重建，风险远大于收益，所以直接跳过。
    2. **不在 with 块里 os.replace。** Pillow 还持有源文件句柄时替换，
       Windows 上稳定抛 PermissionError（WinError 5），动画/大图在
       Windows 上会永远失败并被计一次 failed。先读完、出 with 再换。
    3. **重编码要带上质量档**，否则 JPEG/WebP 会落到库默认质量（叠加一次
       不可逆的有损），用户设的 image_quality_override 也等于没生效。
    """
    if max_dim <= 0:
        return {"ok": False, "skipped": True, "reason": "disabled"}
    norm_rel = rel.replace("\\", "/").lstrip("/").lower()
    if exempt_gui and (norm_rel.startswith("gui/") or "/gui/" in norm_rel):
        return {"ok": False, "skipped": True, "reason": "gui_exempt"}
    p = Path(path)
    old_size = p.stat().st_size
    tmp = p.with_name(f"{p.name}.rtools.{uuid.uuid4().hex[:8]}.resize.tmp")
    try:
        with Image.open(p) as im:
            if getattr(im, "n_frames", 1) > 1:
                return {"ok": False, "skipped": True, "reason": "animated"}
            w, h = im.size
            long_edge = max(w, h)
            short_edge = max(1, min(w, h))
            if long_edge <= max_dim:
                return {"ok": False, "skipped": True, "reason": "within_limit"}
            if (long_edge / short_edge) > 4.0:
                return {"ok": False, "skipped": True, "reason": "sprite_aspect_exempt"}
            scale = max_dim / float(long_edge)
            nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
            if resized.mode == "RGBA" and not has_effective_alpha(resized):
                resized = resized.convert("RGB")
            fmt = im.format or ("WEBP" if p.suffix.lower() == ".webp" else "PNG")
            save_kw: dict = {}
            if fmt in ("JPEG", "WEBP") and quality:
                save_kw["quality"] = int(quality)
            if fmt == "JPEG":
                # 保持原 4:4:4 采样：默认 4:2:0 会让 CG 的彩边/细字发糊
                save_kw["subsampling"] = 0
            if fmt == "PNG":
                save_kw["optimize"] = True
            resized.save(tmp, format=fmt, **save_kw)
        new_size = tmp.stat().st_size
        if new_size < old_size or enforce_limit:
            check_cancelled()
            tmp.replace(p)          # 源句柄已关闭，Windows 上不会再 WinError 5
            return {
                "ok": True,
                "old_size": old_size,
                "new_size": new_size,
                "old_dim": (w, h),
                "new_dim": (nw, nh),
            }
        tmp.unlink(missing_ok=True)
        return {"ok": False, "skipped": True, "reason": "not_smaller"}
    except TaskCancelled:
        tmp.unlink(missing_ok=True)
        raise
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def compute_psnr(im_a: Image.Image, im_b: Image.Image) -> float:
    """计算两张图片的 PSNR（dB，纯 Pillow 无 numpy；完全一致返回 99.9）。"""
    mode = "RGBA" if ("A" in im_a.getbands() or "A" in im_b.getbands()) else "RGB"
    a = im_a if im_a.mode == mode else im_a.convert(mode)
    b = im_b if im_b.mode == mode else im_b.convert(mode)
    if a.size != b.size:
        a = a.resize(b.size, Image.Resampling.LANCZOS)
    diff = ImageChops.difference(a, b)
    hist = diff.histogram()
    channels = len(mode)
    total_samples = b.size[0] * b.size[1] * channels
    if total_samples <= 0:
        return 99.9
    sq_err = 0
    for band in range(channels):
        offset = band * 256
        for val, count in enumerate(hist[offset:offset + 256]):
            if count and val:
                sq_err += count * (val * val)
    mse = sq_err / float(total_samples)
    if mse <= 1e-12:
        return 99.9
    psnr = 10.0 * math.log10((255.0 * 255.0) / mse)
    return round(min(99.9, psnr), 2)


def _encode_preview_data_uri(path: Path, ext: str, max_edge: int = 1600) -> str:
    """把磁盘图片编码为网页对比器可用的 Data URI（超大图仅对展示副本降采样至 1600px）。"""
    mime_map = {
        ".png": "image/png", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".webp": "image/webp",
        ".gif": "image/gif", ".bmp": "image/bmp",
    }
    ext_l = ext.lower()
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw)) as im:
        if max(im.size) <= max_edge and ext_l in mime_map:
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:{mime_map[ext_l]};base64,{b64}"
        im.load()
        scale = max_edge / float(max(1, max(im.size)))
        if scale < 1.0:
            im = im.resize(
                (max(1, int(round(im.size[0] * scale))),
                 max(1, int(round(im.size[1] * scale)))),
                Image.Resampling.LANCZOS,
            )
        has_a = has_effective_alpha(im)
        out = im.convert("RGBA") if has_a else im.convert("RGB")
        buf = io.BytesIO()
        out.save(buf, "PNG" if has_a else "WEBP", quality=92)
        mime = "image/png" if has_a else "image/webp"
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:{mime};base64,{b64}"


def preview_image_compression(
    src_bytes: bytes,
    ext: str,
    *,
    quality: int = 85,
    convert_webp: bool = False,
    max_dim: int = 0,
    png_quant: bool = False,
) -> dict:
    """只读试压预览：在临时目录运行真实压缩流水线，返回对比图与 PSNR/字节指标。"""
    ext_l = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    if ext_l not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError(f"暂不支持试压该图片格式：{ext_l}")
    quality = max(30, min(100, int(quality)))
    max_dim = max(0, int(max_dim or 0))

    with tempfile.TemporaryDirectory(prefix="rtools_prev_") as td:
        td_p = Path(td)
        orig_p = td_p / f"orig{ext_l}"
        work_p = td_p / f"work{ext_l}"
        orig_p.write_bytes(src_bytes)
        work_p.write_bytes(src_bytes)

        with Image.open(orig_p) as im_orig:
            im_orig.load()
            before_dim = list(im_orig.size)

        before_size = len(src_bytes)
        if max_dim > 0:
            safe_downscale_image(str(work_p), max_dim, exempt_gui=False,
                                 quality=quality, enforce_limit=True)

        target_p = work_p
        if convert_webp and ext_l in (".png", ".jpg", ".jpeg"):
            dst_webp = td_p / "work.webp"
            res = optimize_image(str(work_p), str(dst_webp), quality,
                                 convert_webp=True)
            if res["status"] == "ok" and dst_webp.exists():
                target_p = dst_webp
        elif png_quant and ext_l == ".png":
            quantize_png(str(work_p), str(work_p))
        else:
            optimize_image(str(work_p), str(work_p), quality, convert_webp=False)

        after_size = target_p.stat().st_size
        # 如果压完反而更大且未改分辨率，则预览也体现“保留原图”策略
        kept_original = False
        if after_size >= before_size and max_dim == 0:
            target_p = orig_p
            after_size = before_size
            kept_original = True

        with Image.open(orig_p) as im_a, Image.open(target_p) as im_b:
            im_a.load()
            im_b.load()
            after_dim = list(im_b.size)
            psnr = compute_psnr(im_a, im_b)

        saved_bytes = max(0, before_size - after_size)
        saved_pct = round(saved_bytes / before_size * 100.0, 1) if before_size > 0 else 0.0
        out_ext = target_p.suffix.lower()

        return {
            "before_size": before_size,
            "after_size": after_size,
            "saved_bytes": saved_bytes,
            "saved_pct": saved_pct,
            "before_dim": before_dim,
            "after_dim": after_dim,
            "psnr": psnr,
            "out_format": out_ext.lstrip(".").upper(),
            "kept_original": kept_original,
            "before_b64": _encode_preview_data_uri(orig_p, ext_l),
            "after_b64": _encode_preview_data_uri(target_p, out_ext),
        }
