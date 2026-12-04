"""GUI 入口的参数分流：窗口版 exe 被当命令行用时不许乱来。

回归背景（v0.17.2 实测）：exe 的入口是 main.py，它把 `sys.argv[1]` 直接当
"要打开的工程路径"。于是 `RenPySlim.exe --version` 会把 `--version` 填进路径框、
起本地服务、还打开浏览器标签，而且因为 console=False 什么都打不出来——cli 用户
既拿不到版本号，也退不出来。v0.17.3 起入口先分流：信息开关与子命令走无头 CLI，
未知选项直接报错退出，只有真·路径才进界面。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _run(args, tmp_path, timeout=120):
    """跑 main.py 子进程；HOME 指到临时目录，绝不碰用户真实的 ~/.renpytools。"""
    env = dict(os.environ)
    for key in ("USERPROFILE", "HOME", "RENPYSLIM_HOME"):
        env[key] = str(tmp_path)
    return subprocess.run(
        [sys.executable, str(ROOT / "main.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
        cwd=str(ROOT),
    )


@pytest.mark.parametrize("arg", ["--version", "-V"])
def test_version_flag_prints_version_and_does_not_start_gui(arg, tmp_path):
    r = _run([arg], tmp_path)
    assert r.returncode == 0, r.stderr
    assert "renpyslim" in r.stdout.lower()
    # 关键：没有起服务，也就没有登记端口文件
    assert not (tmp_path / ".renpytools" / "runtime.json").exists()


def test_help_flag_shows_usage_without_starting_gui(tmp_path):
    r = _run(["--help"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert "usage:" in r.stdout.lower()
    assert not (tmp_path / ".renpytools" / "runtime.json").exists()


def test_cli_subcommand_is_routed_to_headless_cli(tmp_path):
    r = _run(["env"], tmp_path)
    assert r.returncode == 0, r.stderr
    # 无头 CLI 的 stdout 契约：纯 JSON
    import json

    data = json.loads(r.stdout)
    assert data["ok"] is True
    assert not (tmp_path / ".renpytools" / "runtime.json").exists()


def test_unknown_option_is_rejected_not_treated_as_path(tmp_path):
    r = _run(["--definitely-not-a-flag"], tmp_path)
    assert r.returncode == 2
    # ASCII 断言是行为契约；中文断言同时验证"管道里是 UTF-8 而不是 \uXXXX 转义"
    # （CI runner 的默认管道编码是 cp1252，曾把这里的中文打成反斜杠转义）
    assert "--definitely-not-a-flag" in r.stderr
    assert "未知选项" in r.stderr
    assert not (tmp_path / ".renpytools" / "runtime.json").exists()


def test_classify_argv_never_treats_dash_as_path():
    sys.path.insert(0, str(ROOT))
    try:
        import main as entry
    finally:
        sys.path.pop(0)

    assert entry._classify_argv([]) == "gui"
    assert entry._classify_argv([r"C:\games\demo"]) == "gui"
    assert entry._classify_argv(["demo.zip"]) == "gui"
    assert entry._classify_argv(["--version"]) == "cli"
    assert entry._classify_argv(["--help"]) == "cli"
    assert entry._classify_argv(["analyze"]) == "cli"
    assert entry._classify_argv(["--oops"]) == "bad"
    assert entry._classify_argv(["-x"]) == "bad"


def test_spec_builds_both_gui_and_cli_exes():
    """打包配方必须同时产出窗口版与控制台版：CLI 只能靠控制台子系统才稳定输出。

    断言按语义而非引号写法匹配：spec 跨平台重构时把单引号统一成双引号，
    旧版硬比 `name='RenPySlim'` 于是把“配方其实没问题”判成失败。
    真正要守的是“两个 exe 都在、GUI 是无控制台的、CLI 是有控制台的”。
    """
    spec = (ROOT / "RenPySlim.spec").read_text(encoding="utf-8")
    assert re.search(r"""name\s*=\s*["']RenPySlim["']""", spec), \
        "窗口版 GUI exe 没有出现在打包配方里"
    assert re.search(r"""name\s*=\s*["']RenPySlim-cli["']""", spec), \
        "控制台版 CLI exe 没有出现在打包配方里"
    assert "console=True" in spec, "CLI exe 必须是控制台子系统，否则终端里看不到输出"
    assert "console=False" in spec, "GUI exe 必须是无控制台的，否则双击会弹黑框"


def test_spec_keeps_runtime_assets_and_lazy_imports():
    """spec 重构不得丢掉运行时资源与惰性导入（2026-12-04 重构实测丢过）。

    两处都只表现为“能打包、能启动，但某功能悄悄降级”，没有异常可看：
    - 丢 `assets`：main.py::_make_icon_image() 读不到 icon.png，托盘图标
      静默回落成画出来的占位方块；
    - 丢 `cli` hiddenimport：main.py 在函数体内 `from cli import main`，
      静态分析看不到，exe 里 `--version` 会 ImportError。
    """
    spec = (ROOT / "RenPySlim.spec").read_text(encoding="utf-8")
    assert '"assets"' in spec or "'assets'" in spec, \
        "spec 的 datas 丢了 assets：托盘图标会静默降级"
    assert '"cli"' in spec or "'cli'" in spec, \
        "spec 的 hiddenimports 丢了 cli：exe 里 --version / 子命令会 ImportError"


def test_release_workflow_uploads_both_exes():
    """发版流水线两个产物都要传，否则用户下载不到能用的 CLI。"""
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "RenPySlim.exe" in workflow
    assert "RenPySlim-cli.exe" in workflow, "release.yml 没有上传控制台版 CLI exe"


@pytest.mark.parametrize("value", [
    "", "not-a-port", "52786.0", "70000", "-1", "0", "65536",
])
def test_pick_port_rejects_invalid_values(value, monkeypatch):
    sys.path.insert(0, str(ROOT))
    try:
        import main as entry
    finally:
        sys.path.pop(0)

    monkeypatch.setenv("RENPYTOOLS_PORT", value)
    monkeypatch.setattr(entry, "_port_free", lambda port: port == entry.DEFAULT_PORT)
    assert entry._pick_port() == entry.DEFAULT_PORT


@pytest.mark.parametrize("value", ["1", "65535"])
def test_pick_port_accepts_valid_boundaries(value, monkeypatch):
    sys.path.insert(0, str(ROOT))
    try:
        import main as entry
    finally:
        sys.path.pop(0)

    monkeypatch.setenv("RENPYTOOLS_PORT", value)
    monkeypatch.setattr(entry, "_port_free", lambda port: True)
    assert entry._pick_port() == int(value)


def test_pick_port_uses_ephemeral_when_default_is_occupied(monkeypatch):
    """保留先探测再关闭、最后由 uvicorn 绑定的既有 TOCTOU 行为。"""
    sys.path.insert(0, str(ROOT))
    try:
        import main as entry
    finally:
        sys.path.pop(0)

    created = []

    class ProbeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.closed = True

        def bind(self, address):
            self.address = address

        def getsockname(self):
            return (entry.HOST, 53123)

    def fake_socket(*args, **kwargs):
        probe = ProbeSocket()
        probe.closed = False
        created.append(probe)
        return probe

    monkeypatch.setenv("RENPYTOOLS_PORT", "70000")
    monkeypatch.setattr(entry, "_port_free", lambda port: False)
    monkeypatch.setattr(entry.socket, "socket", fake_socket)

    assert entry._pick_port() == 53123
    assert len(created) == 1
    assert created[0].address == (entry.HOST, 0)
    assert created[0].closed is True


@pytest.mark.parametrize("port", [-1, 0, 65536, 70000, True, False, "52786", None])
def test_port_alive_rejects_invalid_values_without_probe(port, monkeypatch):
    sys.path.insert(0, str(ROOT))
    try:
        import main as entry
    finally:
        sys.path.pop(0)

    monkeypatch.setattr(
        entry.socket, "socket",
        lambda *args, **kwargs: pytest.fail("非法端口不应创建 socket"),
    )
    assert entry._port_alive(port) is None


@pytest.mark.parametrize("port", [-1, 0, 65536, 70000])
def test_runtime_port_out_of_range_is_ignored(port, tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT))
    try:
        import main as entry
    finally:
        sys.path.pop(0)

    runtime_file = tmp_path / "runtime.json"
    runtime_file.write_text(json.dumps({"port": port}), encoding="utf-8")
    monkeypatch.setattr(entry.runtime, "RUNTIME_FILE", runtime_file)
    monkeypatch.setattr(
        entry.socket, "socket",
        lambda *args, **kwargs: pytest.fail("越界 runtime.json 不应创建 socket"),
    )
    assert entry._running_instance_port() is None

# ---------------------------------------------------------------------------
# 两个入口的"参数错误"退出码故意不同（2026-11-28 实测发现文档没写清）
#
#   main.py（窗口版 exe 的入口）会先做路由，未知选项在**起界面之前**被拦下，
#   退出码 2；cli.py（RenPySlim-cli.exe）走 argparse，未知选项是参数错误，
#   按 CLI 契约输出 ok:false JSON 并退出 1。
#
# 两者都是正确行为，写进 AGENTS.md 时用了"退出码 2"一句话带过，容易被读成
# "两个 exe 都退 2"。这组用例把差异钉死，改哪边都会红，强制同步文档。
# ---------------------------------------------------------------------------

def _run_cli(args, tmp_path, timeout=120):
    """跑 cli.py 子进程（模拟 RenPySlim-cli.exe）；隔离 HOME。"""
    env = dict(os.environ)
    for key in ("USERPROFILE", "HOME", "RENPYSLIM_HOME"):
        env[key] = str(tmp_path)
    return subprocess.run(
        [sys.executable, str(ROOT / "cli.py"), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=timeout)


def test_router_rejects_unknown_option_with_exit_2(tmp_path):
    """窗口版入口（main.py）：未知选项在路由层就被拒，退出码 2。"""
    r = _run(["--definitely-not-a-flag"], tmp_path)
    assert r.returncode == 2
    assert "未知选项" in r.stderr


def test_cli_rejects_unknown_option_with_json_and_exit_1(tmp_path):
    """控制台版入口（cli.py）：参数错误仍守 JSON 契约，退出码 1。

    与上一条的差异是**故意的**：自动化靠 stdout 的 ok 字段判断用法错误，
    退出码只用来区分"路由层拒绝"与"CLI 解析层拒绝"。
    """
    r = _run_cli(["--definitely-not-a-flag"], tmp_path)
    assert r.returncode == 1, f"期望 1，实际 {r.returncode}；stderr={r.stderr}"
    data = json.loads(r.stdout)
    assert data["ok"] is False
    assert data["error"]
    # usage 一并给出，方便调用方提示正确用法
    assert "usage" in data


def test_cli_unknown_subcommand_also_keeps_json_contract(tmp_path):
    """非法子命令走同一条参数错误出口（不是只有未知选项）。"""
    r = _run_cli(["definitely-not-a-command"], tmp_path)
    assert r.returncode == 1
    data = json.loads(r.stdout)
    assert data["ok"] is False
