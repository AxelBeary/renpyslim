"""PR-02 security regression tests: safe_join, 7z/zip traversal, symlink cleanup, APK secrets, Host/CSRF, updater URL."""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from rtools import apk, archives, cleanup, procutil, updater, utils
from web import app as web_app


def test_safe_join_blocks_nul_absolute_and_traversal(tmp_path: Path):
    assert utils.safe_join(tmp_path, "a/b.png") == tmp_path / "a/b.png"
    assert utils.safe_join(tmp_path, "../escape.txt") is None
    assert utils.safe_join(tmp_path, "/etc/passwd") is None
    assert utils.safe_join(tmp_path, "C:/Windows/win.ini") is None
    assert utils.safe_join(tmp_path, "a\x00b.txt") is None


def test_zip_extract_skips_traversal_entries(tmp_path: Path):
    zp = tmp_path / "evil.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("good.txt", b"ok")
        zf.writestr("../escape.txt", b"bad")
    out = tmp_path / "out"
    archives.extract_archive(str(zp), str(out))
    assert (out / "good.txt").read_bytes() == b"ok"
    assert not (tmp_path / "escape.txt").exists()


def test_cleanup_and_quarantine_do_not_follow_symlinks(tmp_path: Path):
    """清理/隔离不得顺着软链跑到工程外去删文件。

    建链接要特权：Windows 上普通账号建符号链接会报 WinError 1314
    （需要管理员或开发者模式），所以照仓库既有口径 `pytest.skip`，
    理由串必须命中 conftest 的跳过白名单，否则跳过守卫会判会话失败。
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "keep.log"
    victim.write_text("important", encoding="utf-8")

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "errors.txt").write_text("junk", encoding="utf-8")
    try:
        (proj / "link_dir").symlink_to(outside, target_is_directory=True)
        (proj / "log.txt").symlink_to(victim)
    except OSError:
        pytest.skip("本机不支持创建符号链接")

    cleanup.clean_junk(str(proj))
    assert not (proj / "errors.txt").exists()
    assert victim.exists()  # outside file untouched
    assert cleanup.quarantine_files(str(proj), ["../outside/keep.log"]) == []
    assert victim.exists()


def test_guard_rejects_missing_host_and_cross_site_post():
    client = TestClient(web_app.app)
    r_empty = client.get("/api/env", headers={"host": ""})
    assert r_empty.status_code == 403
    r_xs = client.post(
        "/api/analyze",
        json={"path": "/tmp"},
        headers={"host": "127.0.0.1:52786", "sec-fetch-site": "cross-site"},
    )
    assert r_xs.status_code == 403


def test_updater_rejects_javascript_and_foreign_urls():
    payload = b'{"tag_name": "v9.9.9", "html_url": "javascript:alert(1)"}'

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass

    with patch("urllib.request.urlopen", return_value=_Resp(payload)):
        info = updater.check_update()
    assert info is not None
    assert info["url"] == updater.RELEASE_PAGE


def test_apk_cmd_dangerous_includes_extended_chars():
    for ch in ("!", ";", "(", ")", "\n", "\r", "&", "%"):
        assert ch in apk._CMD_DANGEROUS


def test_run_quiet_only_accepts_argv_lists():
    """命令注入回归：外部命令只走参数列表，命令行字符串与 shell=True 都拒绝。"""
    with pytest.raises(TypeError):
        procutil.run_quiet("echo hello")
    with pytest.raises(ValueError):
        procutil.run_quiet([sys.executable, "-c", "pass"], shell=True)

    proc = procutil.run_quiet(
        [sys.executable, "-c", "print('ok')"], capture_output=True)
    assert proc.returncode == 0
    assert proc.stdout.strip() == b"ok"
    assert list(proc.args)[:1] == [sys.executable]


def test_frontend_avoids_raw_html_sinks_for_untrusted_data():
    """XSS 回归：不新增 outerHTML/document.write，更新提示不再拼 innerHTML。"""
    app_js = (Path(__file__).resolve().parent.parent
              / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "outerHTML" not in app_js
    assert "document.write" not in app_js
    assert "insertAdjacentHTML" not in app_js
    # 更新提示的版本号/链接来自远端接口，必须走 textContent / DOM API
    assert 'updbox").innerHTML' not in app_js
