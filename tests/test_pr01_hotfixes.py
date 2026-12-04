"""PR-01 regression tests: /api/analyze startup, macOS _open_in_desktop, frontend guards, repo hygiene."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from web import app as web_app


def test_api_analyze_non_apk_starts_and_completes(tmp_path: Path):
    proj = tmp_path / "demo_game"
    (proj / "game").mkdir(parents=True)
    (proj / "game" / "script.rpy").write_text('label start:\n    "hello"\n', encoding="utf-8")

    client = TestClient(web_app.app)
    resp = client.post(
        "/api/analyze",
        json={"path": str(proj), "mode": "project"},
        headers={"host": "127.0.0.1:52786"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data is not None and data.get("ok") is True
    job_id = data["job"]
    assert isinstance(job_id, str) and job_id

    status = None
    for _ in range(40):
        jr = client.get(f"/api/job/{job_id}", headers={"host": "127.0.0.1:52786"}).json()
        status = jr.get("status")
        if status in ("done", "error"):
            break
        time.sleep(0.05)
    assert status == "done"


def test_open_in_desktop_macos_ignores_missing_display(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    with patch.object(subprocess, "run", side_effect=fake_run):
        web_app._open_in_desktop(tmp_path, select=False)
        web_app._open_in_desktop(tmp_path / "a.txt", select=True)

    assert calls == [["open", str(tmp_path)], ["open", "-R", str(tmp_path / "a.txt")]]


def test_leftover_r4_script_removed():
    repo_root = Path(__file__).resolve().parent.parent
    assert not (repo_root / "_r4.py").exists()


def test_frontend_hotfix_guards():
    js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text(encoding="utf-8")
    assert "tar\\.bz2" in js
    assert 'd.status === "queued"' in js
    assert 'd.status === "canceled"' in js
    assert 'inputId === "fs_src"' in js
