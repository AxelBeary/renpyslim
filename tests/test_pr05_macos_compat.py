"""PR-05 tests: macOS .app bundle detection, signature check, -psn_ stripping, osascript picker."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import main as main_mod
from rtools import macos_bundle
from web import app as web_app


def test_macos_app_bundle_detection_and_signature(tmp_path: Path):
    app = tmp_path / "MyVN.app"
    game = app / "Contents" / "Resources" / "autorun" / "game"
    game.mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_text("<plist/>", encoding="utf-8")
    (app / "Contents" / "_CodeSignature").mkdir()

    assert macos_bundle.is_macos_app(app) is True
    assert macos_bundle.locate_app_game_dir(app) == game
    assert macos_bundle.has_code_signature(app) is True

    cmds = macos_bundle.macos_repair_commands("MyVN.app")
    assert any("xattr -cr" in c for c in cmds)
    assert any("codesign --force --deep --sign -" in c for c in cmds)


def test_strip_macos_psn_arg():
    assert main_mod._strip_macos_psn(["-psn_0_12345"]) == []
    assert main_mod._strip_macos_psn(["-psn_0_999", "--version"]) == ["--version"]


def test_darwin_browse_uses_osascript(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    fake = subprocess.CompletedProcess(["osascript"], 0, stdout="/Users/test/Game\n", stderr="")
    with patch.object(subprocess, "run", return_value=fake) as mrun:
        res = web_app._browse_open_dialog("dir")
    assert res == "/Users/test/Game"
    assert mrun.call_args[0][0][0] == "osascript"
