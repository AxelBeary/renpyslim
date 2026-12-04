"""macOS .app 游戏包识别、签名检测、ad-hoc 重签与 Homebrew 环境补全。"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

from .procutil import decode_output, run_quiet


def ensure_macos_homebrew_path() -> None:
    """从 Finder 双击 .app 启动时 PATH 仅含系统目录，补全 Homebrew 路径。"""
    if sys.platform != "darwin":
        return
    cur = os.environ.get("PATH", "")
    parts = [p for p in cur.split(":") if p]
    for extra in ("/opt/homebrew/bin", "/usr/local/bin"):
        if extra not in parts and Path(extra).is_dir():
            parts.insert(0, extra)
    os.environ["PATH"] = ":".join(parts)


def is_macos_app(path: str | Path) -> bool:
    """判断路径是否为包含 Ren'Py autorun/game 的 macOS .app bundle。"""
    p = Path(path)
    return (
        p.is_dir()
        and p.suffix.lower() == ".app"
        and (p / "Contents" / "Info.plist").is_file()
        and (p / "Contents" / "Resources" / "autorun" / "game").is_dir()
    )


def locate_app_game_dir(app_path: str | Path) -> Optional[Path]:
    """返回 .app 内的 game 目录路径；不是有效 Ren'Py .app 则返回 None。"""
    p = Path(app_path)
    if is_macos_app(p):
        return p / "Contents" / "Resources" / "autorun" / "game"
    return None


def has_code_signature(app_path: str | Path) -> bool:
    """检测 .app 是否包含已有代码签名（瘦身改动资源会令原签名失效）。"""
    p = Path(app_path)
    return (p / "Contents" / "_CodeSignature").exists()


def macos_repair_commands(app_name: str) -> list[str]:
    """给出给 Mac 玩家/开发者复制即用的本地去隔离与 ad-hoc 重签命令。"""
    safe = app_name.replace('"', '\"')
    return [
        f'xattr -cr "{safe}"',
        f'codesign --force --deep --sign - "{safe}"',
    ]


def ad_hoc_sign(app_path: str | Path) -> dict:
    """在 macOS 上执行 ad-hoc 重签；非 macOS 返回指引供玩家本地执行。"""
    p = Path(app_path)
    cmds = macos_repair_commands(p.name)
    if sys.platform != "darwin" or not shutil.which("codesign"):
        return {
            "signed": False,
            "reason": "non_macos_or_no_codesign",
            "commands": cmds,
        }
    proc = run_quiet(
        ["codesign", "--force", "--deep", "--sign", "-", str(p)],
        capture_output=True,
        timeout=300,
    )
    if proc.returncode == 0:
        return {"signed": True, "reason": "ad_hoc_ok", "commands": cmds}
    return {
        "signed": False,
        "reason": decode_output(proc.stderr).strip()[-300:],
        "commands": cmds,
    }
