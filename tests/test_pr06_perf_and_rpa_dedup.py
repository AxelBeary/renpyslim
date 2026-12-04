"""PR-06 tests: RPA-3.0 SHA-256 zero-copy deduplication, ZIP_STORED media, ADR-001."""
from __future__ import annotations

import zipfile
from pathlib import Path

from rtools import archives, rpa


def test_rpa_writer_zero_copy_deduplication(tmp_path: Path):
    payload = bytes(range(256)) * 256  # 64 KB
    out = tmp_path / "dedup.rpa"
    w = rpa.RpaWriter(str(out))
    w.add("images/cg_a.png", payload)
    w.add("images/cg_b.png", payload)
    w.add("images/cg_c.png", payload)
    w.close()

    # 3 copies of 64KB should take ~64KB, not 192KB
    assert out.stat().st_size < len(payload) * 2
    assert w.dedup_saved_bytes == len(payload) * 2

    with rpa.RpaArchive(str(out)) as arc:
        assert arc.read("images/cg_a.png") == payload
        assert arc.read("images/cg_b.png") == payload
        assert arc.read("images/cg_c.png") == payload


def test_create_zip_uses_stored_for_precompressed_media(tmp_path: Path):
    src = tmp_path / "game_dist"
    src.mkdir()
    (src / "bg.webp").write_bytes(b"RIFF" + b"x" * 2048)
    (src / "script.rpy").write_text("label start:\n    pass\n" * 50, encoding="utf-8")
    zp = tmp_path / "out.zip"
    archives.create_zip(str(src), str(zp))

    with zipfile.ZipFile(zp, "r") as zf:
        infos = {Path(i.filename).name: i for i in zf.infolist()}
        assert infos["bg.webp"].compress_type == zipfile.ZIP_STORED
        assert infos["script.rpy"].compress_type == zipfile.ZIP_DEFLATED


def test_adr_001_exists():
    adr = Path(__file__).resolve().parent.parent / "docs/ADR-001-rust-evaluation.md"
    assert adr.is_file()
    assert "ADR-001" in adr.read_text(encoding="utf-8")
