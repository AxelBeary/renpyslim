"""PR-02 security regression tests: safe_join, 7z/zip traversal, symlink cleanup, APK secrets, Host/CSRF, updater URL."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from rtools import apk, archives, cleanup, updater, utils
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
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "keep.log"
    victim.write_text("important", encoding="utf-8")

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "errors.txt").write_text("junk", encoding="utf-8")
    (proj / "link_dir").symlink_to(outside, target_is_directory=True)
    (proj / "log.txt").symlink_to(victim)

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
