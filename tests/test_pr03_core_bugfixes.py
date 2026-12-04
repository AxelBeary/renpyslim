"""PR-03 regression tests: refs non-greedy font tag, rpa handle/bomb guard, procutil cleanup, runtime terminate."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from rtools import procutil, refs, rpa, runtime


def test_refs_in_font_tags_non_greedy_mixed_line(tmp_path: Path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "script.rpy").write_text(
        '"{font=a.ttf}hi{/font}" style f font "a.ttf" "{font=b.ttf}bye{/font}"\n',
        encoding="utf-8",
    )
    idx = refs.RefIndex(str(game))
    tagged, total = idx.refs_in_font_tags("a.ttf")
    assert total == 1
    assert tagged == 0  # mixed line must NOT be counted as tag-only


def test_rpa_archive_closes_handle_and_rejects_bad_offset(tmp_path: Path):
    bad = tmp_path / "corrupt.rpa"
    bad.write_bytes(b"RPA-3.0 00000000ffffffff 00000000\nhello")
    with pytest.raises(rpa.RpaError):
        rpa.RpaArchive(str(bad))
    # Should be immediately removable without handle leak
    bad.unlink()


def test_rpa_archive_rejects_corrupt_zlib_index(tmp_path: Path):
    bad = tmp_path / "bad_zlib.rpa"
    header = b"RPA-3.0 0000000000000022 00000000\n"
    bad.write_bytes(header + b"not-valid-zlib-bytes")
    with pytest.raises(rpa.RpaError):
        rpa.RpaArchive(str(bad))


def test_procutil_clears_own_session_pid_after_exit():
    before = set(procutil._OWN_SESSION_PIDS)
    res = procutil.run_quiet(["python3", "-c", "print('ok')"], capture_output=True, timeout=10)
    assert res.returncode == 0
    assert procutil._OWN_SESSION_PIDS == before


def test_runtime_terminate_calls_kill_children():
    called = []
    with patch.object(procutil, "kill_children", side_effect=lambda: called.append(True)), \
         patch.object(runtime, "clear"), \
         patch("os._exit", side_effect=SystemExit(0)):
        with pytest.raises(SystemExit):
            runtime.terminate()
    assert called == [True]
