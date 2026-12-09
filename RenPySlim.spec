# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec for RenPySlim (Windows / Linux / macOS)."""
import sys
from pathlib import Path

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# 版本资源（exe 右键"属性 → 详细信息"里的产品名/版本/版权）。
# 生成逻辑放在 scripts/version_info.py 里以便单测；SPECPATH 是 PyInstaller
# 注入的 spec 所在目录。只有 Windows 的 PE 有版本资源，其他平台留 None。
sys.path.insert(0, str(Path(SPECPATH).resolve()))  # noqa: F821  (SPECPATH 由 PyInstaller 注入)
from scripts.version_info import write_version_info  # noqa: E402

if IS_WIN:
    version_file_gui = write_version_info("RenPySlim.exe")
    version_file_cli = write_version_info("RenPySlim-cli.exe")
else:
    version_file_gui = version_file_cli = None

hiddenimports = [
    # main.py 在函数体内 `from cli import main as cli_main` 分流无头 CLI，
    # cli.py 再静态 import pipeline/packager。这三项从 v0.17 起就显式列在
    # 这里，防的是静态分析漏掉后 exe 里 import 失败——重构 spec 时别删。
    "cli",
    "rtools.pipeline",
    "rtools.packager",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "py7zr",
    "fontTools.subset",
    "PIL",
]
if IS_WIN:
    hiddenimports.append("pystray._win32")
elif IS_MAC:
    hiddenimports.append("pystray._darwin")

datas = [
    ("web/static", "web/static"),
    # assets 必须随包打进去：main.py::_make_icon_image() 在运行时读
    # <_MEIPASS>/assets/icon.png 当托盘图标，丢了会静默回落到画出来的
    # 占位方块（不报错，只在托盘上一眼看出“这不是小狗图”）。
    ("assets", "assets"),
    ("rtools/vendor", "rtools/vendor"),
]

# 图标按平台分别挑，绝不跨平台复用：
# - Windows 的 EXE.icon 直接进 icon.CopyIcons，只吃 .ico（或 "exe,0" 形式），
#   **不做格式转换**；喂一个 .png 会以晦涩的打包错误炸掉，而不是回退默认图标。
# - macOS 的 BUNDLE.icon 走 PIL，喂 .png 是允许的（会自动转 .icns）。
# - Linux 的 EXE.icon 同样只认 .ico，没有就干脆不传（用默认图标）。
icon_file = None
if IS_WIN:
    if Path("assets/icon.ico").exists():
        icon_file = "assets/icon.ico"
elif IS_MAC:
    for cand in ("assets/icon.icns", "assets/icon_256.png", "assets/icon.png"):
        if Path(cand).exists():
            icon_file = cand
            break
else:
    if Path("assets/icon.ico").exists():
        icon_file = "assets/icon.ico"

a_gui = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz_gui = PYZ(a_gui.pure)

if IS_WIN:
    exe_gui = EXE(
        pyz_gui,
        a_gui.scripts,
        a_gui.binaries,
        a_gui.datas,
        [],
        name="RenPySlim",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        # 故意不用 UPX：PyInstaller + UPX 是杀软误报的经典触发组合，
        # 而且是否压上取决于构建机装没装 upx.exe（GitHub runner 没装），
        # 等于让"本地构建"和"发版构建"产出不同结构的 exe。宁可大一点。
        upx=False,
        console=False,
        icon=icon_file,
        version=version_file_gui,
    )
else:
    exe_gui = EXE(
        pyz_gui,
        a_gui.scripts,
        [],
        exclude_binaries=True,
        name="RenPySlim",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=not IS_MAC,
        icon=icon_file,
    )
    coll_gui = COLLECT(
        exe_gui,
        a_gui.binaries,
        a_gui.datas,
        strip=False,
        upx=False,
        name="RenPySlim",
    )
    if IS_MAC:
        app = BUNDLE(
            coll_gui,
            name="RenPySlim.app",
            icon=icon_file,
            bundle_identifier="io.github.axelbeary.renpyslim",
            info_plist={
                "NSHighResolutionCapable": True,
                "LSUIElement": False,
            },
        )

a_cli = Analysis(
    ["cli.py"],
    pathex=[],
    binaries=[],
    datas=[("rtools/vendor", "rtools/vendor")],
    hiddenimports=["py7zr", "fontTools.subset", "PIL"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz_cli = PYZ(a_cli.pure)
exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    a_cli.binaries,
    a_cli.datas,
    [],
    name="RenPySlim-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # 同 GUI：不用 UPX，避免杀软误报与"本地/CI 产物结构不同"
    console=True,
    icon=icon_file if IS_WIN else None,
    version=version_file_cli,
)
