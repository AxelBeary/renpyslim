"""生成 Windows exe 的版本资源文件（PyInstaller 的 `version=` 读的那份文本）。

为什么单独成模块：

- spec 里直接拼这段字符串，生成逻辑就没法单测，写错了要等发版跑完 PyInstaller
  才暴露；
- 版本号的事实源只有 `rtools/__init__.py` 的 `__version__`（pyproject.toml 与它的
  一致性由 tests/test_merge_hardening.py 守着），这里不写第二份。

输出刻意只含 ASCII：PE 版本资源内部是 UTF-16，但 PyInstaller 是用 `eval()`
反序列化这段文本的，中途任何一环按 GBK 读都会把中文静默变成乱码，不值得赌。
"""

from __future__ import annotations

import re
from pathlib import Path

# 版本资源里展示的信息。改这里 = 改 exe 右键属性的内容。
PUBLISHER = "AxelBeary"
PRODUCT = "RenPySlim"
HOMEPAGE = "https://github.com/AxelBeary/renpyslim"
LICENSE_ID = "AGPL-3.0-or-later"
COPYRIGHT = "Copyright (C) 2026 RenPySlim contributors"
DESCRIPTION = "RenPySlim - Ren'Py resource slimming and packaging toolbox"

_VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)


def repo_root() -> Path:
    """仓库根目录（本文件在 scripts/ 下）。"""
    return Path(__file__).resolve().parent.parent


def read_version(root: Path | None = None) -> str:
    """从 rtools/__init__.py 读版本号；读不到就报错，不返回默认值。"""
    src = (root or repo_root()) / "rtools" / "__init__.py"
    match = _VERSION_RE.search(src.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{src} 里找不到 __version__，拒绝产出没有版本号的 exe")
    return match.group(1)


def _version_quad(version: str) -> tuple:
    """'0.19.1' -> (0, 19, 1, 0)；PE 固定要求四段整数。"""
    nums = [int(part) for part in version.split(".") if part.isdigit()]
    if not nums:
        raise ValueError(f"版本号 {version!r} 里没有数字段")
    return tuple((nums + [0, 0, 0, 0])[:4])


def render_version_info(exe_name: str, version: str) -> str:
    """渲染成 PyInstaller 能 eval 的那段 VSVersionInfo 表达式。"""
    quad = _version_quad(version)
    comment = f"Build from {HOMEPAGE} ({LICENSE_ID})"
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={quad},
    prodvers={quad},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404B0',
        [StringStruct('CompanyName', {PUBLISHER!r}),
         StringStruct('FileDescription', {DESCRIPTION!r}),
         StringStruct('FileVersion', {version!r}),
         StringStruct('InternalName', {PRODUCT!r}),
         StringStruct('LegalCopyright', {COPYRIGHT!r}),
         StringStruct('License', {LICENSE_ID!r}),
         StringStruct('OriginalFilename', {exe_name!r}),
         StringStruct('ProductName', {PRODUCT!r}),
         StringStruct('ProductVersion', {version!r}),
         StringStruct('Comments', {comment!r})])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""


def write_version_info(exe_name: str, out_dir: Path | None = None,
                       version: str | None = None) -> Path:
    """把版本资源写到文件，返回路径（供 spec 传给 EXE(version=...))。"""
    text = render_version_info(exe_name, version or read_version())
    text.encode("ascii")  # 非 ASCII 直接炸，别让乱码流到 exe 属性里
    target_dir = Path(out_dir or (repo_root() / "build"))
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"version_info_{Path(exe_name).stem}.txt"
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法：python scripts/version_info.py <exe 名> <输出目录>")
        return 2
    path = write_version_info(argv[0], Path(argv[1]))
    print(path)
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
