"""Pillow 13.1.0 安全回归测试（GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940）。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import PIL
from packaging.version import Version

ROOT = Path(__file__).resolve().parent.parent


def test_pillow_version_fixes_imagemath_cve():
    """已安装的 Pillow 必须是修复 GHSA-rr9w-vmjp-9cg9 的 13.1.0 及以上版本。"""
    assert Version(PIL.__version__) >= Version("13.1.0"), (
        f"当前 Pillow 版本为 {PIL.__version__}，低于修复版 13.1.0"
    )


def test_pillow_imagemath_int32_min_overflow_is_safe():
    """子进程执行 mode-I INT32_MIN 与 -1 的取模及整除，不应触发 SIGFPE 且回调必须实际执行。"""
    code = (
        "from PIL import Image, ImageMath\n"
        "a = Image.new('I', (1, 1), -2**31)\n"
        "b = Image.new('I', (1, 1), -1)\n"
        "calls = []\n"
        "def _mod(args):\n"
        "    calls.append('mod')\n"
        "    return args['a'] % args['b']\n"
        "def _div(args):\n"
        "    calls.append('div')\n"
        "    return args['a'] / args['b']\n"
        "rem = ImageMath.lambda_eval(_mod, a=a, b=b)\n"
        "assert rem.getpixel((0, 0)) == 0, rem.getpixel((0, 0))\n"
        "quot = ImageMath.lambda_eval(_div, a=a, b=b)\n"
        "assert quot.getpixel((0, 0)) == -2**31, quot.getpixel((0, 0))\n"
        "assert calls == ['mod', 'div'], calls\n"
        "print('FIXED_SAFE')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"returncode={proc.returncode}, stderr={proc.stderr}"
    assert "FIXED_SAFE" in proc.stdout


def test_pillow_guard_module_removed():
    """Pillow 13.1.0 已修复漏洞，过渡防护模块应保持移除。"""
    assert not (ROOT / "rtools" / "pillow_guard.py").exists()
