"""WinGet 安装清单窄解析器的回归测试。"""
from __future__ import annotations

from pathlib import Path

import pytest

from rtools import winget_manifest

FIXTURE = (Path(__file__).resolve().parent / "fixtures" /
           "gyan-ffmpeg-installer-9.1.yaml")
URL = ("https://github.com/GyanD/codexffmpeg/releases/download/9.1/"
       "ffmpeg-9.1-full_build.zip")
SHA = "f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48"


def test_reads_actual_winget_manifest():
    text = FIXTURE.read_text(encoding="utf-8")
    assert winget_manifest.find_x64_zip_installer(text, "9.1", URL) == SHA
    assert winget_manifest._scan_installers(text)[:2] == ("9.1", "zip")


def test_selects_x64_zip_installer_among_others():
    text = "\n".join([
        "PackageVersion: '9.1'",
        "InstallerType: zip",
        "Installers:",
        "- Architecture: arm64",
        "  InstallerUrl: https://github.com/GyanD/codexffmpeg/releases/download/9.1/arm64.zip",
        "  InstallerSha256: " + "1" * 64,
        "- Architecture: x64",
        "  InstallerUrl: " + URL,
        "  InstallerSha256: '" + SHA.upper() + "'",
        "ManifestType: installer",
    ])
    assert winget_manifest.find_x64_zip_installer(text, "9.1", URL) == SHA


@pytest.mark.parametrize("text, match", [
    ("PackageVersion: 9.2\nInstallerType: zip\nInstallers:\n- Architecture: x64\n  InstallerUrl: " + URL + "\n  InstallerSha256: " + SHA + "\n", "版本"),
    ("PackageVersion: 9.1\nInstallerType: zip\nInstallers:\n- Architecture: x64\n  InstallerUrl: " + URL + "\n  InstallerSha256: abc\n", "SHA-256"),
    ("PackageVersion: 9.1\nInstallerType: zip\nInstallers:\n- Architecture: x86\n  InstallerUrl: " + URL + "\n  InstallerSha256: " + SHA + "\n", "没有"),
    ("PackageVersion: 9.1\nInstallerType: zip\nInstallers:\n- Architecture: x64\n  InstallerUrl: https://example.invalid/x.zip\n  InstallerSha256: " + SHA + "\n", "没有"),
    ("PackageIdentifier: Gyan.FFmpeg\nPackageVersion: 9.1\n", "Installers"),
])
def test_rejects_bad_manifests(text, match):
    with pytest.raises(winget_manifest.ManifestError, match=match):
        winget_manifest.find_x64_zip_installer(text, "9.1", URL)


def test_rejects_conflicting_x64_hashes():
    text = "\n".join([
        "PackageVersion: 9.1", "InstallerType: zip", "Installers:",
        "- Architecture: x64", "  InstallerUrl: " + URL,
        "  InstallerSha256: " + "a" * 64,
        "  InstallerType: zip",
        "- Architecture: x64", "  InstallerUrl: " + URL,
        "  InstallerSha256: " + "b" * 64,
    ])
    with pytest.raises(winget_manifest.ManifestError, match="冲突"):
        winget_manifest.find_x64_zip_installer(text, "9.1", URL)


def test_parses_top_level_keys_after_installers():
    text = "\n".join([
        "Installers:",
        "- Architecture: x64",
        "  InstallerUrl: " + URL,
        "  InstallerSha256: " + SHA,
        "PackageVersion: 9.1",
        "InstallerType: zip",
        "ManifestType: installer",
    ])
    assert winget_manifest.find_x64_zip_installer(text, "9.1", URL) == SHA
