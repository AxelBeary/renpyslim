"""exe 构建元数据的回归闸：版本资源、UPX 开关、发版校验和。

这些字段不影响任何运行时行为，写错了也不会让功能测试变红，但它们决定了
用户下载后看到什么：文件属性是不是空的、杀软会不会误报、下到的是不是
这次构建的产物。所以在这里钉死。
"""

from pathlib import Path

import pytest

from rtools import __version__
from scripts.version_info import (
    COPYRIGHT,
    LICENSE_ID,
    PRODUCT,
    PUBLISHER,
    read_version,
    render_version_info,
    write_version_info,
)

ROOT = Path(__file__).resolve().parent.parent


def test_read_version_follows_runtime_version():
    """版本资源里的版本号必须等于代码里的 __version__（不写第二份）。"""
    assert read_version() == __version__


def test_version_resource_is_pure_ascii():
    """PyInstaller 用 eval() 反序列化这段文本；任何一层按 GBK 读都会静默乱码。

    所以生成器刻意只产 ASCII —— 这条断言就是那条约定的守门人。
    """
    render_version_info("RenPySlim.exe", __version__).encode("ascii")


def test_version_resource_fields():
    text = render_version_info("RenPySlim.exe", "1.2.3")
    assert "filevers=(1, 2, 3, 0)" in text
    assert "'CompanyName', '{}'".format(PUBLISHER) in text
    assert "'ProductName', '{}'".format(PRODUCT) in text
    assert "'FileVersion', '1.2.3'" in text
    assert "'ProductVersion', '1.2.3'" in text
    assert "'OriginalFilename', 'RenPySlim.exe'" in text
    assert "'License', '{}'".format(LICENSE_ID) in text
    assert COPYRIGHT in text


def test_version_quad_pads_missing_segments():
    """'2.0' 这种两段版本号也要补成 PE 要求的四段整数。"""
    assert "filevers=(2, 0, 0, 0)" in render_version_info("RenPySlim.exe", "2.0")


def test_version_resource_rejects_version_without_digits():
    with pytest.raises(ValueError):
        render_version_info("RenPySlim.exe", "dev")


def test_write_version_info_names_file_after_exe(tmp_path):
    path = write_version_info("RenPySlim-cli.exe", tmp_path, version="0.19.1")
    assert path.name == "version_info_RenPySlim-cli.txt"
    assert "'OriginalFilename', 'RenPySlim-cli.exe'" in path.read_text(encoding="utf-8")


def test_spec_attaches_version_and_disables_upx():
    spec = (ROOT / "RenPySlim.spec").read_text(encoding="utf-8")
    # UPX：PyInstaller + UPX 是杀软误报的经典组合，且"构建机装没装 upx"
    # 会让本地产物与发版产物结构不同，必须显式关掉。
    assert "upx=True" not in spec
    assert "version=version_file_gui" in spec
    assert "version=version_file_cli" in spec


def test_release_workflow_publishes_checksums():
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "SHA256SUMS.txt" in wf
    # 校验和必须和 exe 挂在同一个 Release 下，否则用户无从对照
    assets = wf.split("$assets = @(", 1)[1].split(")", 1)[0]
    assert "dist\\SHA256SUMS.txt" in assets
