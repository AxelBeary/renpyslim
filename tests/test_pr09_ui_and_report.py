"""PR-09 tests: /api/probe, quote stripping, sevenzip env key, offline HTML diff report XSS escaping."""
from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from rtools import report_html
from web import app as web_app


def test_api_probe_and_quote_stripping(tmp_path: Path):
    proj = tmp_path / "vn_proj"
    (proj / "game").mkdir(parents=True)
    (proj / "game" / "script.rpy").write_text('label start:\n    "hi"\n', encoding="utf-8")

    client = TestClient(web_app.app)
    r = client.post(
        "/api/probe",
        json={"path": f'"{proj}"'},
        headers={"host": "127.0.0.1:52786"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["kind"] == "project"


def test_api_env_exposes_sevenzip_status():
    client = TestClient(web_app.app)
    r = client.get("/api/env", headers={"host": "127.0.0.1:52786"})
    assert r.status_code == 200
    assert "sevenzip" in r.json()["environment"]


def test_generate_html_report_escapes_xss_and_is_offline(tmp_path: Path):
    out = tmp_path / "audit_report.html"
    report_html.generate_html_report(
        {
            "title": "<script>alert(1)</script> Demo",
            "old_bytes": 10 * 1024 * 1024,
            "new_bytes": 4 * 1024 * 1024,
            "top_changes": [
                {"src": "images/<img src=x>.png", "action": "webp", "old_size": 5000000, "new_size": 1000000}
            ],
        },
        out,
    )
    html_text = out.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert "http://" not in html_text and "https://" not in html_text
