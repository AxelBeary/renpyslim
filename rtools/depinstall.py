"""设置页「环境状态」的一键下载安装（当前仅 Windows：Ren'Py SDK / FFmpeg）。

边界（界面也向用户写明）：
- 只支持白名单里的两个 id（sdk / ffmpeg）；页面只能选 id，不能传 URL。
- 下载地址固定，且下载/元数据请求都校验 HTTPS 主机白名单：
  Ren'Py SDK 用 GitHub 官方 Release 定位版本；renpy.org 的 checksums.txt 先验证
  OpenPGP 签名（内置 Ren'Py 发布公钥），再取签名保护的 SHA-256，GitHub 资产摘要
  若存在也必须一致。FFmpeg 用 ffmpeg.org 下载页列出的第三方 Gyan.dev 构建
  （GyanD/codexffmpeg Releases），哈希由 Microsoft WinGet 仓库的安装清单提供并
  与 GitHub 资产摘要互核。不在本仓库里逐版本维护哈希。
- 下载体积、解压后条目数/总大小均有硬上限；下载前按压缩包 4 倍估算空间，
  解压前再按实际解压总量复核，防异常大包/解压炸弹。
- 安装到工具自己的数据目录（toolpath.managed_tools_dir()），不写 PATH、
  不写注册表、不需要管理员权限；删掉这个目录即还原。
- 解压复用 rtools.archives 的安全解压；先解到临时目录并实际跑一次版本命令，
  成功后才整体换入正式目录；失败/取消会删掉临时目录，不留下半成品。
- 7-Zip、Java、oxipng、pngquant 不在本模块的一键安装范围内。
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import (__version__, archives, openpgp, procutil, renpy_release,
               sdk as sdk_mod, toolpath, winget_manifest)
from .models import Progress

_LOG = logging.getLogger("renpyslim.depinstall")

# 页面/接口唯一允许的依赖 id
INSTALLABLE_IDS = ("sdk", "ffmpeg")
_LABELS = {"sdk": "Ren'Py SDK", "ffmpeg": "FFmpeg"}

RENPY_RELEASE_API = "https://api.github.com/repos/renpy/renpy/releases/latest"
_RENPY_GITHUB_DOWNLOAD_PREFIX = "/renpy/renpy/releases/download/"
_RENPY_GITHUB_ASSET_RE = re.compile(
    r"^renpy-([0-9][0-9A-Za-z._-]*)-sdk\.zip$")
FFMPEG_RELEASE_API = (
    "https://api.github.com/repos/GyanD/codexffmpeg/releases/latest")
_FFMPEG_VERSION_RE = re.compile(r"^\d+(?:\.\d+)+$")
_FFMPEG_WINGET_MANIFEST_BASE = (
    "https://raw.githubusercontent.com/microsoft/winget-pkgs/master/"
    "manifests/g/Gyan/FFmpeg/")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "github.com", "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "www.renpy.org", "renpy.org",
})
# 元数据额外允许 api.github.com；校验清单资产也走 GitHub 的下载/CDN 主机
_ALLOWED_META_HOSTS = _ALLOWED_DOWNLOAD_HOSTS | frozenset({
    "api.github.com", "raw.githubusercontent.com"})

_USER_AGENT = f"RenPySlim/{__version__}"
_META_TIMEOUT = 30.0
_NET_TIMEOUT = 60.0
_MAX_META_BYTES = 2 * 1024 * 1024
_CHUNK = 256 * 1024
_MAX_DOWNLOAD_BYTES = 600 * 1024 * 1024
_MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
_MAX_ARCHIVE_ENTRIES = 60_000
_STAGING_MAX_AGE = 6 * 3600

_DEFENDER_TIMEOUT = 180.0
_SDK_MANIFEST = ".renpyslim-sdk.json"


class DepInstallError(RuntimeError):
    """安装失败：str(exc) 是中文兜底，code/params 给前端八语翻译用。"""

    def __init__(self, message: str, *, code: Optional[str] = None,
                 params: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.params = dict(params) if isinstance(params, dict) else {}


class DepDownloadError(DepInstallError):
    """下载阶段的暂时性失败（网络/截断/超限），可尝试下一个来源。"""

    def __init__(self, message: str, *, code: str = "dep_download_failed",
                 params: Optional[dict] = None):
        super().__init__(message, code=code, params=params)


# ---------------------------------------------------------------- 基础状态

def platform_supported() -> bool:
    """一键下载目前只对 Windows 开放（发布包/目录形态按 Windows 验证）。"""
    return sys.platform == "win32"


def installable_ids() -> list[str]:
    """当前平台支持一键安装的依赖 id；非 Windows 为空。"""
    return list(INSTALLABLE_IDS) if platform_supported() else []


def tool_label(tool_id: str) -> str:
    return _LABELS.get(tool_id, tool_id)


def _is_within(child: Path, root: Path) -> bool:
    """child 是否严格位于 root 之下（realpath + normcase，防 .../tools-evil 绕过）。"""
    try:
        c = os.path.normcase(os.path.realpath(child))
        r = os.path.normcase(os.path.realpath(root))
    except OSError:
        return False
    if c == r:
        return False
    return c.startswith(r.rstrip(os.sep) + os.sep)


def _is_link(path: Path) -> bool:
    """symlink 或 Windows junction（统一复用 archives.is_link_or_junction，兼容 Python 3.11+）。"""
    return archives.is_link_or_junction(path)


def is_managed_sdk(sdk_path: Optional[str]) -> bool:
    """这个 SDK 目录是不是本工具下载的（位于受管 sdk 根目录下）。"""
    if not sdk_path:
        return False
    path = Path(sdk_path)
    return path.is_dir() and _is_within(path, toolpath.managed_sdk_root())


def is_managed_ffmpeg() -> bool:
    """本工具是否下载过 FFmpeg（目录里有 ffmpeg.exe）。"""
    return (toolpath.managed_ffmpeg_dir() / "ffmpeg.exe").is_file()


def _managed_sdk_present() -> bool:
    """受管 SDK 根目录下是否已经有一套可用的 SDK（不论它当前是否被选中）。"""
    root = toolpath.managed_sdk_root()
    if not root.is_dir():
        return False
    try:
        children = list(root.iterdir())
    except OSError:
        return False
    return any(child.is_dir() and sdk_mod.is_sdk_dir(str(child))
               for child in children)


def managed_flags(sdk_path: Optional[str] = None) -> dict:
    """给界面用的「哪些是工具下载的」标记。"""
    return {"sdk": is_managed_sdk(sdk_path) or _managed_sdk_present(),
            "ffmpeg": is_managed_ffmpeg()}


def tool_installed(tool_id: str) -> bool:
    """系统里是否已经有可用的该工具（无论来源）。"""
    if tool_id == "ffmpeg":
        return bool(toolpath.find_ffmpeg())
    if tool_id == "sdk":
        from . import packager
        return bool(packager.find_sdk())
    return False


def _read_sdk_manifest_folder(root: Path) -> Optional[str]:
    """读取受管 SDK 根目录里的清单，返回合法单级子目录名或 None。"""
    marker = root / _SDK_MANIFEST
    if not (marker.is_file() and not _is_link(marker)):
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        folder = data.get("folder") if isinstance(data, dict) else None
        if isinstance(folder, str) and folder and Path(folder).name == folder:
            return folder
    except (OSError, ValueError, TypeError):
        return None
    return None


def uninstall_tool(tool_id: str) -> dict:
    """删除本工具下载的那一份（只动受管目录，不碰用户自己的安装）。"""
    if tool_id not in INSTALLABLE_IDS:
        raise DepInstallError(
            "不支持的依赖项：只能删除本工具下载的 Ren'Py SDK 或 FFmpeg。",
            code="dep_bad_id")
    label = tool_label(tool_id)
    if tool_id == "sdk":
        root = toolpath.managed_sdk_root()
        if not _is_within(root, toolpath.managed_tools_dir()):
            raise DepInstallError("拒绝删除工具数据目录之外的路径。",
                                  code="dep_uninstall_failed",
                                  params={"name": label})
        if not root.exists():
            raise DepInstallError(f"没有找到本工具下载的 {label}。",
                                  code="dep_not_managed", params={"name": label})
        if _is_link(root):
            raise DepInstallError("受管目录被替换成了链接，已拒绝删除。",
                                  code="dep_uninstall_failed",
                                  params={"name": label})
        marker = root / _SDK_MANIFEST
        manifest_folder = _read_sdk_manifest_folder(root)
        names: list[str] = [manifest_folder] if manifest_folder else []
        if not names:
            # 兼容没有清单的旧安装：只删唯一一个 SDK 目录，避免误删手工放进去的东西
            try:
                sdk_children = [
                    child for child in sorted(root.iterdir())
                    if child.is_dir() and not _is_link(child)
                    and sdk_mod.is_sdk_dir(str(child))]
            except OSError:
                sdk_children = []
            if not sdk_children:
                raise DepInstallError(f"没有找到本工具下载的 {label}。",
                                      code="dep_not_managed",
                                      params={"name": label})
            if len(sdk_children) > 1:
                raise DepInstallError(
                    "检测到多个受管 SDK 目录，无法确定要删除哪一个；请打开工具目录手动清理。",
                    code="dep_uninstall_failed", params={"name": label})
            names = [sdk_children[0].name]
        removed = 0
        for name in names:
            child = root / name
            if (child.parent != root or not _is_within(child, root)
                    or _is_link(child)):
                raise DepInstallError(
                    "受管 SDK 目录包含可疑路径，已拒绝删除。",
                    code="dep_uninstall_failed", params={"name": label})
            if not child.exists():
                continue
            try:
                shutil.rmtree(child)
            except OSError as exc:
                raise DepInstallError(
                    f"删除 {label} 失败：{exc}。"
                    "它可能正被其他程序占用（例如正在运行的 Ren'Py），请关闭后重试。",
                    code="dep_uninstall_failed",
                    params={"name": label}) from exc
            removed += 1
        if removed == 0:
            raise DepInstallError(f"没有找到本工具下载的 {label}。",
                                  code="dep_not_managed", params={"name": label})
        try:
            if marker.is_file() and not _is_link(marker):
                marker.unlink()
        except OSError:
            pass
        try:
            root.rmdir()
        except OSError:
            pass  # 还有其他文件/目录就保留受管根，不乱删
        return {"tool": tool_id, "removed": True}

    target = toolpath.managed_ffmpeg_dir()
    if not _is_within(target, toolpath.managed_tools_dir()):
        raise DepInstallError("拒绝删除工具数据目录之外的路径。",
                              code="dep_uninstall_failed", params={"name": label})
    if not target.exists():
        raise DepInstallError(f"没有找到本工具下载的 {label}。",
                              code="dep_not_managed", params={"name": label})
    if _is_link(target):
        raise DepInstallError("受管目录被替换成了链接，已拒绝删除。",
                              code="dep_uninstall_failed", params={"name": label})
    try:
        shutil.rmtree(target)
    except OSError as exc:
        raise DepInstallError(
            f"删除 {label} 失败：{exc}。"
            "它可能正被其他程序占用（例如正在运行的 Ren'Py），请关闭后重试。",
            code="dep_uninstall_failed", params={"name": label}) from exc
    return {"tool": tool_id, "removed": True}


# ---------------------------------------------------------------- 来源解析

def _https_host_allowed(url: str, allowed_hosts: frozenset[str]) -> bool:
    """只放行 HTTPS 且主机在允许白名单里的地址。"""
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme.lower() == "https"
            and (parts.hostname or "").lower() in allowed_hosts)


class _HostCheckingRedirectHandler(urllib.request.HTTPRedirectHandler):
    """逐跳校验重定向目标的主机：非白名单/非 HTTPS 在发出下一步请求前就拒绝。"""

    def __init__(self, allowed_hosts: frozenset[str]):
        self._allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if not _https_host_allowed(target, self._allowed_hosts):
            raise DepInstallError(
                "下载被重定向到允许主机白名单之外的地址，已停止。",
                code="dep_host_blocked")
        return super().redirect_request(req, fp, code, msg, headers, target)


def _urlopen(req, *, timeout: float, allowed_hosts: frozenset[str]):
    """带逐跳主机校验的 urlopen。测试替换这个函数即可离线复现。"""
    opener = urllib.request.build_opener(_HostCheckingRedirectHandler(allowed_hosts))
    return opener.open(req, timeout=timeout)


def _urlopen_cancellable(req, *, timeout: float,
                         allowed_hosts: frozenset[str],
                         cancel: Optional[Callable[[], bool]]):
    """在后台线程建立连接；取消时不必等满连接超时，立刻抛 TaskCancelled。"""
    if cancel is None:
        return _urlopen(req, timeout=timeout, allowed_hosts=allowed_hosts)
    _check_cancel(cancel)
    box: dict = {}
    done = threading.Event()
    cancelled = threading.Event()

    def worker() -> None:
        try:
            resp = _urlopen(req, timeout=timeout, allowed_hosts=allowed_hosts)
            if cancelled.is_set():
                try:
                    resp.close()
                except Exception:  # noqa: BLE001 - 清理响应失败不覆盖取消
                    pass
            else:
                box["resp"] = resp
        except BaseException as exc:  # noqa: BLE001 - 异常交回调用线程处理
            box["exc"] = exc
        finally:
            done.set()

    threading.Thread(target=worker, daemon=True,
                     name="renpyslim-meta").start()
    while not done.wait(0.05):
        if cancel():
            cancelled.set()
            raise procutil.TaskCancelled("安装已取消")
    if "exc" in box:
        raise box["exc"]
    return box["resp"]


def _sleep_cancel(cancel: Optional[Callable[[], bool]], seconds: float) -> None:
    """可中断短等待（重试退避用）。"""
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        _check_cancel(cancel)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.1, remaining))


def _fetch_text(url: str, what: str,
                cancel: Optional[Callable[[], bool]] = None) -> str:
    """取来源元数据（JSON/校验文件），仅 HTTPS、限长，错误给人话。"""
    _check_cancel(cancel)
    if not _https_host_allowed(url, _ALLOWED_META_HOSTS):
        raise DepInstallError(
            f"获取{what}的地址不在允许来源白名单内，已拒绝。",
            code="dep_host_blocked")
    raw = b""
    for attempt in range(2):
        _check_cancel(cancel)
        req = urllib.request.Request(url, headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json, text/html, text/plain;q=0.9, */*;q=0.5",
        })
        try:
            resp = _urlopen_cancellable(
                req, timeout=_META_TIMEOUT,
                allowed_hosts=_ALLOWED_META_HOSTS, cancel=cancel)
            with resp:
                final_url = resp.geturl() or url
                if not _https_host_allowed(final_url, _ALLOWED_META_HOSTS):
                    raise DepInstallError(
                        f"获取{what}时被重定向到白名单外的地址，已停止。",
                        code="dep_host_blocked")
                chunks: list[bytes] = []
                total = 0
                while True:
                    _check_cancel(cancel)
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                    if total > _MAX_META_BYTES:
                        break
                raw = b"".join(chunks)
            break
        except DepInstallError:
            raise
        except procutil.TaskCancelled:
            raise
        except urllib.error.HTTPError as exc:
            retryable = exc.code in (408, 425, 429, 500, 502, 503, 504)
            if retryable and attempt == 0:
                _sleep_cancel(cancel, 0.8)
                continue
            raise DepInstallError(
                f"获取{what}失败：服务器返回 HTTP {exc.code}。"
                "请稍后重试，或改用手动下载。",
                code="dep_source_failed",
                params={"status": exc.code}) from exc
        except Exception as exc:  # noqa: BLE001 - 网络异常种类很多，统一转人话
            if attempt == 0:
                _sleep_cancel(cancel, 0.8)
                continue
            raise DepInstallError(
                f"获取{what}失败：请检查网络连接后重试（{exc}）。",
                code="dep_source_failed") from exc
    if len(raw) > _MAX_META_BYTES:
        raise DepInstallError(f"{what}内容过大，已停止解析。",
                              code="dep_source_failed")
    return raw.decode("utf-8", "replace")


def _parse_sha256_section(text: str, filename: str) -> Optional[str]:
    """从已验签的 Ren'Py checksums 正文的 # sha256 段落取指定文件的哈希。"""
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("-----BEGIN PGP SIGNATURE"):
            break
        if line.startswith("#"):
            section = line.lstrip("#").strip().lower()
            continue
        if section != "sha256":
            continue
        parts = line.split()
        if len(parts) == 2 and parts[1] == filename:
            digest = parts[0].lower()
            if _SHA256_RE.match(digest):
                return digest
    return None


def _asset_digest_sha256(asset: dict) -> Optional[str]:
    """取 GitHub Release 资产的 sha256 digest；缺失/格式不对返回 None。"""
    digest = str(asset.get("digest") or "").strip().lower()
    if not digest.startswith("sha256:"):
        return None
    value = digest.split(":", 1)[1]
    return value if _SHA256_RE.match(value) else None


def resolve_sdk_source(cancel: Optional[Callable[[], bool]] = None) -> dict:
    """解析 Ren'Py 官方最新稳定版 Windows SDK zip。

    renpy.org 的 checksums.txt 必须通过内置 Ren'Py 公钥的 OpenPGP 验签；从签名
    保护的正文取 SDK 的 SHA-256。GitHub 资产摘要若存在则必须一致（缺失不阻断，
    因为信任锚是签名而不是 GitHub 字段）。"""
    raw = _fetch_text(RENPY_RELEASE_API, "Ren'Py 官方发布信息", cancel=cancel)
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise DepInstallError(
            "Ren'Py 官方发布信息返回的内容无法解析，请稍后重试或改用官方页面手动下载。",
            code="dep_source_failed",
        ) from exc
    if (not isinstance(data, dict) or data.get("draft")
            or data.get("prerelease")):
        raise DepInstallError(
            "Ren'Py 官方 Release 信息异常，已停止一键下载；请到官网手动下载。",
            code="dep_source_failed")
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise DepInstallError(
            "Ren'Py 官方 Release 里没有下载列表，请稍后重试或改用官方页面手动下载。",
            code="dep_source_failed")
    asset: Optional[dict] = None
    version = ""
    for item in assets:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        url = item.get("browser_download_url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        match = _RENPY_GITHUB_ASSET_RE.match(name)
        if not match:
            continue
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme.lower() != "https"
                or (parts.hostname or "").lower() != "github.com"
                or not parts.path.startswith(_RENPY_GITHUB_DOWNLOAD_PREFIX)
                or parts.path.rsplit("/", 1)[-1] != name):
            continue
        asset = item
        version = match.group(1)
        break
    if asset is None or not version:
        raise DepInstallError(
            "GitHub 官方 Release 里没有找到 Ren'Py Windows SDK zip；"
            "请到 https://www.renpy.org/latest.html 手动下载。",
            code="dep_source_failed")
    filename = f"renpy-{version}-sdk.zip"
    github_hash = _asset_digest_sha256(asset)
    checksums = _fetch_text(
        f"https://www.renpy.org/dl/{version}/checksums.txt",
        "Ren'Py 官方校验文件", cancel=cancel)
    try:
        signed_checksums = renpy_release.verify_checksums(checksums)
    except openpgp.OpenPGPError as exc:
        raise DepInstallError(
            "Ren'Py 官方校验文件的 OpenPGP 签名校验失败，已停止一键下载；"
            "请到 https://www.renpy.org/latest.html 手动下载。",
            code="dep_signature_failed") from exc
    site_hash = _parse_sha256_section(signed_checksums, filename)
    if site_hash is None:
        raise DepInstallError(
            f"Ren'Py 官方校验文件（已验签）里没有 {filename} 的 SHA-256，"
            "已停止一键下载；请到官网手动下载。",
            code="dep_checksum_failed")
    if github_hash is not None and site_hash != github_hash:
        raise DepInstallError(
            "Ren'Py 官方签名校验文件给出的 SHA-256 与 GitHub Release 资产摘要不一致，"
            "已停止一键下载；请稍后重试，或到官网手动下载。",
            code="dep_checksum_failed")
    renpy_url = f"https://www.renpy.org/dl/{version}/{filename}"
    github_url = str(asset["browser_download_url"])
    size: Optional[int] = None
    try:
        size_val = int(asset.get("size") or 0)
        size = size_val if size_val > 0 else None
    except (TypeError, ValueError):
        size = None
    return {
        "tool": "sdk",
        "name": f"Ren'Py SDK {version}",
        "version": version,
        "filename": filename,
        "url": renpy_url,
        "urls": [renpy_url, github_url],
        "sha256": site_hash,
        "size": size,
    }


def _ffmpeg_release_asset(data: dict) -> tuple[str, str, str, dict]:
    """从 GyanD/codexffmpeg 最新 Release 取稳定版 (版本, 文件名, 期望 URL, 资产对象)。"""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise DepInstallError(
            "FFmpeg 构建发布信息异常，已停止一键下载；"
            "请到 https://ffmpeg.org/download.html 手动下载。",
            code="dep_source_failed")
    tag = data.get("tag_name")
    version = tag if isinstance(tag, str) else ""
    if not _FFMPEG_VERSION_RE.match(version):
        raise DepInstallError(
            "FFmpeg 最新 Release 不是可识别的稳定版本号，已停止一键下载；"
            "请稍后重试或改用手动下载。",
            code="dep_source_failed")
    filename = f"ffmpeg-{version}-full_build.zip"
    expected_url = (
        "https://github.com/GyanD/codexffmpeg/releases/download/"
        f"{version}/{filename}")
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise DepInstallError(
            "FFmpeg 构建发布信息里没有下载列表，请稍后重试或改用手动下载。",
            code="dep_source_failed")
    asset = next((
        item for item in assets if isinstance(item, dict)
        and item.get("name") == filename), None)
    if asset is None:
        raise DepInstallError(
            "FFmpeg 构建发布里没有找到 Windows x64 完整构建 zip；"
            "请到 https://ffmpeg.org/download.html 手动下载。",
            code="dep_source_failed")
    if str(asset.get("browser_download_url") or "") != expected_url:
        raise DepInstallError(
            "FFmpeg 安装包的下载地址异常，已停止一键下载；"
            "请到 https://ffmpeg.org/download.html 手动下载。",
            code="dep_source_failed")
    return version, filename, expected_url, asset


def resolve_ffmpeg_source(cancel: Optional[Callable[[], bool]] = None) -> dict:
    """解析 ffmpeg.org 列出的 Gyan.dev FFmpeg Windows 完整构建。

    信任链：Microsoft WinGet 仓库（microsoft/winget-pkgs）里 Gyan.FFmpeg 的
    installer YAML 给出该版本安装包 SHA-256 与 URL；同时要求 GitHub Release
    资产摘要与之相同。WinGet 清单由该仓库维护者更新，本仓库不需要逐个版本 pin。
    若新版还没被 WinGet 收录则明确拒绝并提示稍后重试，不静默装旧版。
    """
    raw = _fetch_text(FFMPEG_RELEASE_API, "FFmpeg 构建发布信息", cancel=cancel)
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise DepInstallError(
            "FFmpeg 构建发布信息返回的内容无法解析，请稍后重试或改用手动下载。",
            code="dep_source_failed",
        ) from exc
    version, filename, expected_url, asset = _ffmpeg_release_asset(data)
    digest = _asset_digest_sha256(asset)
    if digest is None:
        raise DepInstallError(
            "GitHub 没有为这个 FFmpeg 包提供有效的 SHA-256，已停止一键下载；"
            "请到 https://ffmpeg.org/download.html 手动下载。",
            code="dep_source_failed")
    manifest_url = (
        f"{_FFMPEG_WINGET_MANIFEST_BASE}{version}/"
        "Gyan.FFmpeg.installer.yaml")
    try:
        manifest_text = _fetch_text(
            manifest_url, "WinGet 仓库的 FFmpeg 安装清单", cancel=cancel)
    except DepInstallError as exc:
        if exc.params.get("status") == 404:
            raise DepInstallError(
                f"Microsoft WinGet 仓库还没有收录 FFmpeg {version} 的安装清单，"
                "已停止一键下载；请稍后重试，或到 ffmpeg.org 下载页手动安装。",
                code="dep_manifest_missing",
                params={"version": version}) from exc
        raise
    try:
        winget_hash = winget_manifest.find_x64_zip_installer(
            manifest_text, version, expected_url)
    except winget_manifest.ManifestError as exc:
        raise DepInstallError(
            f"WinGet 仓库里的 FFmpeg {version} 安装清单无法识别或与发布文件不一致，"
            "已停止一键下载；请稍后重试，或到 ffmpeg.org 下载页手动安装。",
            code="dep_manifest_invalid",
            params={"version": version}) from exc
    if winget_hash != digest:
        raise DepInstallError(
            f"FFmpeg {version} 的 WinGet 清单哈希与 GitHub 发布摘要不一致，"
            "已停止一键下载；请稍后重试，或到 ffmpeg.org 下载页手动安装。",
            code="dep_checksum_failed")
    size: Optional[int] = None
    try:
        size_val = int(asset.get("size") or 0)
        size = size_val if size_val > 0 else None
    except (TypeError, ValueError):
        size = None
    return {
        "tool": "ffmpeg",
        "name": f"FFmpeg {version}",
        "version": version,
        "filename": filename,
        "url": expected_url,
        "urls": [expected_url],
        "sha256": winget_hash,
        "size": size,
    }


# ---------------------------------------------------------------- 下载与校验

def _fmt_bytes(num: int) -> str:
    if num >= 1024 ** 3:
        return f"{num / 1024 ** 3:.1f} GB"
    if num >= 1024 ** 2:
        return f"{num / 1024 ** 2:.0f} MB"
    if num >= 1024:
        return f"{num / 1024:.0f} KB"
    return f"{num} B"


def _check_disk_space(path: Path, needed: int, label: str) -> None:
    if needed <= 0:
        return
    required = int(needed * 1.1)
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return  # 读不到磁盘信息不阻断，与工具其他磁盘预检口径一致
    if free < required:
        raise DepInstallError(
            f"磁盘空间不足：安装 {label} 预计需要约 {_fmt_bytes(required)}"
            f"（下载 + 解压，含 10% 余量），目标磁盘仅可用 {_fmt_bytes(free)}。"
            f"请清理磁盘后重试，或手动安装到空间充足的磁盘。",
            code="dep_disk_full",
            params={"need": _fmt_bytes(required), "free": _fmt_bytes(free)})


def _as_int(value: object) -> int:
    try:
        n = int(str(value).strip())
        return n if n > 0 else 0
    except (TypeError, ValueError):
        return 0


def _download_to(url: str, dest: Path, *, expected_sha256: str, label: str,
                 p: Progress, total_hint: Optional[int],
                 cancel: Optional[Callable[[], bool]]) -> int:
    """把 url 流式下载到 dest，边下边算 SHA-256；进度/取消/空间预检都在这里。"""
    _check_cancel(cancel)
    if not _https_host_allowed(url, _ALLOWED_DOWNLOAD_HOSTS):
        raise DepInstallError("下载地址不在允许来源白名单内，已停止。",
                              code="dep_host_blocked")
    hint = int(total_hint) if total_hint else 0
    if hint > _MAX_DOWNLOAD_BYTES:
        raise DepInstallError(
            f"{label} 的下载包体积超过允许上限"
            f"（{_fmt_bytes(_MAX_DOWNLOAD_BYTES)}），已停止一键下载。",
            code="dep_download_too_large")
    req = urllib.request.Request(url, headers={
        "User-Agent": _USER_AGENT, "Accept": "*/*",
    })
    digest = hashlib.sha256()
    got = 0
    total = 0
    try:
        # 连接阶段也放后台线程，取消时不用等 60s 连接超时
        resp = _urlopen_cancellable(
            req, timeout=_NET_TIMEOUT,
            allowed_hosts=_ALLOWED_DOWNLOAD_HOSTS, cancel=cancel)
        with resp:
            final_url = resp.geturl() or url
            if not _https_host_allowed(final_url, _ALLOWED_DOWNLOAD_HOSTS):
                raise DepInstallError("下载被重定向到白名单外的地址，已停止。",
                                      code="dep_host_blocked")
            total = _as_int(resp.headers.get("Content-Length")) or hint
            if total > _MAX_DOWNLOAD_BYTES:
                raise DepInstallError(
                    f"{label} 的下载大小超过允许上限"
                    f"（{_fmt_bytes(_MAX_DOWNLOAD_BYTES)}），已停止一键下载。",
                    code="dep_download_too_large")
            # 下载后还要解压并保留临时副本；按压缩包 4 倍估算初始空间，
            # 解压前再用 zip 中央目录里的真实解压总量复核一次。
            _check_disk_space(dest.parent, total * 4, label)
            p.emit("install", f"正在下载 {label}：0%",
                   code="dep_download", params={"name": label, "pct": 0})
            last_pct = 0
            with open(dest, "wb") as fh:
                while True:
                    _check_cancel(cancel)
                    chunk = resp.read(_CHUNK)
                    if not chunk:
                        break
                    fh.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    if got > _MAX_DOWNLOAD_BYTES:
                        raise DepInstallError(
                            f"{label} 下载内容超过允许上限"
                            f"（{_fmt_bytes(_MAX_DOWNLOAD_BYTES)}），已停止一键下载。",
                            code="dep_download_too_large")
                    if total > 0:
                        pct = min(100, (got * 100) // total)
                        if pct != last_pct and pct < 100:
                            last_pct = pct
                            p.emit("install", f"正在下载 {label}：{pct}%",
                                   code="dep_download",
                                   params={"name": label, "pct": pct})
    except DepInstallError:
        raise
    except procutil.TaskCancelled:
        raise
    except (urllib.error.HTTPError,) as exc:
        raise DepDownloadError(
            f"下载 {label} 失败：服务器返回 HTTP {exc.code}。"
            "请稍后重试，或改用手动下载。",
            params={"detail": f"HTTP {exc.code}"}) from exc
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError,
            OSError) as exc:
        raise DepDownloadError(
            f"下载 {label} 失败：网络异常或磁盘写入失败（{exc}）。"
            "请检查网络/磁盘后重试，或改用手动下载。",
            params={"detail": str(exc)}) from exc
    if total > 0 and got != total:
        raise DepDownloadError(
            f"下载 {label} 不完整：应为 {_fmt_bytes(total)}，实际收到 "
            f"{_fmt_bytes(got)}。请检查网络后重试。")
    if digest.hexdigest() != expected_sha256:
        raise DepInstallError(
            f"{label} 的 SHA-256 校验失败：下载内容与发布方公布的校验值不一致，已放弃安装。"
            "可能是网络被干扰，或上游刚更新了文件；请重试，或改用手动下载。",
            code="dep_checksum_failed")
    return got


def _download_with_sources(urls: list[str], dest: Path, *, expected_sha256: str,
                           label: str, p: Progress,
                           total_hint: Optional[int],
                           cancel: Optional[Callable[[], bool]],
                           used_url: Optional[list[str]] = None) -> int:
    """按顺序尝试下载源；只有暂时性下载失败才换下一个来源，
    校验失败/超限/取消立即终止。"""
    if not urls:
        raise DepInstallError("没有可用的下载地址，请改用手动下载。",
                              code="dep_download_failed")
    last_error: Optional[DepDownloadError] = None
    for attempt in range(2):
        for url in urls:
            _check_cancel(cancel)
            try:
                got = _download_to(
                    url, dest, expected_sha256=expected_sha256, label=label,
                    p=p, total_hint=total_hint, cancel=cancel)
                if used_url is not None:
                    used_url[:] = [url]
                return got
            except DepDownloadError as exc:
                last_error = exc
                _LOG.info("下载源失败（%s，第 %d 轮）：%s",
                          label, attempt + 1, exc)
        if attempt == 0:
            # 暂时性网络错误重试一轮；退避期间可随时取消
            _sleep_cancel(cancel, 0.8)
    if last_error is not None:
        raise last_error
    raise DepInstallError("下载失败，请稍后重试，或改用手动下载。",
                          code="dep_download_failed")


def _preflight_archive(archive: Path, label: str) -> int:
    """解压前核对 zip 条目数/解压后总量/磁盘空间，防异常大包与解压炸弹。"""
    if archive.suffix.lower() != ".zip":
        raise DepInstallError(
            f"{label} 的下载包不是受支持的 zip 格式，已停止安装。",
            code="dep_archive_failed")
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise DepInstallError(
            f"{label} 的压缩包无法读取：{exc}。请重试或改用手动下载。",
            code="dep_archive_failed") from exc
    if len(infos) > _MAX_ARCHIVE_ENTRIES:
        raise DepInstallError(
            f"{label} 的压缩包条目过多（{len(infos)} 个，上限 "
            f"{_MAX_ARCHIVE_ENTRIES}），已停止安装。",
            code="dep_archive_failed")
    total = 0
    for info in infos:
        if info.is_dir():
            continue
        total += max(0, int(info.file_size or 0))
        if total > _MAX_UNCOMPRESSED_BYTES:
            raise DepInstallError(
                f"{label} 解压后体积超过允许上限"
                f"（{_fmt_bytes(_MAX_UNCOMPRESSED_BYTES)}），已停止安装。",
                code="dep_archive_failed")
    _check_disk_space(toolpath.managed_tools_dir(), total, f"{label} 解压")
    return total


def _cleanup_stale_staging() -> None:
    """清理上一次被强杀留下的 staging（只动超过 6 小时的）。

    旧安装备份 .<name>.old-* 不自动删除：换入/回滚异常时它可能是唯一可用副本，
    宁可留给用户手工恢复，也不按时间通配清掉。
    """
    root = toolpath.managed_tools_dir()
    if not root.is_dir():
        return
    cutoff = time.time() - _STAGING_MAX_AGE
    for pattern in (".*-staging-*",):
        try:
            candidates = list(root.glob(pattern))
        except OSError:
            continue
        for path in candidates:
            try:
                if path.is_dir() and path.stat().st_mtime < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                continue


# ---------------------------------------------------------------- 解压、验证、落位

def _check_cancel(cancel: Optional[Callable[[], bool]]) -> None:
    if cancel is not None and cancel():
        raise procutil.TaskCancelled("安装已取消")


def _find_named_file(root: Path, filename: str) -> Optional[Path]:
    target = filename.lower()
    for path in root.rglob("*"):
        if path.is_file() and path.name.lower() == target:
            return path
    return None


def _find_sdk_dir(root: Path) -> Path:
    """在解压结果里找带启动器的 SDK 根目录（优先浅层，再兜底递归）。"""
    if sdk_mod.is_sdk_dir(str(root)):
        return root
    try:
        children = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        children = []
    for child in children:
        if sdk_mod.is_sdk_dir(str(child)):
            return child
    for name in ("renpy.exe", "renpy.sh"):
        for hit in root.rglob(name):
            if hit.is_file() and sdk_mod.is_sdk_dir(str(hit.parent)):
                return hit.parent
    raise DepInstallError(
        "解压后的 SDK 里找不到 renpy 启动器，已放弃安装；请到官网手动下载。",
        code="dep_archive_failed")


def _copy_license_files(unpacked: Path, payload: Path,
                        extra_dirs: tuple[Path, ...] = ()) -> None:
    """随工具保留官方许可/说明文件（若能找到且不太大），方便用户留档。"""
    prefixes = ("license", "copying", "readme")
    seen: set[str] = set()
    dirs = [unpacked, *extra_dirs]
    try:
        # 官方包的许可文件常在压缩包顶层目录或 bin/ 旁边，两处都看一眼
        dirs.extend(p for p in unpacked.iterdir() if p.is_dir())
    except OSError:
        pass
    for folder in dirs:
        if not folder.is_dir():
            continue
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_file():
                continue
            lower = entry.name.lower()
            if not lower.startswith(prefixes):
                continue
            if entry.name in seen:
                continue
            try:
                if entry.stat().st_size > 1024 * 1024:
                    continue
                shutil.copy2(entry, payload / entry.name)
                seen.add(entry.name)
            except OSError:
                continue


def _build_ffmpeg_payload(unpacked: Path, payload: Path) -> None:
    ffmpeg_exe = _find_named_file(unpacked, "ffmpeg.exe")
    ffprobe_exe = _find_named_file(unpacked, "ffprobe.exe")
    if ffmpeg_exe is None or ffprobe_exe is None:
        raise DepInstallError(
            "下载的 FFmpeg 包里没有找到 ffmpeg.exe / ffprobe.exe，"
            "发布包结构可能已变化；请改用手动下载。",
            code="dep_archive_failed")
    payload.mkdir(parents=True, exist_ok=True)
    # 移动而不是复制：解压目录和 payload 同时存在时，再复制两份几百 MB 的
    # exe 会抬高磁盘峰值并可能让已通过预检的安装晚失败。
    shutil.move(str(ffmpeg_exe), str(payload / "ffmpeg.exe"))
    shutil.move(str(ffprobe_exe), str(payload / "ffprobe.exe"))
    _copy_license_files(unpacked, payload, extra_dirs=(ffmpeg_exe.parent,))


def _build_sdk_payload(unpacked: Path, payload: Path, version: str) -> str:
    sdk_dir = _find_sdk_dir(unpacked)
    folder_name = sdk_dir.name if sdk_dir != unpacked else f"renpy-{version}-sdk"
    folder_name = re.sub(r"[^0-9A-Za-z._-]", "_", folder_name) or "renpy-sdk"
    payload.mkdir(parents=True, exist_ok=True)
    shutil.move(str(sdk_dir), str(payload / folder_name))
    (payload / _SDK_MANIFEST).write_text(
        json.dumps({"folder": folder_name, "version": version},
                   ensure_ascii=False),
        encoding="utf-8")
    return folder_name


def _proc_output(proc) -> tuple[int, str]:
    """统一读取子进程退出码与合并后的 stdout/stderr 文本。"""
    out = b""
    for stream in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
        if isinstance(stream, bytes):
            out += stream
        elif isinstance(stream, str):
            out += stream.encode("utf-8", "replace")
    code = getattr(proc, "returncode", 1)
    return (1 if code is None else int(code)), out.decode("utf-8", "replace")


def _run_version_command(args: list[str], timeout: float = 90.0) -> tuple[int, str]:
    proc = procutil.run_quiet(args, capture_output=True, timeout=timeout)
    return _proc_output(proc)


def _verify_ffmpeg(payload: Path, expected_version: Optional[str] = None) -> None:
    try:
        code, out = _run_version_command(
            [str(payload / "ffmpeg.exe"), "-version"], timeout=60.0)
    except procutil.TaskCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DepInstallError(
            f"下载的 FFmpeg 无法启动（{exc}），已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "FFmpeg"}) from exc
    if code != 0 or "ffmpeg version" not in out.lower():
        raise DepInstallError(
            "下载的 FFmpeg 版本自检失败，已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "FFmpeg"})
    if expected_version and expected_version not in out:
        raise DepInstallError(
            f"下载的 FFmpeg 版本与发布包不一致（期望 {expected_version}），"
            "已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "FFmpeg"})
    try:
        code, probe_out = _run_version_command(
            [str(payload / "ffprobe.exe"), "-version"], timeout=60.0)
    except procutil.TaskCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DepInstallError(
            f"下载的 ffprobe 无法启动（{exc}），已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "FFmpeg"}) from exc
    if code != 0 or "ffprobe version" not in probe_out.lower():
        raise DepInstallError(
            "下载的 ffprobe 版本自检失败，已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "FFmpeg"})


def _verify_sdk(payload: Path, expected_version: Optional[str] = None) -> None:
    sdk_dir = _find_sdk_dir(payload)
    try:
        launcher = sdk_mod.require_launcher(str(sdk_dir))
        code, out = _run_version_command([launcher, "--version"], timeout=90.0)
    except procutil.TaskCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DepInstallError(
            f"下载的 Ren'Py SDK 无法启动（{exc}），已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "Ren'Py SDK"}) from exc
    # 不同版本的 Ren'Py 启动器 --version 输出不同：8.6.2 实测只打印
    # "8.6.2.26112614"（没有 "Ren'Py" 前缀），所以只要求退出码 0 且有输出。
    if code != 0 or not out.strip():
        raise DepInstallError(
            "下载的 Ren'Py SDK 版本自检失败，已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "Ren'Py SDK"})
    if expected_version and expected_version not in out:
        raise DepInstallError(
            f"下载的 Ren'Py SDK 版本与发布包不一致（期望 {expected_version}），"
            "已放弃安装；请改用手动下载。",
            code="dep_verify_failed", params={"name": "Ren'Py SDK"})


def _swap_install(payload: Path, target: Path) -> None:
    """把 payload 目录换到 target：旧目录先挪开，失败尽力回滚并把备份路径告诉用户。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    backup: Optional[Path] = None
    if target.exists():
        backup = target.with_name(f".{target.name}.old-{uuid.uuid4().hex[:8]}")
        try:
            os.replace(str(target), str(backup))
        except OSError as exc:
            raise DepInstallError(
                f"无法替换已有的 {target.name} 目录：它可能正被其他程序占用，"
                "请关闭相关程序后重试。",
                code="dep_swap_failed", params={"backup": "—"}) from exc
    try:
        os.replace(str(payload), str(target))
    except OSError as exc:
        restore_error: Optional[OSError] = None
        if backup is not None and not target.exists():
            try:
                os.replace(str(backup), str(target))
                backup = None
            except OSError as restore_exc:
                restore_error = restore_exc
        if backup is not None:
            detail = (f"；自动恢复旧安装也失败：{restore_error}"
                      if restore_error is not None else "")
            raise DepInstallError(
                f"安装落位失败：{exc}{detail}。"
                f"旧安装目录保留在 {backup}；请关闭占用程序后把它改回 {target.name}，"
                "或删除后重新安装。",
                code="dep_swap_failed", params={"backup": str(backup)}) from exc
        raise DepInstallError(
            f"安装落位失败：{exc}", code="dep_swap_failed",
            params={"backup": "—"}) from exc
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


def _swap_sdk_install(payload: Path, sdk_folder: str, root: Path) -> None:
    """只替换受管 SDK 版本子目录与清单，保留 tools/sdk/ 里用户手工放进去的其他文件。"""
    if root.exists() and _is_link(root):
        raise DepInstallError(
            "受管 SDK 目录被替换成了链接，已停止安装。",
            code="dep_swap_failed", params={"backup": "—"})
    root.mkdir(parents=True, exist_ok=True)
    prev_folder = _read_sdk_manifest_folder(root)
    _swap_install(payload / sdk_folder, root / sdk_folder)
    try:
        os.replace(str(payload / _SDK_MANIFEST), str(root / _SDK_MANIFEST))
    except OSError as exc:
        raise DepInstallError(
            f"写入受管 SDK 清单失败：{exc}；SDK 文件已就位，请关闭占用程序后重试。",
            code="dep_swap_failed", params={"backup": "—"}) from exc
    if prev_folder and prev_folder != sdk_folder:
        old_child = root / prev_folder
        if (old_child.parent == root and _is_within(old_child, root)
                and not _is_link(old_child) and old_child.is_dir()):
            shutil.rmtree(old_child, ignore_errors=True)


def _find_defender_cli() -> Optional[str]:
    if sys.platform != "win32":
        return None
    candidates: list[Path] = []
    for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(Path(base) / "Windows Defender" / "MpCmdRun.exe")
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    platform_root = Path(program_data) / "Microsoft" / "Windows Defender" / "Platform"
    try:
        candidates.extend(sorted(
            platform_root.glob("*/MpCmdRun.exe"), reverse=True))
    except OSError:
        pass
    for path in candidates:
        try:
            if path.is_file():
                return str(path)
        except OSError:
            continue
    return None


def _defender_scan(target: Path) -> Optional[bool]:
    """用 Windows Defender 扫描目标。True=干净，False=报毒，None=不可用。"""
    exe = _find_defender_cli()
    if exe is None:
        return None
    try:
        proc = procutil.run_quiet([
            exe, "-Scan", "-ScanType", "3", "-File", str(target),
            "-DisableRemediation",
        ], capture_output=True, timeout=_DEFENDER_TIMEOUT)
    except procutil.TaskCancelled:
        raise
    except Exception:  # noqa: BLE001 - 扫描器不可用时降级为未扫描
        return None
    code, text = _proc_output(proc)
    low = text.lower()
    if code == 0:
        return True
    # 很多机器上 Defender 被策略禁用/在沙箱里不可用，会返回 2 + HRESULT 错误；
    # 仅当输出明确符合 MpCmdRun 的 HRESULT 报错且不含威胁检出关键字时才降级为不可用，
    # 防止路径名或威胁名里恰好出现 "0x800" 绕过报毒拦截。
    if code == 2:
        has_threat = any(tok in low for tok in ("threat", "malware", "found", "detected"))
        has_hresult = bool(
            re.search(r"(?:^|\b)hr\s*=\s*0x[0-9a-f]{8}\b", low)
            or re.search(r"(?:^|\b)error(?:\s+code)?[:\s]+0x800[0-9a-f]{5}\b", low)
        )
        if has_threat or not has_hresult:
            return False
    return None


_MOTW_SUFFIXES = frozenset({
    ".exe", ".dll", ".pyd", ".com", ".bat", ".cmd", ".ps1", ".sys",
})


def _mark_motw(payload: Path, source_url: str) -> int:
    """给最终 payload 的 Windows 可执行文件写 Mark-of-the-Web（ZoneId=3）。"""
    if sys.platform != "win32":
        return 0
    zone = ("[ZoneTransfer]\r\nZoneId=3\r\nHostUrl="
            + str(source_url or "") + "\r\n")
    marked = 0
    for path in payload.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in _MOTW_SUFFIXES:
            continue
        try:
            with open(str(path) + ":Zone.Identifier", "w",
                      encoding="utf-8", newline="") as fh:
                fh.write(zone)
            marked += 1
        except OSError:
            _LOG.info("写入 Mark-of-the-Web 失败：%s", path, exc_info=True)
    return marked


# ---------------------------------------------------------------- 主入口

def install_tool(tool_id: str, *, progress: Optional[Progress] = None,
                 cancel: Optional[Callable[[], bool]] = None) -> dict:
    """下载并安装指定依赖，返回 {tool, name, version, path}。

    取消时抛 procutil.TaskCancelled；失败抛 DepInstallError（中文人话）。
    任何失败/取消都会清掉临时目录，不改动已存在的正式安装。
    """
    if tool_id not in INSTALLABLE_IDS:
        raise DepInstallError(
            "不支持的依赖项：只能一键安装 Ren'Py SDK 或 FFmpeg。",
            code="dep_bad_id")
    if not platform_supported():
        raise DepInstallError(
            "一键下载目前仅支持 Windows；请按页面上的下载链接手动安装。",
            code="dep_platform")
    p = progress if progress is not None else Progress(None)
    label = tool_label(tool_id)
    p.emit("install", f"正在获取 {label} 的下载信息…",
           code="dep_resolve", params={"name": label})
    try:
        source = (resolve_sdk_source(cancel=cancel) if tool_id == "sdk"
                  else resolve_ffmpeg_source(cancel=cancel))
    except DepInstallError as exc:
        if not exc.code:
            exc.code = "dep_source_failed"
        raise
    label = source["name"]
    _check_cancel(cancel)
    _cleanup_stale_staging()

    root = toolpath.managed_tools_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{tool_id}-staging-", dir=str(root)))
    except OSError as exc:
        raise DepInstallError(
            f"无法在工具数据目录 {root} 创建临时目录：{exc}。"
            "请检查磁盘空间与写入权限后重试。",
            code="dep_generic") from exc
    try:
        archive_path = staging / source["filename"]
        urls = source.get("urls") or [source["url"]]
        actual_urls: list[str] = []
        _download_with_sources(
            urls, archive_path,
            expected_sha256=source["sha256"], label=label, p=p,
            total_hint=source.get("size"), cancel=cancel,
            used_url=actual_urls)
        downloaded_url = actual_urls[0] if actual_urls else str(source.get("url") or "")
        _check_cancel(cancel)

        # 解压前先看压缩包结构与体积上限，再复核磁盘空间（防异常大包/解压炸弹）
        _preflight_archive(archive_path, label)
        _check_cancel(cancel)

        p.emit("install", f"正在解压 {label}…",
               code="dep_extract", params={"name": label})
        unpacked = Path(archives.extract_archive(
            str(archive_path), str(staging / "unpacked")))
        _check_cancel(cancel)

        payload = staging / "payload"
        if tool_id == "ffmpeg":
            _build_ffmpeg_payload(unpacked, payload)
            target = toolpath.managed_ffmpeg_dir()
            sdk_folder = None
        else:
            sdk_folder = _build_sdk_payload(unpacked, payload, source["version"])
            target = toolpath.managed_sdk_root()

        if _find_defender_cli() is not None:
            p.emit("install", f"正在用 Windows Defender 扫描 {label}…",
                   code="dep_scan", params={"name": label})
            verdict = _defender_scan(payload)
            _check_cancel(cancel)
            if verdict is False:
                raise DepInstallError(
                    f"Windows Defender 在下载的 {label} 中报告了威胁，已停止安装；"
                    "请勿运行该文件，并到下载页手动核对来源。",
                    code="dep_scan_threat", params={"name": label})
            if verdict is None:
                p.emit("install",
                       "Windows Defender 扫描不可用，跳过自动病毒扫描。",
                       code="dep_scan_skip")
        else:
            p.emit("install",
                   "未检测到可用的 Windows Defender，跳过自动病毒扫描。",
                   code="dep_scan_skip")

        p.emit("install", f"正在验证 {label} 能否运行…",
               code="dep_confirm", params={"name": label})
        try:
            if tool_id == "ffmpeg":
                _verify_ffmpeg(payload, source.get("version"))
            else:
                _verify_sdk(payload, source.get("version"))
        except DepInstallError as exc:
            if not exc.code:
                exc.code = "dep_verify_failed"
            exc.params["name"] = label
            raise
        _check_cancel(cancel)

        # 自检通过后再打上 Windows 的来源标记；最终安装的 exe/dll 仍保留
        # 系统级下载来源信息（与浏览器下载解压后的行为一致）。
        _mark_motw(payload, downloaded_url)
        if sdk_folder is not None:
            _swap_sdk_install(payload, sdk_folder, target)
            installed = target / sdk_folder
        else:
            _swap_install(payload, target)
            installed = target
        p.emit("install", f"{label} 已安装完成",
               code="dep_done", params={"name": label})
        return {
            "tool": tool_id,
            "name": label,
            "version": source.get("version"),
            "path": str(installed),
        }
    except DepInstallError:
        raise
    except procutil.TaskCancelled:
        raise
    except archives.ArchiveError as exc:
        raise DepInstallError(
            f"解压 {label} 失败：{exc}", code="dep_archive_failed") from exc
    except (OSError, shutil.Error) as exc:
        raise DepInstallError(
            f"安装 {label} 失败：{exc}。请检查磁盘空间与写入权限后重试，"
            "或改用手动下载。", code="dep_generic") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
