"""2026-12-29 安全、I/O 与性能全面审计回归测试（Wave 1 / 2A / 2B）。"""
from __future__ import annotations

import io
import json
import os
import pickle
import struct
import subprocess
import sys
import tarfile
import time
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from rtools import (
    analysis,
    archives,
    backup,
    charset,
    cleanup,
    config,
    depinstall,
    lintfix,
    models,
    openpgp,
    pipeline,
    procutil,
    refs,
    rpa,
    scanner,
    updater,
)
import main as root_main
from web import app as webapp


# ===========================================================================
# Wave 1: 安全与显性 Bug 回归
# ===========================================================================


def test_run_quiet_strips_renpyslim_token_from_child_env(monkeypatch):
    """子进程不应继承 RENPYSLIM_TOKEN（无论是否显式传 env）。"""
    monkeypatch.setenv("RENPYSLIM_TOKEN", "super-secret-session-token")
    code = "import os, sys; sys.stdout.write(os.environ.get('RENPYSLIM_TOKEN', 'ABSENT'))"
    r1 = procutil.run_quiet([sys.executable, "-c", code], capture_output=True, text=True)
    assert r1.returncode == 0
    assert r1.stdout == "ABSENT"

    custom_env = dict(os.environ)
    custom_env["RENPYSLIM_TOKEN"] = "explicit-leak-token"
    r2 = procutil.run_quiet(
        [sys.executable, "-c", code], env=custom_env, capture_output=True, text=True,
    )
    assert r2.returncode == 0
    assert r2.stdout == "ABSENT"


def test_member_output_path_rejects_drive_prefix_and_windows_ads(monkeypatch, tmp_path):
    """跨平台拦截驱动器号前缀（C:foo），Windows 上拦截 NTFS ADS 冒号。"""
    dest = os.path.realpath(str(tmp_path))
    assert archives._member_output_path(dest, "C:evil.txt") is None
    assert archives._member_output_path(dest, "D:/evil.txt") is None
    assert archives._member_output_path(dest, "sub/normal.txt") is not None

    monkeypatch.setattr(archives.os, "name", "nt")
    assert archives._member_output_path(dest, "safe.txt:hidden_stream") is None


def test_zip_extract_enforces_streamed_byte_limit(monkeypatch, tmp_path):
    """ZIP 实际解压流超过 MAX_EXTRACT_BYTES 必须被拦截（防解压炸弹）。"""
    zpath = tmp_path / "bomb.zip"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("game/big.txt", b"A" * 4096)

    monkeypatch.setattr(archives, "MAX_EXTRACT_BYTES", 1024)
    out = tmp_path / "out"
    with pytest.raises(archives.ArchiveError, match="总体积超过安全上限"):
        archives.extract_archive(str(zpath), str(out))


def test_tar_extract_enforces_streamed_byte_limit(monkeypatch, tmp_path):
    """TAR 实际解压流超过 MAX_EXTRACT_BYTES 必须被拦截。"""
    tpath = tmp_path / "bomb.tar.gz"
    payload = b"B" * 4096
    with tarfile.open(tpath, "w:gz") as tf:
        ti = tarfile.TarInfo("game/big.bin")
        ti.size = len(payload)
        tf.addfile(ti, io.BytesIO(payload))

    monkeypatch.setattr(archives, "MAX_EXTRACT_BYTES", 1024)
    out = tmp_path / "out"
    with pytest.raises(archives.ArchiveError, match="总体积超过安全上限"):
        archives.extract_archive(str(tpath), str(out))


def test_tar_hardlink_in_bz2_restored_from_disk_without_reseek(monkeypatch, tmp_path):
    """tar.bz2 内的硬链接应直接从已落盘文件复制，不得调用 tf.getmember 回溯流。"""
    tpath = tmp_path / "links.tar.bz2"
    payload = b"hello-renpy-hardlink-data"
    with tarfile.open(tpath, "w:bz2") as tf:
        ti = tarfile.TarInfo("game/orig.txt")
        ti.size = len(payload)
        tf.addfile(ti, io.BytesIO(payload))

        hl = tarfile.TarInfo("game/alias.txt")
        hl.type = tarfile.LNKTYPE
        hl.linkname = "game/orig.txt"
        tf.addfile(hl)

    def _forbid_getmember(self, name):
        raise AssertionError(f"should not re-scan tar stream via getmember({name!r})")

    monkeypatch.setattr(tarfile.TarFile, "getmember", _forbid_getmember)
    out = tmp_path / "out"
    archives.extract_archive(str(tpath), str(out))
    assert (out / "game" / "orig.txt").read_bytes() == payload
    assert (out / "game" / "alias.txt").read_bytes() == payload


def test_rar_7z_precheck_fails_closed_and_rejects_hardlink(monkeypatch, tmp_path):
    """RAR 预检命令失败必须拒绝解压（fail-closed）；含 Hard Link = 必须拒绝。"""
    rar_file = tmp_path / "sample.rar"
    rar_file.write_bytes(b"Rar!\x1a\x07\x00dummy")
    monkeypatch.setattr(archives, "find_7zip", lambda: "/usr/bin/7z")

    calls = []

    def _fake_fail(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(returncode=2, stdout=b"", stderr=b"corrupt header")

    monkeypatch.setattr(archives, "run_quiet", _fake_fail)
    with pytest.raises(archives.ArchiveError, match="预检失败|无法读取"):
        archives.extract_archive(str(rar_file), str(tmp_path / "out1"))
    assert len(calls) == 1  # 未调用 7z x

    def _fake_hardlink(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout=b"Path = game/evil.txt\nSize = 10\nHard Link = /etc/passwd\n\n",
            stderr=b"",
        )

    monkeypatch.setattr(archives, "run_quiet", _fake_hardlink)
    with pytest.raises(archives.ArchiveError, match="符号链接|硬链接"):
        archives.extract_archive(str(rar_file), str(tmp_path / "out2"))


def test_rpa_safe_unpickler_blocks_bytes_int_oom_and_bad_prefix(tmp_path):
    """_SafeUnpickler 拦截 bytes(10**9) OOM 炸弹；_read_index 拦截非 bytes prefix。"""
    evil_pkl = b"cbuiltins\nbytes\n(I1000000000\ntR."
    with pytest.raises(rpa.RpaError, match="bytes\\(int\\)"):
        rpa._loads_safe(evil_pkl)

    bad_rpa = tmp_path / "bad_prefix.rpa"
    payload = b"hello"
    header_placeholder = b"RPA-3.0 " + b"0" * 16 + b" 00000000\n"
    idx_offset = len(header_placeholder) + len(payload)
    bad_index = {"game/a.txt": [(len(header_placeholder), len(payload), 12345)]}
    idx_bytes = zlib.compress(pickle.dumps(bad_index, protocol=2))
    header = f"RPA-3.0 {idx_offset:016x} 00000000\n".encode("ascii")
    bad_rpa.write_bytes(header + payload + idx_bytes)

    with pytest.raises(rpa.RpaError, match="前缀类型"):
        rpa.RpaArchive(str(bad_rpa))


def test_rpyc_read_bounded_rejects_zlib_bomb(monkeypatch, tmp_path):
    """超过 _MAX_RPYC_BYTES 的 .rpyc zlib 炸弹应安全返回空串而不 OOM。"""
    rpyc_path = tmp_path / "bomb.rpyc"
    big_compressed = zlib.compress(b"x" * 200_000)
    header = (
        b"RENPY RPC2"
        + struct.pack("<III", 1, 34, len(big_compressed))
        + struct.pack("<III", 0, 0, 0)
    )
    rpyc_path.write_bytes(header + big_compressed)

    monkeypatch.setattr(charset, "_MAX_RPYC_BYTES", 8192)
    assert charset.read_rpyc_text(rpyc_path) == ""


def test_openpgp_rejects_rsa_encrypt_only_and_unknown_critical_subpacket():
    """OpenPGP 拒绝 RSA Encrypt-Only (algo 2) 与未知 critical 子包。"""
    assert 2 not in openpgp._RSA_ALGOS
    sig_algo2 = bytes([4, 0x01, 2, 8, 0, 0, 0, 0, 0, 0, 0, 1, 1])
    with pytest.raises(openpgp.OpenPGPError, match="RSA"):
        openpgp._parse_signature(sig_algo2, "0" * 40)

    subpkt = bytes([2, 0x80 | 99, 0x00])
    sig_crit = (
        bytes([4, 0x01, 1, 8])
        + len(subpkt).to_bytes(2, "big")
        + subpkt
        + (0).to_bytes(2, "big")
        + bytes([0, 0])
        + bytes([0, 1, 1])
    )
    with pytest.raises(openpgp.OpenPGPError, match="关键子包"):
        openpgp._parse_signature(sig_crit, "0" * 40)


def test_defender_scan_does_not_confuse_threat_path_0x800_with_hresult(monkeypatch, tmp_path):
    """病毒路径/提示中含 0x800 不应被误判为 Defender 不可用，必须返回 False。"""
    fake_exe = tmp_path / "0x800" / "evil.exe"
    fake_exe.parent.mkdir()
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr(depinstall, "_find_defender_cli", lambda: "MpCmdRun.exe")

    monkeypatch.setattr(
        depinstall.procutil,
        "run_quiet",
        lambda cmd, **kw: SimpleNamespace(
            returncode=2,
            stdout=f"Threat Trojan:Win32/Test detected in {fake_exe}",
            stderr="",
        ),
    )
    assert depinstall._defender_scan(fake_exe) is False

    monkeypatch.setattr(
        depinstall.procutil,
        "run_quiet",
        lambda cmd, **kw: SimpleNamespace(
            returncode=2,
            stdout="CmdTool: Failed with hr = 0x80004005.",
            stderr="",
        ),
    )
    assert depinstall._defender_scan(fake_exe) is None


def test_updater_rejects_path_traversal_in_html_url(monkeypatch):
    """GitHub release html_url 含 /.. 路径穿越时应回退到 RELEASE_PAGE。"""
    payload = json.dumps({
        "tag_name": "v9.9.9",
        "html_url": f"https://github.com/{updater.REPO}/../../evil/repo/releases",
    }).encode("utf-8")

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda req, timeout=6.0: _Resp(payload))
    info = updater.check_update()
    assert info is not None
    assert info["url"] == updater.RELEASE_PAGE


def test_backup_make_working_copy_rejects_same_directory(tmp_path):
    """dest_root == project_dir 必须直接抛出 BackupError 防止自包含死循环。"""
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "game").mkdir()
    with pytest.raises(backup.BackupError, match="不能放在输入工程内部"):
        backup.make_working_copy(str(proj), str(proj))


def test_main_routes_rpa_subcommand_to_cli():
    """main._classify_argv 应将 rpa 子命令路由到 CLI。"""
    assert root_main._classify_argv(["rpa", "inspect", "a.rpa"]) == "cli"


def test_web_api_history_scrubs_all_paths_when_unauthenticated(monkeypatch):
    """未携带 token 访问 /api/history 时，summary 中所有路径字段必须被脱敏。"""
    from fastapi.testclient import TestClient

    monkeypatch.setenv("RENPYSLIM_TOKEN", "test-session-secret")
    fake_jobs = [{
        "id": "job-1",
        "kind": "optimize",
        "status": "done",
        "summary": {
            "input_path": "/secret/user/game",
            "output": "/secret/user/out",
            "archive_output": "/secret/user/out.zip",
            "working_dir": "/secret/user/work",
            "destination": "/secret/user/dest",
            "changelog": "/secret/user/changelog.json",
            "charlist": "/secret/user/chars.txt",
            "saved_bytes": 1234,
        },
    }]
    monkeypatch.setattr(
        webapp.jobstore, "list_jobs",
        lambda limit=50: [json.loads(json.dumps(j)) for j in fake_jobs],
    )
    client = TestClient(webapp.app, base_url="http://127.0.0.1")

    r_unauth = client.get("/api/history")
    assert r_unauth.status_code == 200
    summary = r_unauth.json()["jobs"][0]["summary"]
    for key in (
        "input_path", "output", "archive_output", "working_dir",
        "destination", "changelog", "charlist",
    ):
        assert key not in summary
    assert summary["saved_bytes"] == 1234

    # 携带正确 token 仍能拿到完整路径
    r_auth = client.get("/api/history", headers={"X-RenPySlim-Token": "test-session-secret"})
    assert r_auth.status_code == 200
    assert r_auth.json()["jobs"][0]["summary"]["output"] == "/secret/user/out"

    # 校验 SlimApkReq 支持 no_font_subset
    req = webapp.SlimApkReq(path="/tmp/a.apk", no_font_subset=True)
    assert req.no_font_subset is True


def test_macos_open_in_desktop_reveals_app_bundle_instead_of_launching(monkeypatch, tmp_path):
    """macOS 上对 .app 目录调用 _open_in_desktop 必须走 open -R 而非直接启动。"""
    app_dir = tmp_path / "Game.app"
    app_dir.mkdir()
    launched = []
    monkeypatch.setattr(webapp.sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: launched.append(cmd))
    webapp._open_in_desktop(app_dir, select=False)
    assert launched == [["open", "-R", str(app_dir)]]


# ===========================================================================
# Wave 2A: 零重复解压、单遍读写与避免二次编码
# ===========================================================================


def test_rpa_preview_binary_zero_read_and_writer_single_pass_dedup(monkeypatch, tmp_path):
    """二进制条目预览不读取数据；RpaWriter 对唯一大小文件单遍读且重复文件仍去重。"""
    src_a = tmp_path / "a.bin"
    src_b = tmp_path / "b.bin"
    src_c = tmp_path / "c.bin"
    src_a.write_bytes(b"unique-content-1234567")
    src_b.write_bytes(b"duplicate-bytes!")
    src_c.write_bytes(b"duplicate-bytes!")

    archive_path = tmp_path / "test.rpa"
    open_counts: dict[str, int] = {}
    orig_open = open

    def _counting_open(file, mode="r", *args, **kwargs):
        s = str(file)
        if s == str(src_a) and "r" in mode:
            open_counts[s] = open_counts.get(s, 0) + 1
        return orig_open(file, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", _counting_open)
    w = rpa.RpaWriter(str(archive_path))
    try:
        w.add_file("data/a.bin", str(src_a))
        w.add_file("data/b.bin", str(src_b))
        w.add_file("data/c.bin", str(src_c))
        saved_bytes = w.dedup_saved_bytes
    finally:
        w.close()
    monkeypatch.undo()

    # 唯一大小文件只打开读一遍
    assert open_counts.get(str(src_a), 0) == 1
    # 相同内容的 b.bin / c.bin 依然被去重共享偏移
    assert saved_bytes == len(b"duplicate-bytes!")

    # 二进制条目预览不应调用 RpaArchive.read()
    def _forbid_read(self, name):
        raise AssertionError(f"binary preview should not read entry {name!r}")

    monkeypatch.setattr(rpa.RpaArchive, "read", _forbid_read)
    prev = rpa.preview_archive_entry(str(archive_path), "data/a.bin")
    assert prev["kind"] == "binary"
    assert prev["size"] == len(b"unique-content-1234567")


def test_analyze_dist_scans_rpa_zero_disk_and_detects_rpyc(monkeypatch, tmp_path):
    """成品模式只读分析走零落盘 scan_rpa_metadata，并能识别包内 .rpyc。"""
    dist = tmp_path / "dist_game"
    game_dir = dist / "game"
    game_dir.mkdir(parents=True)

    png_path = tmp_path / "bg.png"
    Image.new("RGB", (64, 48), (12, 34, 56)).save(png_path)
    rpyc_path = tmp_path / "script.rpyc"
    rpyc_path.write_bytes(b"RENPY RPC2" + b"\x00" * 24)

    rpa_path = game_dir / "archive.rpa"
    w = rpa.RpaWriter(str(rpa_path))
    try:
        w.add_file("images/bg.png", str(png_path))
        w.add_file("script.rpyc", str(rpyc_path))
    finally:
        w.close()

    def _forbid_extract(*args, **kwargs):
        raise AssertionError("read-only _analyze_dist should not call scan_rpa_assets")

    monkeypatch.setattr(scanner, "scan_rpa_assets", _forbid_extract)
    p = models.Progress()
    report = analysis._analyze_dist(dist, p, extract_scripts=False)
    assert any(
        e.asset.rel == "images/bg.png"
        and e.asset.width == 64
        and e.asset.height == 48
        for e in report.entries
    )
    assert not any("既没找到 .rpy" in w for w in report.warnings)


def test_run_dist_smart_archive_skips_backup_copy_and_downscale_no_double_encode(monkeypatch, tmp_path):
    """压缩包输入不重复备份拷贝；缩分辨率完成后不再二次调用 optimize_image。"""
    src_dir = tmp_path / "raw_dist"
    (src_dir / "game" / "images").mkdir(parents=True)
    big_png = src_dir / "game" / "images" / "cg.png"
    img = Image.new("RGB", (1600, 900), (100, 120, 140))
    px = img.load()
    for y in range(0, 900, 4):
        for x in range(0, 1600, 4):
            px[x, y] = ((x * 7) % 255, (y * 5) % 255, ((x + y) * 3) % 255)
    img.save(big_png)
    (src_dir / "game" / "script.rpyc").write_bytes(b"RENPY RPC2" + b"\x00" * 24)

    zip_in = tmp_path / "game_dist.zip"
    with zipfile.ZipFile(zip_in, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in src_dir.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(src_dir))

    monkeypatch.setattr(
        backup, "make_working_copy",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not copy extracted archive again")),
    )
    monkeypatch.setattr(
        backup, "make_backup_zip",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not backup extracted archive")),
    )

    opt_calls = []
    orig_opt = pipeline.optimize_image

    def _spy_opt(*args, **kwargs):
        opt_calls.append(args)
        return orig_opt(*args, **kwargs)

    monkeypatch.setattr(pipeline, "optimize_image", _spy_opt)

    opts = config.OptimizeOptions(
        preset="balanced",
        do_images=True,
        do_audio=False,
        do_fonts=False,
        do_videos=False,
        max_image_dim=800,
        use_cache=False,
    )
    work_root = tmp_path / "work"
    out_dir = tmp_path / "out"
    res = pipeline.run_dist_smart(str(zip_in), opts, str(work_root), str(out_dir), models.Progress())
    assert Path(res["archive_output"]).is_file()
    assert opt_calls == []


# ===========================================================================
# Wave 2B: O(N^2) 算法消除与调度器回归
# ===========================================================================


def test_refindex_rewrite_single_pass_no_chain_corruption_and_fast(tmp_path):
    """RefIndex.rewrite 单遍最长优先替换：不会发生 a->b->c 链式串改，且千级映射毫秒级完成。"""
    game_dir = tmp_path / "game"
    game_dir.mkdir()
    rpy = game_dir / "script.rpy"
    lines = ['image a = "images/a.png"', 'image b = "images/b.png"', 'image ab = "images/ab.png"']
    for i in range(500):
        lines.append(f'image k{i} = "images/item_{i}.png"')
    rpy.write_text("\n".join(lines) + "\n", encoding="utf-8")

    idx = refs.RefIndex(str(game_dir))
    rename_map = {
        "images/a.png": "images/b.png",
        "images/b.png": "images/c.png",
        "images/ab.png": "images/ab.webp",
    }
    for i in range(1500):
        rename_map[f"images/item_{i}.png"] = f"images/item_{i}.webp"

    t0 = time.monotonic()
    records = idx.rewrite(rename_map)
    elapsed = time.monotonic() - t0

    assert len(records) == 1
    assert elapsed < 3.0
    text = rpy.read_text(encoding="utf-8")
    # 单遍替换：a.png -> b.png（不能再被二轮改写成 c.png），b.png -> c.png
    assert 'image a = "images/b.png"' in text
    assert 'image b = "images/c.png"' in text
    assert 'image ab = "images/ab.webp"' in text
    assert 'image k499 = "images/item_499.webp"' in text
    # 内存缓存同步更新
    assert idx.find("images/ab.webp")
    assert not idx.find("images/ab.png")


def test_lintfix_plan_repairs_combined_regex_longest_first(tmp_path):
    """lintfix.plan_repairs 合并正则按最长优先精确匹配。"""
    issues = [
        lintfix.LintIssue(
            file="game/s.rpy", line=1, message='bg/room.png missing',
            raw='game/s.rpy:1 bg/room.png missing',
        ),
        lintfix.LintIssue(
            file="game/s.rpy", line=2, message='bg/room_night.png missing',
            raw='game/s.rpy:2 bg/room_night.png missing',
        ),
    ]
    rename_map = {
        "bg/room.png": "bg/room.webp",
        "bg/room_night.png": "bg/room_night.webp",
    }
    for i in range(1000):
        rename_map[f"bg/extra_{i}.png"] = f"bg/extra_{i}.webp"

    repairs = lintfix.plan_repairs(issues, rename_map)
    assert len(repairs) == 2
    by_old = {r.old: r.new for r in repairs}
    assert by_old == {
        "bg/room.png": "bg/room.webp",
        "bg/room_night.png": "bg/room_night.webp",
    }


def test_cleanup_find_duplicates_head_prefilter_and_exact_md5(tmp_path):
    """find_duplicates 使用 4KB 头部预筛 + 流式 MD5：相同大小不同头部不误报，完全一致准确分组。"""
    game = tmp_path / "game"
    game.mkdir()
    f1 = game / "a.bin"
    f2 = game / "b.bin"
    f3 = game / "c.bin"
    same_body = b"X" * 8192
    f1.write_bytes(b"HEAD1" + same_body)
    f2.write_bytes(b"HEAD1" + same_body)
    f3.write_bytes(b"HEAD2" + same_body)

    assets = [
        models.AssetInfo(path=str(f), rel=f"game/{f.name}", kind=models.AssetKind.OTHER, size=f.stat().st_size)
        for f in (f1, f2, f3)
    ]
    groups = cleanup.find_duplicates(assets)
    assert len(groups) == 1
    assert set(groups[0]["files"]) == {"game/a.bin", "game/b.bin"}


def test_run_jobs_simplequeue_completes_and_handles_cancel():
    """_run_jobs 的 SimpleQueue 调度器能正确完成批量任务并响应取消。"""
    p = models.Progress()
    jobs = [(f"j{i}", lambda i=i: {"saved": i * 2}) for i in range(200)]
    res = pipeline._run_jobs(p, "test", jobs, workers_override=4)
    assert sorted(r["saved"] for r in res) == [i * 2 for i in range(200)]

    started = []
    cancel_flag = False

    def _slow_job(i):
        started.append(i)
        time.sleep(0.05)
        return {"saved": i}

    def _cancel():
        nonlocal cancel_flag
        if len(started) >= 2:
            cancel_flag = True
        return cancel_flag

    with pytest.raises(pipeline.PipelineCancelled) as ei:
        pipeline._run_jobs(
            p, "test",
            [(f"s{i}", lambda i=i: _slow_job(i)) for i in range(40)],
            cancel=_cancel,
            workers_override=2,
        )
    assert len(ei.value.partial_results) < 40
