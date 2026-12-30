"""图形界面入口：启动本地服务并自动打开浏览器。

双击 main.py（或打包后的 exe）即可使用；
也支持把一个 zip / 7z / rar / 文件夹直接拖到工具图标上：
系统会把路径作为参数传进来，工具自动填进页面并开始分析。

运行期间系统托盘（右下角）常驻图标：右键可打开界面或退出工具。
无头模式请用 cli.py。

Copyright (C) 2026  RenPySlim contributors
SPDX-License-Identifier: AGPL-3.0-or-later
This program is free software: you can redistribute it and/or modify
it under the terms of the GNU Affero General Public License as
published by the Free Software Foundation, version 3. This program is
distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; see the LICENSE file for details.
"""
from __future__ import annotations

import socket
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path

# 让打包后的 exe 也能找到 rtools / web
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(BASE))

# 窗口模式（无控制台）下 stdout/stderr 是 None，任何 print 都会崩，先接到黑洞
import os
if sys.stdout is None or sys.stderr is None:
    _devnull = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or _devnull
    sys.stderr = sys.stderr or _devnull

# Windows 的管道/重定向默认按 ANSI 代码页编码（CI runner 上是 cp1252），中文会被
# backslashreplace 成反斜杠-u 转义——画面上看着"没坏"，但机器读到的不是原字符。
# 与 cli.py 同口径强制 UTF-8：脚本与 agent 拿到的 stdout/stderr 一律是 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    try:
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import rtools

# 入口参数分流：本文件既是图形界面入口，也是打包后 exe 的唯一入口。
# 窗口版 exe 没有自己的控制台，命令行用户/自动化脚本敲 --version、
# --help 或 cli 子命令时，必须先分流到无头 CLI，否则会被当成"要打开的工程路径"。
CLI_SUBCOMMANDS = frozenset({
    "env", "analyze", "optimize", "full", "slimapk", "slimfont", "rpa",
    "history", "package",
})
INFO_FLAGS = frozenset({"--version", "-V", "--help", "-h"})

# 未知选项的退出码（与 cli.py 的参数错误口径一致：非 0 即失败）
BAD_OPTION_EXIT = 2


def _attach_parent_console() -> None:
    """窗口版 exe 被终端调用时，把标准输出接回父控制台。

    console=False 构建的进程没有自己的控制台，默认什么都打不出来；
    AttachConsole(ATTACH_PARENT_PROCESS) 借用调用方终端，这样
    `RenPySlim.exe --version` 在 cmd / PowerShell 里看得见输出。
    双击启动时没有父控制台，此函数安静失败，不影响界面流程。
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        if not ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return
        # 不写死 encoding：真实控制台按自己的代码页解码，硬写 UTF-8 反而会花屏。
        sys.stdout = open("CONOUT$", "w", errors="replace", buffering=1)
        sys.stderr = open("CONOUT$", "w", errors="replace", buffering=1)
    except Exception:
        pass


def _classify_argv(argv) -> str:
    """把入口参数分成三类：cli（走无头 CLI）/ gui（开界面）/ bad（未知选项）。

    以 "-" 开头的参数一律不当路径：这正是 v0.17.2 之前把 --version 填进
    工程路径框的原因。已知子命令与信息开关交给 cli.py，口径与 AGENTS.md 一致。
    """
    if not argv:
        return "gui"
    first = argv[0]
    if first in INFO_FLAGS or first in CLI_SUBCOMMANDS:
        return "cli"
    if first.startswith("-"):
        return "bad"
    return "gui"


def _ensure_dependencies() -> None:
    """启动自检：从源码运行且忘装依赖时，给人话指引而非裸 traceback。
    窗口模式没有控制台可看，额外弹一个系统对话框。"""
    missing = rtools.missing_dependencies(gui=True)
    if not missing:
        return
    msg = (f"缺少 Python 依赖：{', '.join(missing)}\n\n"
           "请在仓库根目录先运行：\n"
           "    pip install -r requirements.txt\n"
           "然后重新启动本工具。\n"
           "（exe 发行版用户不会遇到此问题，依赖已随包内置）")
    try:
        print(msg, file=sys.stderr)
    except Exception:
        pass
    try:
        import tkinter
        from tkinter import messagebox
        _root = tkinter.Tk()
        _root.withdraw()
        messagebox.showerror("RenPySlim — 缺少依赖 / Missing dependencies", msg)
        _root.destroy()
    except Exception:
        pass
    sys.exit(1)

from rtools import runtime  # noqa: E402

DEFAULT_PORT = 52786
HOST = "127.0.0.1"


def _valid_port(port: object) -> bool:
    """端口号必须是 1..65535 的整数；0 只用于让系统临时分配端口。"""
    return (isinstance(port, int) and not isinstance(port, bool)
            and 1 <= port <= 65535)


def _port_free(port: int) -> bool:
    if not _valid_port(port):
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def _port_alive(port: int) -> bool | None:
    """探测已有实例；非法端口号返回 None，避免交给 socket 后抛 OverflowError。"""
    if not _valid_port(port):
        return None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        try:
            s.connect((HOST, port))
            return True
        except OSError:
            return False


def _pick_port() -> int:
    try:
        preferred = int(os.environ.get("RENPYTOOLS_PORT", "") or DEFAULT_PORT)
    except ValueError:
        preferred = DEFAULT_PORT
    if not _valid_port(preferred):
        preferred = DEFAULT_PORT
    if _port_free(preferred):
        return preferred
    # 首选被占：让系统分配一个空闲端口，绝不因端口问题启动失败
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def _running_instance_port() -> int | None:
    """已有实例在跑的话，返回它的端口。"""
    port = runtime.read_port()
    return port if port and _port_alive(port) else None


def _icon_search_paths() -> list[Path]:
    """托盘图标的候选位置，按优先级排列。

    两种运行形态的资产位置不同，缺一个都会静默降级成画的占位方块：
    - 源码运行 / PyInstaller 打包：<BASE>/assets/icon.png（_MEIPASS 或仓库根）
    - pip / pipx 安装：pyproject 的 data-files 把图标装到
      <sys.prefix>/share/renpyslim/assets/（见 pyproject.toml 的
      [tool.setuptools.data-files]），它不在 main.py 旁边
    """
    cands = [BASE / "assets" / "icon.png"]
    try:
        import sysconfig
        share = Path(sysconfig.get_path("data") or sys.prefix) / "share"
        cands += [share / "renpyslim" / "assets" / "icon.png",
                  Path(sys.prefix) / "share" / "renpyslim" / "assets" / "icon.png"]
    except Exception:
        pass
    return cands


def _make_icon_image():
    """托盘图标：优先用 assets 里的小狗图，找不到时画个备用图标。"""
    from PIL import Image, ImageDraw, ImageFont
    for bundled in _icon_search_paths():
        if not bundled.exists():
            continue
        try:
            img = Image.open(bundled).convert("RGBA")
            img.thumbnail((64, 64), Image.LANCZOS)
            return img
        except Exception:
            continue
    # 备用：蓝底圆角方块 + 白色 R
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([2, 2, 62, 62], radius=14, fill=(91, 140, 255, 255))
    try:
        font = ImageFont.load_default(size=40)
    except TypeError:          # 老版本 Pillow 不支持 size 参数
        font = ImageFont.load_default()
    bbox = d.textbbox((0, 0), "R", font=font)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text(((64 - w) / 2 - bbox[0], (64 - h) / 2 - bbox[1]), "R",
           font=font, fill=(255, 255, 255, 255))
    return img


def _has_gui_session() -> bool:
    """判断当前是否有可用的图形会话（无头 Linux 容器/SSH 返回 False）。"""
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _open_browser_when_ready(host: str, port: int, url: str, timeout: float = 10.0) -> None:
    """轮询等待本地端口就绪后再打开浏览器，避免冷启动慢时首屏连接被拒。"""
    import socket
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.3):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.15)


def _start_tray(url: str, display_url: str = ""):
    """启动托盘图标（失败或无图形会话时静默跳过）。

    url 是带会话令牌的地址（点开才有写权限），display_url 是不含令牌的
    展示地址（工具提示/日志）。两者分开：令牌只该出现在浏览器地址里。
    """
    if os.environ.get("RENPYSLIM_NO_TRAY") == "1" or not _has_gui_session():
        return None
    try:
        import pystray
    except Exception:
        return None
    try:
        menu = pystray.Menu(
            pystray.MenuItem("打开 RenPySlim",
                             lambda *_: webbrowser.open(url), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出工具",
                             lambda icon, _item: (icon.stop(), runtime.terminate())),
        )
        icon = pystray.Icon("renpyslim", _make_icon_image(),
                            f"RenPySlim 运行中 · {display_url or url}", menu)
        threading.Thread(target=icon.run, daemon=True).start()
        return icon
    except Exception:
        return None


def _strip_macos_psn(argv: list[str]) -> list[str]:
    # macOS LaunchServices 双击 .app 时可能注入 -psn_0_xxxxx 参数
    return [a for a in argv if not a.startswith("-psn_")]


def main() -> None:
    if sys.platform == "darwin":
        try:
            from rtools.macos_bundle import ensure_macos_homebrew_path
            ensure_macos_homebrew_path()
        except Exception:
            pass
    # 只在 macOS 上剥 -psn_*：那是 LaunchServices 双击 .app 时注入的。
    # 其它平台照旧交给 _classify_argv 判定——那里 "-psn_0_1" 属于未知选项，
    # 会走退出码 2 的报错分支；无差别剥离会让它在 Windows/Linux 上被静默吞掉。
    argv = (_strip_macos_psn(sys.argv[1:])
            if sys.platform == "darwin" else sys.argv[1:])
    kind = _classify_argv(argv)

    # 命令行形态：交给无头 CLI（--version / --help / analyze 等子命令）。
    # 先把输出接回调用方终端，窗口版 exe 才看得见结果。
    if kind == "cli":
        _attach_parent_console()
        from cli import main as cli_main
        sys.exit(cli_main(argv))

    if kind == "bad":
        _attach_parent_console()
        print(f"未知选项：{argv[0]}", file=sys.stderr)
        prog = Path(sys.argv[0]).name or "renpyslim"
        print(f"用法：{prog} [工程目录|压缩包]    或    "
              f"{prog} --version / --help / <子命令>", file=sys.stderr)
        sys.exit(BAD_OPTION_EXIT)

    # 只有确认要用界面了才做依赖自检：--version 之类不依赖第三方包，
    # 不该在缺依赖的机器上先弹一个缺依赖对话框。
    _ensure_dependencies()

    # 拖拽/命令行传入的路径（系统拖拽会自动加引号并作为参数传入）
    path_arg = argv[0] if argv else None

    # 已有实例在运行：不重复启动，把路径转给老实例（新开一个标签页）
    existing = _running_instance_port()
    if existing:
        # 老实例的会话令牌在本进程里拿不到（令牌只存在它的内存/环境里），
        # 所以这里打开的标签页是**只读**的：页面会显示"没有写入权限"的横幅，
        # 并指引用户从托盘图标重新打开（托盘用的是带令牌的地址）。
        webbrowser.open(f"http://{HOST}:{existing}/"
                        + ("?open=" + urllib.parse.quote(path_arg, safe="")
                           if path_arg else ""))
        print("RenPySlim 已在运行。新开的标签页没有写入权限，"
              "要从托盘图标「打开 RenPySlim」重新打开界面才能操作。", flush=True)
        return

    port = _pick_port()
    runtime.write_port(port)

    # 会话令牌：只在真正拉起 GUI 时启用（web.app 读到环境变量才校验）。
    # 交给浏览器的路径是 URL 参数，前端落到 sessionStorage 后立刻从地址栏抹掉。
    # 只校验写操作，所以 CI 的 `curl /api/env` 与发版的 urllib 探活不受影响。
    from web.app import issue_token
    token = issue_token()

    base = f"http://{HOST}:{port}/"
    qs = []
    if path_arg:
        qs.append("open=" + urllib.parse.quote(path_arg, safe=""))
    qs.append("t=" + urllib.parse.quote(token, safe=""))
    url = base + "?" + "&".join(qs)     # 带令牌：只交给浏览器
    # 打印/托盘提示一律用不含令牌的地址：控制台输出经常被贴进 issue，
    # 托盘提示还可能被截图，令牌不该出现在这两处。
    display = base

    if os.environ.get("RENPYSLIM_NO_BROWSER") != "1" and _has_gui_session():
        threading.Thread(
            target=_open_browser_when_ready, args=(HOST, port, url), daemon=True
        ).start()
    else:
        print(f"RenPySlim 本地服务已启动：{display}", flush=True)
    _start_tray(url, display)

    import uvicorn
    from web.app import app  # noqa: F401

    print(f"RenPySlim 已启动：{display}")
    print("退出方式：托盘图标右键→退出工具，或界面里的“退出工具”按钮。")
    try:
        uvicorn.run(app, host=HOST, port=port, log_level="warning")
    finally:
        runtime.clear()


if __name__ == "__main__":
    main()
