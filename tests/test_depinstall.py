"""环境状态「一键下载安装」回归测试（全部离线，不访问真实网络）。

覆盖：官方来源解析与校验值选择、下载/校验/解压/落位/清理、取消、
受管工具目录纳入工具发现、环境接口与安装/卸载接口。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import pytest

from rtools import depinstall, packager, procutil, sdk as sdk_mod, toolpath
from rtools.models import Progress


@pytest.fixture(autouse=True)
def isolated_packager_config(tmp_path, monkeypatch):
    """packager 的配置固定在 ~/.renpytools；测试里不能碰真实用户配置。"""
    cfg_dir = tmp_path / "renpytools"
    monkeypatch.setattr(packager, "CONFIG_DIR", cfg_dir)
    monkeypatch.setattr(packager, "CONFIG_FILE", cfg_dir / "config.json")


@pytest.fixture(autouse=True)
def isolated_defender(monkeypatch):
    """默认视为没有 Defender；需要测扫描的用例自己覆盖。"""
    monkeypatch.setattr(depinstall, "_find_defender_cli", lambda: None)


class _FakeResponse:
    """最小 urlopen 响应：只实现下载器用到的接口。"""

    def __init__(self, payload: bytes, url: str, length: bool = True):
        self._data = payload
        self._pos = 0
        self._url = url
        self.headers = {"Content-Length": str(len(payload))} if length else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        end = len(self._data) if size is None or size < 0 else self._pos + size
        chunk = self._data[self._pos:end]
        self._pos = end
        return chunk

    def geturl(self) -> str:
        return self._url


def _fake_urlopen(payload: bytes, url: str | None = None, length: bool = True):
    target = url or ("https://github.com/GyanD/codexffmpeg/"
                     "releases/download/9.1/ffmpeg-9.1-full_build.zip")

    def opener(req, timeout=None, allowed_hosts=None):
        return _FakeResponse(payload, target, length)

    return opener


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _ffmpeg_source(blob: bytes) -> dict:
    url = ("https://github.com/GyanD/codexffmpeg/releases/download/9.1/"
           "ffmpeg-9.1-full_build.zip")
    return {
        "tool": "ffmpeg",
        "name": "FFmpeg 9.1",
        "version": "9.1",
        "filename": "ffmpeg-9.1-full_build.zip",
        "url": url,
        "urls": [url],
        "sha256": hashlib.sha256(blob).hexdigest(),
        "size": len(blob),
    }


def _sdk_source(blob: bytes) -> dict:
    url = "https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip"
    return {
        "tool": "sdk",
        "name": "Ren'Py SDK 8.6.2",
        "version": "8.6.2",
        "filename": "renpy-8.6.2-sdk.zip",
        "url": url,
        "urls": [url],
        "sha256": hashlib.sha256(blob).hexdigest(),
        "size": len(blob),
    }


def _windows(monkeypatch):
    monkeypatch.setattr(depinstall, "platform_supported", lambda: True)


# ---------------------------------------------------------------- 来源解析

def test_parse_sha256_section_ignores_other_hashes_and_signature(monkeypatch):
    src = "\n".join([
        "-----BEGIN PGP SIGNED MESSAGE-----",
        "Hash: SHA512",
        "# md5",
        "0" * 32 + " renpy-8.6.2-sdk.zip",
        "# sha1",
        "1" * 40 + " renpy-8.6.2-sdk.zip",
        "# sha256",
        "a" * 64 + " renpy-8.6.2-sdk.zip",
        "b" * 64 + " other.zip",
        "-----BEGIN PGP SIGNATURE-----",
    ])
    assert depinstall._parse_sha256_section(src, "renpy-8.6.2-sdk.zip") == "a" * 64
    assert depinstall._parse_sha256_section(src, "other.zip") == "b" * 64
    assert depinstall._parse_sha256_section(src, "missing.zip") is None


SDK_862_SHA256 = "a740bb9c3268ebf9d78ea5f121c63ea6bcdfd7bd4ff6e5b139b8a8dbc56b6e97"
_FIXTURES = Path(__file__).resolve().parent / "fixtures"
RENPY_CHECKSUMS_URL_862 = "https://www.renpy.org/dl/8.6.2/checksums.txt"


def _renpy_checksums_862() -> str:
    return (_FIXTURES / "renpy-checksums-8.6.2.txt").read_text(encoding="utf-8")


GITHUB_SDK_URL = ("https://github.com/renpy/renpy/releases/download/"
                  "8.6.2.26112614/renpy-8.6.2-sdk.zip")


def _sdk_release(digest: str | None = SDK_862_SHA256,
                 url: str = GITHUB_SDK_URL) -> str:
    asset = {
        "name": "renpy-8.6.2-sdk.zip",
        "browser_download_url": url,
        "size": 164555105,
    }
    if digest is not None:
        asset["digest"] = "sha256:" + digest
    return json.dumps({
        "tag_name": "8.6.2.26112614",
        "draft": False,
        "prerelease": False,
        "assets": [asset],
    })


def _sdk_fetch(release: str, checksums: str | None = None):
    checksums = _renpy_checksums_862() if checksums is None else checksums

    def fake_fetch(url, what, cancel=None):
        if url == depinstall.RENPY_RELEASE_API:
            return release
        if url == RENPY_CHECKSUMS_URL_862:
            return checksums
        raise AssertionError(url)
    return fake_fetch


def test_resolve_sdk_source_verifies_pgp_and_cross_checks_github(monkeypatch):
    monkeypatch.setattr(depinstall, "_fetch_text", _sdk_fetch(_sdk_release()))
    src = depinstall.resolve_sdk_source()
    assert src["version"] == "8.6.2"
    assert src["filename"] == "renpy-8.6.2-sdk.zip"
    assert src["url"] == "https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip"
    assert src["urls"] == [
        "https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip",
        GITHUB_SDK_URL,
    ]
    assert src["sha256"] == SDK_862_SHA256
    assert src["size"] == 164555105


def test_resolve_sdk_source_allows_missing_github_digest_with_valid_pgp(monkeypatch):
    # 信任锚是 PGP 签名，不是 GitHub API 的可选 digest 字段。
    monkeypatch.setattr(depinstall, "_fetch_text", _sdk_fetch(_sdk_release(None)))
    src = depinstall.resolve_sdk_source()
    assert src["sha256"] == SDK_862_SHA256


def test_resolve_sdk_source_refuses_github_digest_mismatch(monkeypatch):
    monkeypatch.setattr(depinstall, "_fetch_text", _sdk_fetch(_sdk_release("c" * 64)))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_sdk_source()
    assert excinfo.value.code == "dep_checksum_failed"
    assert "不一致" in str(excinfo.value)


def test_resolve_sdk_source_refuses_tampered_signed_checksums(monkeypatch):
    checksums = _renpy_checksums_862()
    tampered = checksums.replace(SDK_862_SHA256, "b" + SDK_862_SHA256[1:])
    assert tampered != checksums
    monkeypatch.setattr(depinstall, "_fetch_text", _sdk_fetch(_sdk_release(), tampered))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_sdk_source()
    assert excinfo.value.code == "dep_signature_failed"


def test_resolve_sdk_source_requires_signed_hash_for_filename(monkeypatch):
    monkeypatch.setattr(
        depinstall.renpy_release, "verify_checksums",
        lambda text: "# sha256\n" + "e" * 64 + " other.zip\n")
    monkeypatch.setattr(depinstall, "_fetch_text", _sdk_fetch(_sdk_release()))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_sdk_source()
    assert excinfo.value.code == "dep_checksum_failed"
    assert "校验文件" in str(excinfo.value)


def test_resolve_sdk_source_ignores_non_official_asset_url(monkeypatch):
    evil_url = "https://evil.example/renpy-8.6.2-sdk.zip"
    monkeypatch.setattr(depinstall, "_fetch_text",
                        lambda url, what, cancel=None: _sdk_release(url=evil_url))
    with pytest.raises(depinstall.DepInstallError):
        depinstall.resolve_sdk_source()


FFMPEG_9_1_URL = ("https://github.com/GyanD/codexffmpeg/releases/download/"
                  "9.1/ffmpeg-9.1-full_build.zip")
FFMPEG_9_1_SHA256 = ("f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48")
FFMPEG_9_1_SIZE = 264268459
WINGET_MANIFEST_URL = (
    depinstall._FFMPEG_WINGET_MANIFEST_BASE + "9.1/Gyan.FFmpeg.installer.yaml")


def _gyan_release(digest: str | None = FFMPEG_9_1_SHA256, tag: str = "9.1",
                  url: str = FFMPEG_9_1_URL, draft: bool = False,
                  prerelease: bool = False, with_asset: bool = True) -> str:
    asset = {
        "name": f"ffmpeg-{tag}-full_build.zip",
        "browser_download_url": url,
        "size": FFMPEG_9_1_SIZE,
    }
    if digest is not None:
        asset["digest"] = "sha256:" + digest
    return json.dumps({
        "tag_name": tag, "draft": draft, "prerelease": prerelease,
        "assets": [asset] if with_asset else [],
    })


def _winget_manifest_text(sha256: str = FFMPEG_9_1_SHA256) -> str:
    text = (_FIXTURES / "gyan-ffmpeg-installer-9.1.yaml").read_text(
        encoding="utf-8")
    if sha256.upper() != FFMPEG_9_1_SHA256.upper():
        assert FFMPEG_9_1_SHA256.upper() in text
        text = text.replace(FFMPEG_9_1_SHA256.upper(), sha256.upper())
    return text


def _ffmpeg_fetch(release: str, manifest: str | None = None,
                  manifest_error: Exception | None = None,
                  manifest_url: str = WINGET_MANIFEST_URL):
    manifest = _winget_manifest_text() if manifest is None else manifest

    def fake_fetch(url, what, cancel=None):
        if url == depinstall.FFMPEG_RELEASE_API:
            return release
        if url == manifest_url:
            if manifest_error is not None:
                raise manifest_error
            return manifest
        raise AssertionError(url)
    return fake_fetch


def test_resolve_ffmpeg_source_cross_checks_winget_manifest(monkeypatch):
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release()))
    src = depinstall.resolve_ffmpeg_source()
    assert src["version"] == "9.1"
    assert src["filename"] == "ffmpeg-9.1-full_build.zip"
    assert src["sha256"] == FFMPEG_9_1_SHA256
    assert src["size"] == FFMPEG_9_1_SIZE
    assert src["url"] == src["urls"][0] == FFMPEG_9_1_URL


def test_resolve_ffmpeg_source_refuses_missing_or_mismatched_hash(monkeypatch):
    # 缺 GitHub digest
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(digest=None)))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_ffmpeg_source()
    assert excinfo.value.code == "dep_source_failed"
    assert "SHA-256" in str(excinfo.value)

    # GitHub digest 与 WinGet 清单哈希不一致
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(),
                                      _winget_manifest_text("e" * 64)))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_ffmpeg_source()
    assert excinfo.value.code == "dep_checksum_failed"
    assert "不一致" in str(excinfo.value)

    # 清单结构不符合预期（没有安装项）
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(),
                                      'PackageIdentifier: Gyan.FFmpeg\n'
                                      'PackageVersion: "9.1"\n'))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_ffmpeg_source()
    assert excinfo.value.code == "dep_manifest_invalid"


def test_resolve_ffmpeg_source_reports_missing_winget_manifest(monkeypatch):
    missing = depinstall.DepInstallError(
        "获取 WinGet 仓库的 FFmpeg 安装清单失败：服务器返回 HTTP 404。",
        code="dep_source_failed", params={"status": 404})
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(), manifest_error=missing))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.resolve_ffmpeg_source()
    assert excinfo.value.code == "dep_manifest_missing"
    assert excinfo.value.params == {"version": "9.1"}


def test_resolve_ffmpeg_source_refuses_unstable_or_bad_release(monkeypatch):
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(tag="master")))
    with pytest.raises(depinstall.DepInstallError):
        depinstall.resolve_ffmpeg_source()
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(prerelease=True)))
    with pytest.raises(depinstall.DepInstallError):
        depinstall.resolve_ffmpeg_source()
    monkeypatch.setattr(depinstall, "_fetch_text",
                        _ffmpeg_fetch(_gyan_release(url="https://evil.example/x.zip")))
    with pytest.raises(depinstall.DepInstallError):
        depinstall.resolve_ffmpeg_source()


# ---------------------------------------------------------------- 受管目录 / 工具发现

def test_managed_dirs_follow_renpyslim_home(tmp_path, monkeypatch):
    home = tmp_path / "custom-home"
    monkeypatch.setenv("RENPYSLIM_HOME", str(home))
    assert toolpath.managed_tools_dir() == home / "tools"
    assert toolpath.managed_ffmpeg_dir() == home / "tools" / "ffmpeg"
    assert toolpath.managed_sdk_root() == home / "tools" / "sdk"


def test_find_ffmpeg_and_ffprobe_see_managed_dir(monkeypatch):
    exe = toolpath.managed_ffmpeg_dir() / "ffmpeg.exe"
    probe = toolpath.managed_ffmpeg_dir() / "ffprobe.exe"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"fake ffmpeg")
    probe.write_bytes(b"fake ffprobe")
    monkeypatch.setattr(toolpath.shutil, "which", lambda name: None)
    monkeypatch.setattr(toolpath, "_is_windows", lambda: True)
    monkeypatch.setattr(toolpath, "app_path", lambda exe_name: None)
    monkeypatch.setattr(toolpath, "registry_dirs", lambda *a, **kw: [])
    monkeypatch.setattr(toolpath, "_bundled_bin_dirs", lambda: [])
    monkeypatch.setattr(toolpath, "_winget_links", lambda: [])
    assert toolpath.find_ffmpeg() == str(exe)
    assert toolpath.find_ffprobe() == str(probe)


def test_packager_lists_managed_sdk_candidates(monkeypatch):
    root = toolpath.managed_sdk_root()
    sdk_dir = root / "renpy-8.6.2-sdk"
    sdk_dir.mkdir(parents=True, exist_ok=True)
    (sdk_dir / "renpy.exe").write_bytes(b"fake launcher")
    assert packager._managed_sdk_candidates() == [str(sdk_dir)]
    # 受管目录里的 SDK 命中 is_managed_sdk；路径包含关系按前缀比较也不误判
    assert depinstall.is_managed_sdk(str(sdk_dir)) is True
    evil = root.parent / "tools-evil" / "sdk"
    evil.mkdir(parents=True, exist_ok=True)
    assert depinstall.is_managed_sdk(str(evil)) is False
    assert depinstall._is_within(evil, root) is False


# ---------------------------------------------------------------- 安装主流程

def test_install_ffmpeg_downloads_verifies_extracts_and_places(monkeypatch):
    _windows(monkeypatch)
    blob = _zip_bytes({
        "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffmpeg.exe": b"fake-exe",
        "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffprobe.exe": b"fake-probe",
        "ffmpeg-n9.1-latest-win64-gpl-9.1/LICENSE.txt": b"license text",
    })
    src = _ffmpeg_source(blob)
    monkeypatch.setattr(depinstall, "resolve_ffmpeg_source", lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_verify_ffmpeg",
                        lambda payload, expected=None: None)
    monkeypatch.setattr(depinstall, "_urlopen", _fake_urlopen(blob))
    events = []
    progress = Progress(lambda stage, message, code=None, params=None:
                        events.append((stage, code, params)))

    result = depinstall.install_tool("ffmpeg", progress=progress)

    final = toolpath.managed_ffmpeg_dir()
    assert result["tool"] == "ffmpeg"
    assert result["path"] == str(final)
    assert (final / "ffmpeg.exe").read_bytes() == b"fake-exe"
    assert (final / "ffprobe.exe").read_bytes() == b"fake-probe"
    assert (final / "LICENSE.txt").read_bytes() == b"license text"
    codes = [e[1] for e in events if e[1]]
    assert "dep_download" in codes and "dep_extract" in codes
    assert "dep_confirm" in codes and "dep_done" in codes
    # 进度事件带百分比
    dl = [e for e in events if e[1] == "dep_download"]
    assert all("pct" in (e[2] or {}) and "name" in (e[2] or {}) for e in dl)
    # 不留下临时目录
    assert not list(toolpath.managed_tools_dir().glob(".*staging-*"))
    assert depinstall.is_managed_ffmpeg() is True


def test_install_sdk_places_version_folder_and_uninstalls(monkeypatch):
    _windows(monkeypatch)
    blob = _zip_bytes({
        "renpy-8.6.2-sdk/renpy.exe": b"fake launcher",
        "renpy-8.6.2-sdk/renpy.sh": b"#!/bin/sh\n",
        "renpy-8.6.2-sdk/lib/keep.txt": b"data",
    })
    src = _sdk_source(blob)
    monkeypatch.setattr(depinstall, "resolve_sdk_source", lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_verify_sdk",
                        lambda payload, expected=None: None)
    monkeypatch.setattr(depinstall, "_urlopen", _fake_urlopen(blob))

    result = depinstall.install_tool("sdk")
    installed = toolpath.managed_sdk_root() / "renpy-8.6.2-sdk"
    assert Path(result["path"]) == installed
    assert sdk_mod.is_sdk_dir(str(installed)) is True
    if sys.platform != "win32":
        # 本用例在 POSIX 上模拟 Windows 安装；zip 解出的 renpy.sh 没有执行位，
        # 补上后 packager 的 POSIX 候选过滤才能识别这份受管 SDK。
        launcher = installed / "renpy.sh"
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    assert packager._managed_sdk_candidates() == [str(installed)]
    assert depinstall.managed_flags(str(installed))["sdk"] is True

    removed = depinstall.uninstall_tool("sdk")
    assert removed["removed"] is True
    assert not toolpath.managed_sdk_root().exists()
    assert depinstall.is_managed_sdk(str(installed)) is False


def test_checksum_mismatch_cleans_staging_and_keeps_existing(monkeypatch):
    _windows(monkeypatch)
    blob = _zip_bytes({
        "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffmpeg.exe": b"fake-exe",
        "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffprobe.exe": b"fake-probe",
    })
    src = _ffmpeg_source(blob)
    src["sha256"] = "0" * 64
    monkeypatch.setattr(depinstall, "resolve_ffmpeg_source", lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_urlopen", _fake_urlopen(blob))
    existing = toolpath.managed_ffmpeg_dir()
    existing.mkdir(parents=True, exist_ok=True)
    (existing / "ffmpeg.exe").write_bytes(b"old-exe")

    with pytest.raises(depinstall.DepInstallError, match="SHA-256"):
        depinstall.install_tool("ffmpeg")
    # 失败不替换旧安装、不留 staging
    assert (existing / "ffmpeg.exe").read_bytes() == b"old-exe"
    assert not list(toolpath.managed_tools_dir().glob(".*staging-*"))


def test_cancel_during_download_leaves_nothing(monkeypatch):
    _windows(monkeypatch)
    blob = b"x" * (700 * 1024)
    src = _ffmpeg_source(blob)
    monkeypatch.setattr(depinstall, "resolve_ffmpeg_source", lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_urlopen", _fake_urlopen(blob))
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] >= 4

    with pytest.raises(procutil.TaskCancelled):
        depinstall.install_tool("ffmpeg", cancel=cancel)
    assert not toolpath.managed_ffmpeg_dir().exists()
    assert not list(toolpath.managed_tools_dir().glob(".*staging-*"))


def test_install_rejects_unknown_id_and_non_windows(monkeypatch):
    with pytest.raises(depinstall.DepInstallError):
        depinstall.install_tool("7zip")
    _windows(monkeypatch)
    with pytest.raises(depinstall.DepInstallError):
        depinstall.install_tool("unknown")
    monkeypatch.setattr(depinstall, "platform_supported", lambda: False)
    with pytest.raises(depinstall.DepInstallError, match="Windows"):
        depinstall.install_tool("ffmpeg")


def test_uninstall_only_for_existing_managed_copy(monkeypatch):
    with pytest.raises(depinstall.DepInstallError):
        depinstall.uninstall_tool("ffmpeg")
    with pytest.raises(depinstall.DepInstallError):
        depinstall.uninstall_tool("7zip")


def test_verify_sdk_accepts_bare_version_output(tmp_path, monkeypatch):
    # 真实 8.6.2 的 renpy.exe --version 只打印 "8.6.2.26112614"，没有 Ren'Py 前缀
    sdk_dir = tmp_path / "renpy-8.6.2-sdk"
    sdk_dir.mkdir()
    (sdk_dir / "renpy.exe").write_bytes(b"fake launcher")
    monkeypatch.setattr(depinstall, "_run_version_command",
                        lambda args, timeout=90.0: (0, "8.6.2.26112614\r\n"))
    depinstall._verify_sdk(tmp_path, "8.6.2")
    with pytest.raises(depinstall.DepInstallError, match="不一致"):
        depinstall._verify_sdk(tmp_path, "9.0.0")
    monkeypatch.setattr(depinstall, "_run_version_command",
                        lambda args, timeout=90.0: (0, ""))
    with pytest.raises(depinstall.DepInstallError):
        depinstall._verify_sdk(tmp_path)


def test_verify_ffmpeg_checks_expected_version(tmp_path, monkeypatch):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "ffmpeg.exe").write_bytes(b"x")
    (payload / "ffprobe.exe").write_bytes(b"x")

    def fake_run(args, timeout=60.0):
        if args[0].endswith("ffmpeg.exe"):
            return 0, "ffmpeg version n9.1-test"
        return 0, "ffprobe version n9.1-test"

    monkeypatch.setattr(depinstall, "_run_version_command", fake_run)
    depinstall._verify_ffmpeg(payload, "9.1")
    with pytest.raises(depinstall.DepInstallError, match="不一致"):
        depinstall._verify_ffmpeg(payload, "8.1")


def test_download_refuses_non_whitelisted_host_and_oversize(
        tmp_path, monkeypatch):
    progress = Progress(None)
    with pytest.raises(depinstall.DepInstallError, match="白名单"):
        depinstall._download_to(
            "https://evil.example/ffmpeg.zip", tmp_path / "x.zip",
            expected_sha256="0" * 64, label="FFmpeg", p=progress,
            total_hint=1, cancel=None)
    monkeypatch.setattr(depinstall, "_MAX_DOWNLOAD_BYTES", 10)
    with pytest.raises(depinstall.DepInstallError, match="上限"):
        depinstall._download_to(
            "https://github.com/GyanD/codexffmpeg/releases/download/"
            "9.1/ffmpeg-9.1-full_build.zip", tmp_path / "y.zip",
            expected_sha256="0" * 64,
            label="FFmpeg", p=progress, total_hint=100, cancel=None)

    # Content-Length 缺失时也要在流式下载过程中拦截超限
    payload = b"x" * 100
    monkeypatch.setattr(depinstall, "_urlopen",
                        _fake_urlopen(payload, length=False))
    with pytest.raises(depinstall.DepInstallError, match="上限"):
        depinstall._download_to(
            "https://github.com/GyanD/codexffmpeg/releases/download/"
            "9.1/ffmpeg-9.1-full_build.zip", tmp_path / "z.zip",
            expected_sha256="0" * 64,
            label="FFmpeg", p=progress, total_hint=None, cancel=None)


def test_download_falls_back_to_next_official_source(tmp_path, monkeypatch):
    blob = b"official-sdk-bytes" * 10
    calls = []

    def opener(req, timeout=None, allowed_hosts=None):
        calls.append(req.full_url)
        if urllib.parse.urlsplit(req.full_url).hostname == "www.renpy.org":
            raise urllib.error.URLError("simulated network failure")
        return _FakeResponse(
            blob, "https://github.com/renpy/renpy/releases/download/x.zip")

    monkeypatch.setattr(depinstall, "_urlopen", opener)
    dest = tmp_path / "sdk.zip"
    got = depinstall._download_with_sources(
        ["https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip",
         "https://github.com/renpy/renpy/releases/download/"
         "8.6.2.26112614/renpy-8.6.2-sdk.zip"],
        dest, expected_sha256=hashlib.sha256(blob).hexdigest(),
        label="Ren'Py SDK 8.6.2", p=Progress(None), total_hint=len(blob),
        cancel=None)
    assert got == len(blob)
    assert dest.read_bytes() == blob
    assert len(calls) == 2

    # 校验失败是硬失败：不再尝试下一个来源
    calls.clear()

    def tampered_opener(req, timeout=None, allowed_hosts=None):
        calls.append(req.full_url)
        return _FakeResponse(
            b"tampered", "https://github.com/renpy/renpy/releases/download/x.zip")

    monkeypatch.setattr(depinstall, "_urlopen", tampered_opener)
    with pytest.raises(depinstall.DepInstallError, match="SHA-256"):
        depinstall._download_with_sources(
            ["https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip",
             "https://github.com/renpy/renpy/releases/download/"
             "8.6.2.26112614/renpy-8.6.2-sdk.zip"],
            dest, expected_sha256="0" * 64, label="Ren'Py SDK 8.6.2",
            p=Progress(None), total_hint=None, cancel=None)
    assert len(calls) == 1


def test_preflight_archive_rejects_bad_zip_and_oversize(tmp_path, monkeypatch):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(depinstall.DepInstallError, match="无法读取"):
        depinstall._preflight_archive(bad, "测试包")

    blob = _zip_bytes({"a.bin": b"x" * 100})
    good = tmp_path / "good.zip"
    good.write_bytes(blob)
    monkeypatch.setattr(depinstall, "_MAX_UNCOMPRESSED_BYTES", 50)
    with pytest.raises(depinstall.DepInstallError, match="上限"):
        depinstall._preflight_archive(good, "测试包")


def test_cleanup_stale_staging_only_removes_old_dirs(monkeypatch):
    root = toolpath.managed_tools_dir()
    old = root / ".ffmpeg-staging-old"
    fresh = root / ".ffmpeg-staging-fresh"
    for path in (old, fresh):
        path.mkdir(parents=True, exist_ok=True)
        (path / "x").write_text("x", encoding="utf-8")
    old_time = time.time() - depinstall._STAGING_MAX_AGE - 120
    os.utime(old, (old_time, old_time))
    old_backup = root / ".sdk.old-deadbeef"
    old_backup.mkdir(parents=True, exist_ok=True)
    (old_backup / "keep.txt").write_text("唯一旧副本", encoding="utf-8")
    os.utime(old_backup, (old_time, old_time))
    depinstall._cleanup_stale_staging()
    assert not old.exists()
    assert fresh.exists()
    # 旧安装备份可能是回滚失败后唯一可用副本，不能被按时间清理掉
    assert old_backup.exists() and (old_backup / "keep.txt").exists()


def test_redirect_targets_are_rejected_for_metadata_and_download(
        tmp_path, monkeypatch):
    evil_url = "https://evil.example/redirected"
    monkeypatch.setattr(depinstall, "_urlopen",
                        _fake_urlopen(b"payload", evil_url))
    with pytest.raises(depinstall.DepInstallError, match="白名单"):
        depinstall._fetch_text("https://api.github.com/test", "测试元数据")
    with pytest.raises(depinstall.DepInstallError, match="白名单"):
        depinstall._download_to(
            "https://github.com/GyanD/codexffmpeg/releases/"
            "download/9.1/ffmpeg-9.1-full_build.zip", tmp_path / "x.zip",
            expected_sha256="0" * 64, label="FFmpeg", p=Progress(None),
            total_hint=1, cancel=None)


def test_uninstall_refuses_link_target(monkeypatch):
    target = toolpath.managed_ffmpeg_dir()
    target.mkdir(parents=True, exist_ok=True)
    (target / "ffmpeg.exe").write_bytes(b"keep")
    monkeypatch.setattr(depinstall, "_is_link", lambda path: True)
    with pytest.raises(depinstall.DepInstallError, match="链接"):
        depinstall.uninstall_tool("ffmpeg")
    assert (target / "ffmpeg.exe").read_bytes() == b"keep"


def test_ffmpeg_payload_moves_executables_instead_of_copying(tmp_path):
    unpacked = tmp_path / "unpacked"
    bindir = unpacked / "ffmpeg-n9.1-bin" / "bin"
    bindir.mkdir(parents=True)
    (bindir / "ffmpeg.exe").write_bytes(b"exe")
    (bindir / "ffprobe.exe").write_bytes(b"probe")
    (unpacked / "ffmpeg-n9.1-bin" / "LICENSE.txt").write_text("lic", encoding="utf-8")
    payload = tmp_path / "payload"
    depinstall._build_ffmpeg_payload(unpacked, payload)
    assert (payload / "ffmpeg.exe").read_bytes() == b"exe"
    assert (payload / "ffprobe.exe").read_bytes() == b"probe"
    assert (payload / "LICENSE.txt").read_text(encoding="utf-8") == "lic"
    # 原位置不再保留副本，避免解压目录 + payload 两份占空间
    assert not (bindir / "ffmpeg.exe").exists()
    assert not (bindir / "ffprobe.exe").exists()


def test_swap_failure_reports_backup_when_restore_also_fails(tmp_path, monkeypatch):
    target = tmp_path / "ffmpeg"
    target.mkdir()
    (target / "old.txt").write_text("old", encoding="utf-8")
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "new.txt").write_text("new", encoding="utf-8")
    real_replace = os.replace
    calls = []

    def flaky_replace(src, dst):
        calls.append((str(src), str(dst)))
        if len(calls) == 2:
            raise OSError("payload locked")
        if len(calls) == 3:
            raise OSError("restore locked")
        return real_replace(src, dst)

    monkeypatch.setattr(depinstall.os, "replace", flaky_replace)
    with pytest.raises(depinstall.DepInstallError, match="旧安装目录保留在") as excinfo:
        depinstall._swap_install(payload, target)
    backups = list(tmp_path.glob(".ffmpeg.old-*"))
    assert len(backups) == 1
    assert str(backups[0]) in str(excinfo.value)
    assert not target.exists()
    assert (backups[0] / "old.txt").read_text(encoding="utf-8") == "old"
    assert payload.exists()


def test_metadata_and_download_retry_once_on_transient_failures(
        tmp_path, monkeypatch):
    monkeypatch.setattr(depinstall.time, "sleep", lambda _s: None)

    class _Resp:
        def __init__(self):
            self.done = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, _n=-1):
            if self.done:
                return b""
            self.done = True
            return b'{"ok": 1}'

        def geturl(self):
            return "https://api.github.com/test"

    meta_calls = {"n": 0}

    def flaky_meta(req, timeout=None, allowed_hosts=None):
        meta_calls["n"] += 1
        if meta_calls["n"] == 1:
            raise urllib.error.URLError("transient")
        return _Resp()

    monkeypatch.setattr(depinstall, "_urlopen", flaky_meta)
    assert depinstall._fetch_text("https://api.github.com/test", "测试") == '{"ok": 1}'
    assert meta_calls["n"] == 2

    blob = b"retry-ok"
    dl_calls = {"n": 0}

    def flaky_dl(req, timeout=None, allowed_hosts=None):
        dl_calls["n"] += 1
        if dl_calls["n"] == 1:
            raise urllib.error.URLError("flaky")
        return _FakeResponse(blob, "https://github.com/renpy/renpy/releases/x.zip")

    monkeypatch.setattr(depinstall, "_urlopen", flaky_dl)
    dest = tmp_path / "retry.bin"
    got = depinstall._download_with_sources(
        ["https://github.com/renpy/renpy/releases/x.zip"], dest,
        expected_sha256=hashlib.sha256(blob).hexdigest(), label="Retry",
        p=Progress(None), total_hint=len(blob), cancel=None)
    assert got == len(blob)
    assert dest.read_bytes() == blob
    assert dl_calls["n"] == 2


def test_defender_scan_verdicts(monkeypatch, tmp_path):
    class _Proc:
        returncode = 0
        stdout = b""
        stderr = b""

    monkeypatch.setattr(depinstall, "_find_defender_cli",
                        lambda: "MpCmdRun.exe")
    monkeypatch.setattr(depinstall.procutil, "run_quiet",
                        lambda *args, **kwargs: _Proc())
    assert depinstall._defender_scan(tmp_path) is True
    _Proc.returncode = 2
    _Proc.stdout = b"Threat found"
    assert depinstall._defender_scan(tmp_path) is False
    _Proc.stdout = b"hr=0x80004005"
    assert depinstall._defender_scan(tmp_path) is None
    _Proc.returncode = 1
    _Proc.stdout = b""
    assert depinstall._defender_scan(tmp_path) is None
    monkeypatch.setattr(depinstall, "_find_defender_cli", lambda: None)
    assert depinstall._defender_scan(tmp_path) is None


def test_install_aborts_when_defender_reports_threat(monkeypatch):
    _windows(monkeypatch)
    blob = _zip_bytes({
        "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffmpeg.exe": b"fake-exe",
        "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffprobe.exe": b"fake-probe",
    })
    src = _ffmpeg_source(blob)
    monkeypatch.setattr(depinstall, "resolve_ffmpeg_source",
                        lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_find_defender_cli",
                        lambda: "MpCmdRun.exe")
    monkeypatch.setattr(depinstall, "_defender_scan", lambda payload: False)
    monkeypatch.setattr(depinstall, "_urlopen", _fake_urlopen(blob))
    with pytest.raises(depinstall.DepInstallError) as excinfo:
        depinstall.install_tool("ffmpeg")
    assert excinfo.value.code == "dep_scan_threat"
    assert not toolpath.managed_ffmpeg_dir().exists()
    assert not list(toolpath.managed_tools_dir().glob(".*staging-*"))


def test_mark_motw_writes_zone_identifier(tmp_path):
    if sys.platform != "win32":
        pytest.skip("Windows 专属：Mark-of-the-Web 只在 Windows 写入")
    payload = tmp_path / "payload"
    payload.mkdir()
    exe = payload / "tool.exe"
    exe.write_bytes(b"x")
    txt = payload / "readme.txt"
    txt.write_text("x", encoding="utf-8")
    count = depinstall._mark_motw(payload, "https://example.test/x.zip")
    try:
        with open(str(exe) + ":Zone.Identifier", encoding="utf-8") as fh:
            content = fh.read()
    except OSError:
        pytest.skip("Windows 专属：当前文件系统不支持 NTFS 备用数据流")
    assert count == 1
    assert "ZoneId=3" in content
    assert "HostUrl=https://example.test/x.zip" in content
    try:
        with open(str(txt) + ":Zone.Identifier", encoding="utf-8") as fh:
            fh.read()
    except OSError:
        pass
    else:
        pytest.fail("非可执行文件不应写入 Zone.Identifier")


def test_redirect_handler_blocks_disallowed_hops():
    handler = depinstall._HostCheckingRedirectHandler(
        frozenset({"github.com", "www.renpy.org"}))
    req = urllib.request.Request("https://github.com/a.zip")
    for target in ("https://evil.example/x.zip", "http://github.com/x.zip"):
        with pytest.raises(depinstall.DepInstallError) as excinfo:
            handler.redirect_request(req, None, 302, "Found", None, target)
        assert excinfo.value.code == "dep_host_blocked"


def test_metadata_connection_can_be_cancelled(monkeypatch):
    release = threading.Event()

    def slow_open(req, **kwargs):
        release.wait(1.0)
        return _FakeResponse(b"{}", "https://api.github.com/x")

    monkeypatch.setattr(depinstall, "_urlopen", slow_open)
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 1

    started = time.monotonic()
    with pytest.raises(procutil.TaskCancelled):
        depinstall._urlopen_cancellable(
            urllib.request.Request("https://api.github.com/x"),
            timeout=5.0, allowed_hosts=depinstall._ALLOWED_META_HOSTS,
            cancel=cancel)
    assert time.monotonic() - started < 0.5
    release.set()


def test_download_connection_can_be_cancelled(monkeypatch, tmp_path):
    release = threading.Event()

    def slow_open(req, **kwargs):
        release.wait(1.0)
        return _FakeResponse(b"x", "https://github.com/renpy/renpy/releases/x")

    monkeypatch.setattr(depinstall, "_urlopen", slow_open)
    calls = {"n": 0}

    def cancel():
        # _download_to 入口一次、_urlopen_cancellable 入口一次，循环里变真
        calls["n"] += 1
        return calls["n"] > 2

    started = time.monotonic()
    with pytest.raises(procutil.TaskCancelled):
        depinstall._download_to(
            "https://github.com/renpy/renpy/releases/x",
            tmp_path / "x.zip", expected_sha256="0" * 64, label="X",
            p=Progress(None), total_hint=1, cancel=cancel)
    assert time.monotonic() - started < 0.5
    release.set()


def test_uninstall_sdk_only_removes_manifested_folder(monkeypatch):
    root = toolpath.managed_sdk_root()
    ours = root / "renpy-8.6.2-sdk"
    other = root / "renpy-user-kept"
    for path in (ours, other):
        path.mkdir(parents=True, exist_ok=True)
        (path / "renpy.exe").write_bytes(b"fake")
    (root / depinstall._SDK_MANIFEST).write_text(
        json.dumps({"folder": ours.name}), encoding="utf-8")
    result = depinstall.uninstall_tool("sdk")
    assert result["removed"] is True
    assert not ours.exists()
    assert other.exists()
    assert root.exists()


def test_managed_sdk_candidates_filter_unusable_on_posix(monkeypatch):
    from rtools import packager as pkg
    root = toolpath.managed_sdk_root()
    good = root / "good-sdk"
    bad = root / "bad-sdk"
    for path in (good, bad):
        path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pkg.sys, "platform", "linux")
    monkeypatch.setattr(
        pkg.sdk_mod, "require_launcher",
        lambda path: "renpy.sh" if path.endswith("good-sdk") else (
            (_ for _ in ()).throw(FileNotFoundError("no launcher"))))
    assert pkg._managed_sdk_candidates() == [str(good)]


# ---------------------------------------------------------------- Web 接口

def _client():
    from fastapi.testclient import TestClient
    import web.app as webapp
    return webapp, TestClient(webapp.app)


def _headers():
    return {"host": "127.0.0.1:52786"}


def _reset_queue(webapp):
    with webapp._QUEUE_LOCK:
        webapp._RUNNING["id"] = None
        webapp._QUEUE.clear()
        webapp._JOB_TASKS.clear()


def _wait_job(client, job_id, headers, timeout=5.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/job/{job_id}", headers=headers).json()
        if last.get("status") in ("done", "error", "canceled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"job 未在 {timeout}s 内完成：{last}")


def test_api_env_reports_installable_and_managed_fields(monkeypatch):
    webapp, client = _client()
    monkeypatch.setenv("RENPYSLIM_TOKEN", "")
    monkeypatch.setattr(webapp.depinstall, "installable_ids", lambda: ["sdk", "ffmpeg"])
    monkeypatch.setattr(webapp.packager, "check_environment", lambda: {
        "sdk_path": None, "sdk_version": None, "ffmpeg": None, "java": None,
        "rapt": False, "oxipng": None, "pngquant": None, "android_ready": False})
    monkeypatch.setattr(webapp.archives, "find_7zip", lambda: None)
    monkeypatch.setattr(webapp.depinstall, "managed_flags",
                        lambda sdk_path=None: {"sdk": False, "ffmpeg": False})
    r = client.get("/api/env", headers=_headers())
    assert r.status_code == 200
    data = r.json()
    assert data["installable"] == ["sdk", "ffmpeg"]
    assert data["tools_dir"] == str(toolpath.managed_tools_dir())
    assert data["environment"]["managed"] == {"sdk": False, "ffmpeg": False}
    assert isinstance(data["active_installs"], dict)


def test_reset_dep_caches_clears_scanner_and_audio_cache(monkeypatch):
    webapp, _client_instance = _client()
    from rtools import audio_optimizer, scanner
    scanner._ffprobe_cache = "stale-probe"
    scanner._ffprobe_looked = True
    calls = {"audio": 0}
    monkeypatch.setattr(audio_optimizer, "clear_encoder_cache",
                        lambda: calls.__setitem__("audio", calls["audio"] + 1))
    webapp._reset_dep_caches("ffmpeg")
    assert scanner._ffprobe_cache is None
    assert scanner._ffprobe_looked is False
    assert calls["audio"] == 1
    webapp._reset_dep_caches("sdk")
    assert calls["audio"] == 1


def test_api_install_rejects_non_whitelisted_id(monkeypatch):
    webapp, client = _client()
    monkeypatch.setenv("RENPYSLIM_TOKEN", "")
    r = client.post("/api/env/install",
                    json={"id": "https://evil.example/x.zip",
                          "disclaimer_ack": True},
                    headers=_headers())
    assert r.status_code == 400
    assert r.json()["ok"] is False


def test_api_install_requires_token_when_enabled(monkeypatch):
    webapp, client = _client()
    monkeypatch.setenv("RENPYSLIM_TOKEN", "secret-token")
    r = client.post("/api/env/install", json={"id": "ffmpeg"},
                    headers=_headers())
    assert r.status_code == 403
    assert r.json()["ok"] is False
    assert r.json().get("need_token") is True


def test_api_install_runs_job_and_uninstall_removes_managed(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    monkeypatch.setattr(webapp.depinstall, "platform_supported", lambda: True)
    monkeypatch.setattr(webapp.depinstall, "tool_installed", lambda dep_id: False)
    monkeypatch.setattr(webapp.depinstall, "install_tool", lambda dep_id, **kw: {
        "tool": dep_id, "name": "FFmpeg", "version": "9.1", "path": "fake"})
    r = client.post("/api/env/install",
                    json={"id": "ffmpeg", "disclaimer_ack": True},
                    headers=_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["job"]
    done = _wait_job(client, body["job"], _headers())
    assert done["status"] == "done"
    assert done["result"]["tool"] == "ffmpeg"

    # 卸载接口：删除受管目录里的这一份
    managed = toolpath.managed_ffmpeg_dir()
    managed.mkdir(parents=True, exist_ok=True)
    (managed / "ffmpeg.exe").write_bytes(b"x")
    _reset_queue(webapp)
    r = client.post("/api/env/uninstall", json={"id": "ffmpeg"}, headers=_headers())
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert not managed.exists()


def test_api_uninstall_blocks_while_task_active(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    webapp._RUNNING["id"] = "busy-job"
    try:
        r = client.post("/api/env/uninstall", json={"id": "ffmpeg"}, headers=_headers())
        assert r.status_code == 409
        assert r.json()["ok"] is False
    finally:
        _reset_queue(webapp)


def test_api_uninstall_blocks_on_running_analyze_job(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    with webapp.JOBS_LOCK:
        webapp.JOBS["analyze-busy"] = {
            "id": "analyze-busy", "kind": "analyze", "status": "running",
            "logs": [], "result": None, "error": None, "cancel": False,
            "created": time.time(), "meta": {}}
    try:
        r = client.post("/api/env/uninstall", json={"id": "ffmpeg"},
                        headers=_headers())
        assert r.status_code == 409
        assert r.json()["ok"] is False
    finally:
        with webapp.JOBS_LOCK:
            webapp.JOBS.pop("analyze-busy", None)


def test_api_uninstall_requires_token_when_enabled(monkeypatch):
    webapp, client = _client()
    monkeypatch.setenv("RENPYSLIM_TOKEN", "secret-token")
    managed = toolpath.managed_ffmpeg_dir()
    managed.mkdir(parents=True, exist_ok=True)
    (managed / "ffmpeg.exe").write_bytes(b"keep")
    r = client.post("/api/env/uninstall", json={"id": "ffmpeg"},
                    headers=_headers())
    assert r.status_code == 403
    assert (managed / "ffmpeg.exe").exists()


def test_api_uninstall_error_hides_exception_detail(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)

    def boom(tool_id):
        raise depinstall.DepInstallError(
            "删除失败：C:\\Users\\secret\\private；Traceback (most recent call last)",
            code="dep_uninstall_failed", params={"name": "FFmpeg"})

    monkeypatch.setattr(webapp.depinstall, "uninstall_tool", boom)
    r = client.post("/api/env/uninstall", json={"id": "ffmpeg"},
                    headers=_headers())
    assert r.status_code == 400
    body = r.json()
    assert body["ok"] is False
    assert body["error_code"] == "dep_uninstall_failed"
    assert "FFmpeg" in body["error"]
    assert "secret" not in body["error"]
    assert "Traceback" not in body["error"]


def test_api_install_skips_download_if_it_appears_before_task_starts(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    monkeypatch.setattr(webapp.depinstall, "platform_supported", lambda: True)
    state = {"installed": False}

    def fake_installed(dep_id):
        # 接口入口还显示缺，真正排到任务时已被另一个标签页装好
        if state["installed"]:
            return True
        state["installed"] = True
        return False

    def fail_install(dep_id, **kw):
        raise AssertionError("已经装好了还去重复下载")

    monkeypatch.setattr(webapp.depinstall, "tool_installed", fake_installed)
    monkeypatch.setattr(webapp.depinstall, "install_tool", fail_install)
    r = client.post("/api/env/install",
                    json={"id": "ffmpeg", "disclaimer_ack": True},
                    headers=_headers())
    assert r.status_code == 200
    done = _wait_job(client, r.json()["job"], _headers())
    assert done["status"] == "done"
    assert done["result"]["already"] is True


def test_api_install_requires_disclaimer_ack(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    monkeypatch.setattr(webapp.depinstall, "platform_supported", lambda: True)
    monkeypatch.setattr(webapp.depinstall, "tool_installed", lambda dep_id: False)
    r = client.post("/api/env/install", json={"id": "ffmpeg"},
                    headers=_headers())
    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "免责声明" in r.json()["error"]
    assert r.json()["error_code"] == "dep_ack_required"


def test_api_install_reuses_active_install_job(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    monkeypatch.setattr(webapp.depinstall, "platform_supported", lambda: True)
    monkeypatch.setattr(webapp.depinstall, "tool_installed", lambda dep_id: False)
    monkeypatch.setattr(webapp.packager, "check_environment", lambda: {
        "sdk_path": None, "sdk_version": None, "ffmpeg": None, "java": None,
        "rapt": False, "oxipng": None, "pngquant": None, "android_ready": False})
    monkeypatch.setattr(webapp.archives, "find_7zip", lambda: None)
    monkeypatch.setattr(webapp.depinstall, "managed_flags",
                        lambda sdk_path=None: {"sdk": False, "ffmpeg": False})
    with webapp.JOBS_LOCK:
        webapp.JOBS["install-running"] = {
            "id": "install-running", "kind": "install", "status": "running",
            "logs": [], "result": None, "error": None, "cancel": False,
            "created": time.time(), "meta": {"dep": "ffmpeg"}}
    try:
        r = client.post("/api/env/install",
                        json={"id": "ffmpeg", "disclaimer_ack": True},
                        headers=_headers())
        assert r.status_code == 200
        assert r.json()["job"] == "install-running"
        assert r.json()["already_running"] is True
        env = client.get("/api/env", headers=_headers()).json()
        assert env["active_installs"]["ffmpeg"]["job"] == "install-running"
    finally:
        with webapp.JOBS_LOCK:
            webapp.JOBS.pop("install-running", None)


def test_api_install_reuses_truly_queued_install_job(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    monkeypatch.setattr(webapp.depinstall, "platform_supported", lambda: True)
    monkeypatch.setattr(webapp.depinstall, "tool_installed", lambda dep_id: False)
    job_id = webapp._new_job("install", title="FFmpeg",
                             meta={"dep": "ffmpeg"})
    try:
        with webapp._QUEUE_LOCK:
            webapp._RUNNING["id"] = "other-task"
        webapp._dispatch_job(job_id, lambda: {"tool": "ffmpeg"})
        with webapp.JOBS_LOCK:
            assert webapp.JOBS[job_id]["status"] == "queued"
        r = client.post("/api/env/install",
                        json={"id": "ffmpeg", "disclaimer_ack": True},
                        headers=_headers())
        assert r.status_code == 200
        assert r.json()["job"] == job_id
        assert r.json()["already_running"] is True
    finally:
        _reset_queue(webapp)
        with webapp.JOBS_LOCK:
            webapp.JOBS.pop(job_id, None)


def test_api_install_job_exposes_error_code(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    monkeypatch.setattr(webapp.depinstall, "platform_supported", lambda: True)
    monkeypatch.setattr(webapp.depinstall, "tool_installed", lambda dep_id: False)

    def fail_install(dep_id, **kwargs):
        raise depinstall.DepInstallError(
            "下载校验失败。", code="dep_checksum_failed",
            params={"detail": "abc"})

    monkeypatch.setattr(webapp.depinstall, "install_tool", fail_install)
    r = client.post("/api/env/install",
                    json={"id": "ffmpeg", "disclaimer_ack": True},
                    headers=_headers())
    assert r.status_code == 200
    done = _wait_job(client, r.json()["job"], _headers())
    assert done["status"] == "error"
    assert done["error_code"] == "dep_checksum_failed"
    assert done["error_params"] == {"detail": "abc"}


def test_install_success_wins_over_late_cancel(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    job_id = webapp._new_job("install", title="FFmpeg",
                             meta={"dep": "ffmpeg"})

    def install_then_was_cancelled():
        with webapp.JOBS_LOCK:
            webapp.JOBS[job_id]["cancel"] = True
        return {"tool": "ffmpeg", "name": "FFmpeg", "version": "9.1",
                "path": "x"}

    webapp._run_in_thread(job_id, install_then_was_cancelled)
    done = _wait_job(client, job_id, _headers())
    assert done["status"] == "done"
    assert done["result"]["tool"] == "ffmpeg"
    assert done["error"] is None
    assert done["error_code"] is None


def test_queued_install_cancel_is_localizable(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    job_id = webapp._new_job("install", title="FFmpeg",
                             meta={"dep": "ffmpeg"})
    with webapp._QUEUE_LOCK:
        with webapp.JOBS_LOCK:
            webapp.JOBS[job_id]["status"] = "queued"
    r = client.post(f"/api/job/{job_id}/cancel", headers=_headers())
    assert r.status_code == 200
    job = client.get(f"/api/job/{job_id}", headers=_headers()).json()
    assert job["status"] == "canceled"
    assert job["error_code"] == "dep_cancelled"


def test_api_uninstall_preserves_dep_not_managed_code(monkeypatch):
    webapp, client = _client()
    monkeypatch.delenv("RENPYSLIM_TOKEN", raising=False)
    _reset_queue(webapp)
    # 未安装受管 FFmpeg 时卸载应返回 dep_not_managed，而不是误报“被其他程序占用”
    r = client.post("/api/env/uninstall", json={"id": "ffmpeg"},
                    headers=_headers())
    assert r.status_code == 400
    body = r.json()
    assert body["ok"] is False
    assert body["error_code"] == "dep_not_managed"
    assert body["error_params"] == {"name": "FFmpeg"}
    assert "没有找到" in body["error"]


def test_sdk_reinstall_preserves_manual_files_in_sdk_root(monkeypatch):
    _windows(monkeypatch)
    sdk_root = toolpath.managed_sdk_root()
    sdk_root.mkdir(parents=True, exist_ok=True)
    # 模拟旧版受管 SDK + 用户手工放在 tools/sdk/ 里的文件与自定义目录
    old_sdk = sdk_root / "renpy-8.6.1-sdk"
    old_sdk.mkdir()
    (old_sdk / "renpy.exe").write_bytes(b"old")
    (sdk_root / depinstall._SDK_MANIFEST).write_text(
        json.dumps({"folder": "renpy-8.6.1-sdk", "version": "8.6.1"}),
        encoding="utf-8")
    manual_file = sdk_root / "notes.txt"
    manual_file.write_text("keep-me", encoding="utf-8")
    manual_dir = sdk_root / "custom-old-sdk"
    manual_dir.mkdir()
    (manual_dir / "keep.txt").write_text("manual", encoding="utf-8")

    blob = _zip_bytes({
        "renpy-8.6.2-sdk/renpy.exe": b"new-launcher",
        "renpy-8.6.2-sdk/renpy/__init__.py": b"",
    })
    src = {
        "tool": "sdk", "name": "Ren'Py SDK 8.6.2", "version": "8.6.2",
        "filename": "renpy-8.6.2-sdk.zip",
        "url": "https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip",
        "urls": ["https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip"],
        "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob),
    }
    monkeypatch.setattr(depinstall, "resolve_sdk_source", lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_urlopen", _fake_urlopen(blob))
    monkeypatch.setattr(depinstall, "_find_defender_cli", lambda: None)
    monkeypatch.setattr(depinstall, "_verify_sdk", lambda payload, v=None: None)

    res = depinstall.install_tool("sdk")
    assert Path(res["path"]).name == "renpy-8.6.2-sdk"
    assert (sdk_root / "renpy-8.6.2-sdk" / "renpy.exe").read_bytes() == b"new-launcher"
    assert not old_sdk.exists()
    # 用户手工放置的文件和目录必须原样保留
    assert manual_file.read_text(encoding="utf-8") == "keep-me"
    assert (manual_dir / "keep.txt").read_text(encoding="utf-8") == "manual"


def test_motw_records_actual_fallback_download_url(monkeypatch):
    _windows(monkeypatch)
    blob = _zip_bytes({
        "renpy-8.6.2-sdk/renpy.exe": b"new-launcher",
        "renpy-8.6.2-sdk/renpy/__init__.py": b"",
    })
    primary = "https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip"
    fallback = "https://github.com/renpy/renpy/releases/download/8.6.2/renpy-8.6.2-sdk.zip"
    src = {
        "tool": "sdk", "name": "Ren'Py SDK 8.6.2", "version": "8.6.2",
        "filename": "renpy-8.6.2-sdk.zip",
        "url": primary, "urls": [primary, fallback],
        "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob),
    }

    def urlopen_fallback(req, timeout=None, allowed_hosts=None):
        if urllib.parse.urlsplit(req.full_url).hostname == "www.renpy.org":
            raise urllib.error.URLError("primary down")
        return _FakeResponse(blob, req.full_url)

    motw_urls: list[str] = []
    monkeypatch.setattr(depinstall, "resolve_sdk_source", lambda cancel=None: src)
    monkeypatch.setattr(depinstall, "_urlopen", urlopen_fallback)
    monkeypatch.setattr(depinstall, "_find_defender_cli", lambda: None)
    monkeypatch.setattr(depinstall, "_verify_sdk", lambda payload, v=None: None)
    monkeypatch.setattr(depinstall, "_mark_motw",
                        lambda payload, url: (motw_urls.append(url), 0)[1])

    depinstall.install_tool("sdk")
    assert motw_urls == [fallback]
