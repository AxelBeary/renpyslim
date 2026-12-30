"""自更新检查（BACKLOG F2）：对比 GitHub 最新发布版本。

只做"检查 + 告知"，不自动下载替换——下载由用户点链接完成，简单可靠。
检查失败一律静默（网络不通/限流都不打扰用户）。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from . import __version__

REPO = "AxelBeary/renpyslim"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE = f"https://github.com/{REPO}/releases"


def _norm(tag: str) -> tuple:
    """'v0.9.0' -> (0, 9, 0)，解析失败返回 (0,)

    先剥离 "-" 及其后缀（如 v1.0.0-beta → 1.0.0），否则带预发布后缀的
    标签整个解析失败被当 0，白白报/漏报更新。
    """
    s = tag.lstrip("vV").split("-", 1)[0]
    try:
        return tuple(int(x) for x in s.split("."))
    except ValueError:
        return (0,)


_ALLOWED_UPDATE_HOSTS = frozenset({"api.github.com", "github.com"})


class _SafeUpdateRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urljoin, urlsplit
        target = urljoin(req.full_url, newurl)
        parts = urlsplit(target)
        if parts.scheme != "https" or (parts.hostname or "").lower() not in _ALLOWED_UPDATE_HOSTS:
            raise urllib.error.URLError("update redirect host blocked")
        return super().redirect_request(req, fp, code, msg, headers, target)


def check_update(timeout: float = 6.0) -> Optional[dict]:
    """返回 {update_available, latest, url}；检查失败返回 None。"""
    try:
        import posixpath
        from urllib.parse import urlsplit
        req = urllib.request.Request(API_URL, headers={"User-Agent": "RenPySlim"})
        # 兼容测试里对 urllib.request.urlopen 的 monkeypatch；未 patch 时走带重定向校验的 opener
        opener_urlopen = urllib.request.urlopen
        if opener_urlopen is _ORIG_URLOPEN:
            opener = urllib.request.build_opener(_SafeUpdateRedirect)
            cm = opener.open(req, timeout=timeout)
        else:
            cm = opener_urlopen(req, timeout=timeout)
        with cm as resp:
            raw = resp.read(256 * 1024)
        data = json.loads(raw.decode("utf-8"))
        latest = str(data.get("tag_name", ""))
        if not latest:
            return None
        cand_url = str(data.get("html_url") or "")
        parsed = urlsplit(cand_url)
        norm_path = posixpath.normpath(parsed.path or "")
        safe_url = (
            cand_url
            if parsed.scheme == "https"
            and (parsed.hostname or "").lower() == "github.com"
            and (norm_path == f"/{REPO}" or norm_path.startswith(f"/{REPO}/"))
            and ".." not in (parsed.path or "").split("/")
            else RELEASE_PAGE
        )
        return {
            "update_available": _norm(latest) > _norm(__version__),
            "latest": latest,
            "current": __version__,
            "url": safe_url,
        }
    except Exception:
        return None


_ORIG_URLOPEN = urllib.request.urlopen
