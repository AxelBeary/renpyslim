"""PR-03 regression tests: refs non-greedy font tag, rpa handle/bomb guard, procutil cleanup, runtime terminate."""
from __future__ import annotations

import sys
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
    """子进程正常退出后，它自己那条 _OWN_SESSION_PIDS 记录必须被清掉。

    用 sys.executable 而不是裸 `python3`：Windows 上 `python3` 指向的是
    Microsoft Store 的占位转发器（存在但非 python 运行时），实测返回
    9009 —— 那条测试于是在一等公民平台上恒红，测的却是“本机没装 python3”
    这件与代码无关的事。
    """
    before = set(procutil._OWN_SESSION_PIDS)
    res = procutil.run_quiet([sys.executable, "-c", "print('ok')"],
                             capture_output=True, timeout=10)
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
