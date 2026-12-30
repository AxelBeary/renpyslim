"""Ren'Py checksums OpenPGP 验签的回归测试（离线，使用官方 8.6.2 签名样本）。"""
from __future__ import annotations

from pathlib import Path

import pytest

from rtools import openpgp, renpy_release

ROOT = Path(__file__).resolve().parents[1]
CHECKSUMS = ROOT / "tests" / "fixtures" / "renpy-checksums-8.6.2.txt"
SDK_HASH = "a740bb9c3268ebf9d78ea5f121c63ea6bcdfd7bd4ff6e5b139b8a8dbc56b6e97"


def _text() -> str:
    return CHECKSUMS.read_text(encoding="utf-8")


def test_embedded_key_verifies_official_checksums():
    clear = renpy_release.verify_checksums(_text())
    assert SDK_HASH in clear
    assert "-----BEGIN PGP SIGNATURE-----" not in clear
    assert "renpy-8.6.2-sdk.zip" in clear


def test_tampered_checksum_text_is_rejected():
    bad = _text().replace(SDK_HASH, "b" + SDK_HASH[1:])
    assert bad != _text()
    with pytest.raises(openpgp.OpenPGPError):
        renpy_release.verify_checksums(bad)


def test_missing_signature_is_rejected():
    unsigned = _text().split("-----BEGIN PGP SIGNATURE-----")[0]
    with pytest.raises(openpgp.OpenPGPError, match="签名|SIGNATURE"):
        renpy_release.verify_checksums(unsigned)


def test_wrong_pinned_fingerprint_is_rejected():
    with pytest.raises(openpgp.OpenPGPError, match="指纹"):
        openpgp.verify_clearsigned(_text(), renpy_release.RENPY_SIGNING_KEY,
                                   "0" * 40)


def test_hash_header_mismatch_is_rejected():
    bad = _text().replace("Hash: SHA512", "Hash: SHA256", 1)
    with pytest.raises(openpgp.OpenPGPError, match="Hash"):
        renpy_release.verify_checksums(bad)


def test_invalid_key_armor_is_rejected():
    with pytest.raises(openpgp.OpenPGPError):
        openpgp.verify_clearsigned(_text(), "not a key",
                                   renpy_release.RENPY_SIGNING_KEY_FINGERPRINT)


def test_trailing_spaces_in_cleartext_match_rfc4880():
    head, sig = _text().split("-----BEGIN PGP SIGNATURE-----", 1)
    head_lines = head.splitlines()
    # 在正文行末加空格/制表符：按 RFC 4880 §7.1 规范化后签名仍应通过。
    padded = []
    in_body = False
    for line in head_lines:
        if in_body and line:
            padded.append(line + " \t ")
        else:
            padded.append(line)
        if not in_body and line.strip() == "":
            in_body = True
    rebuilt = "\n".join(padded) + "\n-----BEGIN PGP SIGNATURE-----" + sig
    clear = renpy_release.verify_checksums(rebuilt)
    assert SDK_HASH in clear


def test_packet_header_missing_high_bit_is_rejected():
    with pytest.raises(openpgp.OpenPGPError, match="数据包头"):
        openpgp._read_packets(b"\x04\x01\x00")
