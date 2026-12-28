"""Pillow ImageMath 的临时防护（GHSA-rr9w-vmjp-9cg9）。

Pillow <= 13.0.0 在对 mode-I 图像执行 ImageMath 除法/取模时，
INT32_MIN 除以或模 -1 会触发 C 层溢出并杀死进程（CWE-190 → SIGFPE）。
上游修复（python-pillow/Pillow#10641）已合并，首个修复版为 13.1.0；
截至 2026-12-28 该版本尚未发布到 PyPI。

本工具当前完全不使用 ImageMath（仓库源码与已安装依赖均已核对）。
此模块在 Pillow < 13.1.0 时直接屏蔽 ImageMath 的两个公开入口，
作为过渡期的纵深防护；Pillow >= 13.1.0 时自动失效，届时可移除本模块。
"""
from __future__ import annotations

import re

PILLOW_IMAGEMATH_FIXED_VERSION = "13.1.0"
_FIXED_RELEASE = (13, 1, 0)
_VERSION_RE = re.compile(
    r"^(\d+)\.(\d+)\.(\d+)(?:[.\-+]?(a|b|rc|dev|post)\d+)?$")
_guard_state: bool | None = None


def is_pillow_version_fixed(version: str) -> bool:
    """Pillow 版本是否 >= 13.1.0 的稳定版（修复版）；未知格式一律按未修复处理。"""
    match = _VERSION_RE.fullmatch(str(version or "").strip())
    if match is None:
        return False
    release = tuple(int(match.group(i)) for i in (1, 2, 3))
    if release < _FIXED_RELEASE:
        return False
    if release > _FIXED_RELEASE:
        return True
    suffix = match.group(4)
    return suffix in (None, "post")


def install_pillow_guard() -> bool:
    """Pillow 未修复时屏蔽 ImageMath；返回本次是否启用了防护。"""
    global _guard_state
    if _guard_state is not None:
        return _guard_state
    try:
        import PIL
        from PIL import ImageMath
    except Exception:
        return False
    if is_pillow_version_fixed(str(getattr(PIL, "__version__", ""))):
        _guard_state = False
        return False

    def _blocked(*_args, **_kwargs):
        raise RuntimeError(
            "ImageMath 在 Pillow 13.1.0 之前被 RenPySlim 禁用"
            "（GHSA-rr9w-vmjp-9cg9）；请升级 Pillow 或移除对 ImageMath 的调用。")

    ImageMath.lambda_eval = _blocked
    ImageMath.unsafe_eval = _blocked
    _guard_state = True
    return True
