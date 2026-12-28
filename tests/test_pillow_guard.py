"""Pillow ImageMath 临时防护的回归测试。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from rtools import pillow_guard

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("version, fixed", [
    ("13.0.0", False),
    ("13.0.9", False),
    ("13.1.0", True),
    ("13.1.0.post1", True),
    ("13.1.0rc1", False),
    ("13.1.0.dev0", False),
    ("14.0.0", True),
    ("13.1", False),
    ("not-a-version", False),
    ("", False),
])
def test_version_gate(version, fixed):
    assert pillow_guard.is_pillow_version_fixed(version) is fixed


def test_runtime_does_not_use_imagemath():
    """在 Pillow 修复版到达前，运行时代码不得新增对 ImageMath 的调用。"""
    files = list((ROOT / "rtools").rglob("*.py")) + list((ROOT / "web").rglob("*.py"))
    hits = []
    for path in files:
        if path.name == "pillow_guard.py":
            continue
        if "ImageMath" in path.read_text(encoding="utf-8"):
            hits.append(str(path.relative_to(ROOT)))
    assert not hits, "ImageMath 在 Pillow 13.1.0 之前被禁用：" + ", ".join(hits)


def test_guard_blocks_poc_or_fixed_pillow_returns_safe_result():
    """子进程验证：当前 Pillow 未修复时必须拦截，修复后则应返回安全结果。"""
    code = (
        "from PIL import Image, ImageMath\n"
        "import PIL\n"
        "from rtools.pillow_guard import install_pillow_guard, is_pillow_version_fixed\n"
        "vulnerable = not is_pillow_version_fixed(PIL.__version__)\n"
        "active = install_pillow_guard()\n"
        "a = Image.new(\"I\", (1, 1), -2**31)\n"
        "b = Image.new(\"I\", (1, 1), -1)\n"
        "if vulnerable:\n"
        "    assert active is True\n"
        "    try:\n"
        "        ImageMath.lambda_eval(lambda args: args[\"a\"] % args[\"b\"], a=a, b=b)\n"
        "    except RuntimeError as exc:\n"
        "        assert \"GHSA-rr9w-vmjp-9cg9\" in str(exc)\n"
        "        print(\"GUARD_BLOCKED\")\n"
        "    else:\n"
        "        raise SystemExit(\"ImageMath was not blocked\")\n"
        "else:\n"
        "    assert active is False\n"
        "    out = ImageMath.lambda_eval(lambda args: args[\"a\"] % args[\"b\"], a=a, b=b)\n"
        "    assert out.getpixel((0, 0)) == 0\n"
        "    print(\"FIXED_SAFE\")\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert "GUARD_BLOCKED" in proc.stdout or "FIXED_SAFE" in proc.stdout
