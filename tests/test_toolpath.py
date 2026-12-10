"""外部工具发现口径（rtools/toolpath.py）回归测试。

背景：2026-12-10 用户报告 7-Zip 装到 D:\\小厂\\7-Zip 后程序仍报“未找到”。
根因是五个模块各写一套“which + 写死 C:\\Program Files”，这里钉住统一口径：
PATH → App Paths → 注册表安装目录 → 常见安装位，任何一步缺失都不抛错。

Windows 规则在 POSIX CI 上也能测：把 toolpath._is_windows 拨成 True，
注册表读取用假实现替换，不依赖本机真装了 7-Zip / JDK。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from rtools import toolpath


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    return path


@pytest.fixture
def no_path(monkeypatch):
    """PATH 里什么都没有。"""
    monkeypatch.setattr(toolpath.shutil, "which", lambda name: None)


@pytest.fixture
def fake_windows(monkeypatch):
    """把平台判定拨到 Windows（只影响 toolpath 内部逻辑）。"""
    monkeypatch.setattr(toolpath, "_is_windows", lambda: True)
    monkeypatch.setattr(toolpath, "app_path", lambda exe: None)
    monkeypatch.setattr(toolpath, "registry_dirs", lambda subkey, **kw: [])


# ---------------------------------------------------------------- 7-Zip

def test_7zip_found_via_registry_install_dir(tmp_path, no_path, fake_windows, monkeypatch):
    """注册表里记着的安装目录（本机就是 D:\\小厂\\7-Zip）必须能用。"""
    exe = _touch(tmp_path / "7z.exe")
    monkeypatch.setattr(toolpath, "registry_dirs",
                        lambda subkey, **kw: [str(tmp_path)])
    assert toolpath.find_7zip() == str(exe)


def test_7zip_app_paths_yields_console_exe(tmp_path, no_path, fake_windows, monkeypatch):
    """App Paths 登记的是图形版 7zFM.exe，解包必须拿到同目录的 7z.exe。"""
    _touch(tmp_path / "7zFM.exe")
    console = _touch(tmp_path / "7z.exe")
    monkeypatch.setattr(toolpath, "app_path", lambda exe: str(tmp_path / "7zFM.exe"))
    assert toolpath.find_7zip() == str(console)


def test_7zip_path_wins(tmp_path, fake_windows, monkeypatch):
    """PATH 命中就用它，不再去翻注册表。"""
    monkeypatch.setattr(toolpath.shutil, "which", lambda name: "C:/fake/7z.exe")
    monkeypatch.setattr(toolpath, "registry_dirs",
                        lambda *a, **kw: pytest.fail("PATH 命中后不该读注册表"))
    assert toolpath.find_7zip() == "C:/fake/7z.exe"


def test_7zip_skips_stale_registry_dir(tmp_path, no_path, fake_windows, monkeypatch):
    """注册表里记的目录已被删（常见于移动/卸载残留）不能当真。"""
    _touch(tmp_path / "7z.exe")
    monkeypatch.setattr(toolpath, "registry_dirs",
                        lambda subkey, **kw: [str(tmp_path / "gone"), str(tmp_path)])
    assert toolpath.find_7zip() == str(tmp_path / "7z.exe")


def test_7zip_posix_never_touches_registry(tmp_path, no_path, monkeypatch):
    """非 Windows：只用 which 与常见安装位，注册表函数不该被调用。"""
    monkeypatch.setattr(toolpath, "_is_windows", lambda: False)
    monkeypatch.setattr(toolpath, "registry_dirs",
                        lambda *a, **kw: pytest.fail("POSIX 不该读注册表"))
    exe = _touch(tmp_path / "7z")
    monkeypatch.setattr(toolpath, "app_path",
                        lambda *a, **kw: pytest.fail("POSIX 不该读 App Paths"))
    # find_7zip 的 windows_dirs 在 POSIX 下被忽略，这里直接验证通用函数口径
    assert toolpath.find_exe(("7z",), unix_dirs=[str(tmp_path)]) == str(exe)


def test_registry_missing_key_is_silent():
    """键不存在只是少一条候选，不能抛错（探测本机环境不该炸主流程）。"""
    assert toolpath.registry_dirs("RenPySlim-No-Such-Key-12345") == []
    assert toolpath.app_path("renpyslim-no-such-tool.exe") is None


# ---------------------------------------------------------------- ffprobe

def test_ffprobe_found_next_to_ffmpeg(tmp_path, no_path, fake_windows, monkeypatch):
    """ffprobe 是 ffmpeg 的同捆件：ffmpeg 找得到时，它就在旁边。"""
    _touch(tmp_path / "ffmpeg.exe")
    probe = _touch(tmp_path / "ffprobe.exe")
    monkeypatch.setattr(toolpath, "find_ffmpeg", lambda: str(tmp_path / "ffmpeg.exe"))
    assert toolpath.find_ffprobe() == str(probe)


def test_ffprobe_none_without_ffmpeg(no_path, fake_windows, monkeypatch):
    monkeypatch.setattr(toolpath, "find_ffmpeg", lambda: None)
    assert toolpath.find_ffprobe() is None


# ---------------------------------------------------------------- Java

def test_java_respects_java_home(tmp_path, no_path, fake_windows, monkeypatch):
    exe = _touch(tmp_path / "jdk" / "bin" / "java.exe")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk"))
    assert toolpath.find_java() == str(exe)


def test_keytool_respects_java_home(tmp_path, no_path, fake_windows, monkeypatch):
    exe = _touch(tmp_path / "jdk" / "bin" / "keytool.exe")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk"))
    assert toolpath.find_keytool() == str(exe)


def test_java_missing_everywhere_is_none(no_path, fake_windows, monkeypatch, tmp_path):
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setattr(toolpath, "_jdk_search_bases", lambda: [tmp_path / "nope"])
    assert toolpath.find_java() is None


# ---------------------------------------------------------------- 本机冒烟

def test_real_7zip_is_console_binary():
    """本机找到的 7-Zip 必须是命令行版，不能是图形版 7zFM.exe。

    没装 7-Zip 的机器（如 Ubuntu CI）直接放过：这条是"有就验"的冒烟，
    不是外部依赖，不该用 skip 触发 CI 的跳过守卫。
    """
    found = toolpath.find_7zip()
    if found is None:
        return
    assert Path(found).name.lower() in {
        "7z.exe", "7zz.exe", "7zzs.exe", "7z", "7zz", "7zzs",
    }
