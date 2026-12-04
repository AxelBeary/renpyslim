"""PR-04 cross-platform tests: headless Linux, async file manager, Windows->POSIX exec bit, WSL exe filter, decode_output."""
from __future__ import annotations

import os
import stat
import subprocess
import sys

import pytest
from pathlib import Path
from unittest.mock import patch

import main as main_mod
from rtools import apk, archives, procutil
from web import app as web_app


def test_headless_linux_skips_gui_session(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert main_mod._has_gui_session() is False
    assert main_mod._start_tray("http://127.0.0.1:52786/") is None


def test_linux_open_in_desktop_uses_async_popen(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    f = tmp_path / "demo.zip"
    f.write_bytes(b"pk")

    # Popen 的返回值会被 wait() 做"启动确认"（见 _open_in_desktop 的注释），
    # 所以桩对象要带 wait()：GUI 文件管理器正常是"一直活着"，用
    # TimeoutExpired 模拟，正好覆盖"仍在运行 -> 认为交接成功"这条分支。
    class _AliveProc:
        def poll(self):
            return None

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("nautilus", timeout)

    launched = []
    with patch("shutil.which", side_effect=lambda x: "/usr/bin/nautilus" if x == "nautilus" else None), \
         patch.object(subprocess, "Popen", side_effect=lambda cmd, **kw: launched.append((cmd, kw)) or _AliveProc()):
        web_app._open_in_desktop(f, select=True)
    assert launched and launched[0][0] == ["nautilus", "--select", str(f)]
    assert launched[0][1].get("start_new_session") is True


def test_linux_open_in_desktop_refuses_to_fake_success(tmp_path: Path, monkeypatch):
    """命令起来了但立刻失败，不能当成功（否则界面提示"已打开"却没有窗口）。"""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    monkeypatch.setattr(web_app, "_REVEAL_GRACE", 0.05)

    class _Died:
        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

    with patch("shutil.which", side_effect=lambda x: "/usr/bin/" + x), \
         patch.object(subprocess, "Popen", return_value=_Died()):
        with pytest.raises(OSError):
            web_app._open_in_desktop(tmp_path, select=False)


def test_set_unix_mode_preserves_owner_rw_bits(tmp_path: Path):
    """只读成员的权限位还原：用户读写位必须补回，可执行位只在 POSIX 生效。

    分两段断言，因为 Windows 的 os.chmod 只认只读位（S_IWRITE），
    **不表达执行位**——实测把 0o555 传给 Windows 得到的是 0o666。
    旧版把 `mode & S_IXUSR` 写在平台无关处，等于让这条测试在
    Windows（一等公民平台）上恒红；执行位的真实语义在 POSIX 用例里验。
    """
    f = tmp_path / "readonly.sh"
    f.write_text("#!/bin/sh\n", encoding="utf-8")
    archives._set_unix_mode(str(f), 0o555, is_dir=False)
    mode = stat.S_IMODE(os.stat(f).st_mode)
    # 平台无关：绝不能因为包里写了只读位，就把解出来的文件锁成不可覆盖
    assert mode & stat.S_IWUSR
    if os.name == "posix":
        assert mode & stat.S_IXUSR


def test_procutil_decode_output_handles_utf8_and_gbk():
    assert procutil.decode_output("你好".encode("utf-8")) == "你好"
    gbk_bytes = "错误".encode("gbk")
    decoded = procutil.decode_output(gbk_bytes)
    assert isinstance(decoded, str) and len(decoded) > 0


def test_apk_posix_rejects_exe_and_bat_even_if_executable(tmp_path: Path, monkeypatch):
    if os.name == "nt":
        return
    bt = tmp_path / "build-tools" / "34.0.0"
    bt.mkdir(parents=True)
    z = bt / "zipalign.exe"
    s = bt / "apksigner.bat"
    z.write_bytes(b"MZ")
    s.write_text("@echo off\n", encoding="utf-8")
    os.chmod(z, 0o755)
    os.chmod(s, 0o755)
    assert apk.find_build_tools(str(tmp_path)) == (None, None)
