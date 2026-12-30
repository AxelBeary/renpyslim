"""外部工具发现：PATH → Windows 注册表 → 常见安装位。

为什么单独成一个模块（2026-12-10 用户报告“装了 7-Zip 却报未找到”）：
原先每个模块各自写一份“shutil.which + 写死 C:\\Program Files\\...”：
7-Zip 在 `rtools/archives.py`、ffmpeg 在 `audio_optimizer.py`、
ffprobe 在 `scanner.py`、java/keytool 在 `apk.py`、体检在 `packager.py`。
只要用户把工具装到别的盘（本例：`D:\\小厂\\7-Zip`），五处全部误报“未找到”。
更糟的是各处顺序不同，修一处不算修好。这里把“找一个可执行文件”收成一条
口径：新增工具只写一份候选规则，不再复制粘贴。

只读：注册表只用 OpenKey / QueryValueEx，绝不写；探测失败一律静默返回 None，
本机环境探测不该让主流程崩。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Iterable, Optional, Sequence


def _is_windows() -> bool:
    """单独一个函数：测试可以在 POSIX 上把它拨成 True 去验证 Windows 规则。"""
    return os.name == "nt"


def _exe_name(stem: str) -> str:
    return stem + ".exe" if _is_windows() else stem


# ---------------------------------------------------------------- 受管工具目录

def data_home() -> Path:
    """本工具的数据目录：RENPYSLIM_HOME（测试/便携隔离用）或 ~/.renpyslim。"""
    env = os.environ.get("RENPYSLIM_HOME", "").strip()
    return Path(env) if env else Path.home() / ".renpyslim"


def managed_tools_dir() -> Path:
    """本工具自己下载的依赖统一放这里：不写 PATH、不写注册表，删掉即还原。"""
    return data_home() / "tools"


def managed_ffmpeg_dir() -> Path:
    """一键安装的 FFmpeg 目录（ffmpeg.exe / ffprobe.exe 直接放在这一层）。"""
    return managed_tools_dir() / "ffmpeg"


def managed_sdk_root() -> Path:
    """一键安装的 Ren'Py SDK 根目录（其下每个子目录是一套 SDK）。"""
    return managed_tools_dir() / "sdk"


def _first_file(candidates: Iterable[Path]) -> Optional[str]:
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def _unique_dirs(items: Iterable[str]) -> list[str]:
    """去重且保住先后顺序（Windows 路径大小写不敏感）。"""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


# ---------------------------------------------------------------- 注册表

def registry_dirs(subkey: str,
                  value_names: Sequence[str] = ("Path64", "Path")) -> list[str]:
    """读 `HKCU/HKLM\\SOFTWARE\\<subkey>` 里记录的安装目录。

    7-Zip 的安装器（含自定义安装路径）总是把 `Path64` / `Path` 写在这里，
    这是它“装到哪都找得到”的官方线索，比写死 C:\\Program Files 可靠。

    32/64 两个注册表视图都看：32 位安装器落在 WOW6432Node，只看默认视图会漏。
    键不存在、值缺失、目录已删都只是少一条候选，不抛错。
    """
    if not _is_windows():
        return []
    import winreg

    found: list[str] = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, "SOFTWARE\\" + subkey, 0,
                                    winreg.KEY_READ | view) as key:
                    for name in value_names:
                        try:
                            value, _ = winreg.QueryValueEx(key, name)
                        except OSError:
                            continue
                        text = str(value).strip().rstrip("\\/")
                        if text:
                            found.append(text)
            except OSError:
                continue
    return _unique_dirs(d for d in found if Path(d).is_dir())


def app_path(exe_name: str) -> Optional[str]:
    """Windows 的 App Paths 登记：按名字给出某个可执行文件的绝对路径。

    返回的是**那个文件**（例：`7zFM.exe`），不是安装目录——调用方要的是
    父目录当线索，真正的命令行程序（`7z.exe`）通常就在同一层。
    """
    if not _is_windows():
        return None
    import winreg

    subkey = ("SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\"
              + exe_name)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, subkey, 0,
                                    winreg.KEY_READ | view) as key:
                    value, _ = winreg.QueryValueEx(key, "")   # 默认值即完整路径
            except OSError:
                continue
            if value and Path(str(value).strip().strip('"')).is_file():
                return str(value).strip().strip('"')
    return None


# ---------------------------------------------------------------- 通用查找

_ORIG_SHUTIL_WHICH = shutil.which


def _which_safe(name: str) -> Optional[str]:
    """在 PATH 中查找可执行文件，拒绝 Windows 默认搜索当前目录（CWD 劫持）。

    测试中若对 shutil.which 做了 monkeypatch，直接沿用之以保持测试兼容。
    """
    if shutil.which is not _ORIG_SHUTIL_WHICH:
        return shutil.which(name)
    raw_path = os.environ.get("PATH", "")
    dirs = [d for d in raw_path.split(os.pathsep)
            if d and d.strip() not in (".", "./", ".\\")]
    if not dirs:
        return None
    if os.name == "nt":
        # Windows 上 shutil.which 在未设 NoDefaultCurrentDirectoryInExePath 时
        # 仍会隐式前置 CWD，因此手工按清洗后的 PATH + PATHEXT 逐目录查找。
        pathext = [e.strip() for e in
                   os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";")
                   if e.strip()]
        has_ext = bool(Path(name).suffix)
        cands = [name] if has_ext else [name + ext for ext in pathext]
        for d in dirs:
            dp = Path(d)
            for cand in cands:
                fp = dp / cand
                try:
                    if fp.is_file():
                        return str(fp)
                except OSError:
                    continue
        return None
    return shutil.which(name, path=os.pathsep.join(dirs))


def find_exe(names: Sequence[str], *,
             app_path_entries: Sequence[str] = (),
             registry_subkeys: Sequence[str] = (),
             windows_dirs: Sequence[object] = (),
             unix_dirs: Sequence[object] = ()) -> Optional[str]:
    """按统一顺序找一个可执行文件，找不到返回 None。

    顺序：PATH（which）→ App Paths → 注册表记录的安装目录 → 常见安装目录。
    `names` 是候选名（如 7-Zip 的 7zz / 7zzs / 7z），第一个是标准名。
    """
    for name in names:
        hit = _which_safe(name)
        if hit:
            return hit

    if _is_windows():
        exes = [n if n.lower().endswith(".exe") else n + ".exe" for n in names]
        for entry in app_path_entries:
            # App Paths 登记的是某个具体文件（7-Zip 登记的是图形版 7zFM.exe），
            # 拿它的父目录再按名字找命令行版，不能直接把 GUI 版当解包器用。
            hit = app_path(entry)
            if not hit:
                continue
            found = _first_file(Path(hit).parent / exe for exe in exes)
            if found:
                return found
        dirs: list[str] = []
        for subkey in registry_subkeys:
            dirs.extend(registry_dirs(subkey))
        dirs.extend(str(d) for d in windows_dirs)
        return _first_file(Path(d) / exe for d in _unique_dirs(dirs) for exe in exes)

    dirs = [str(d) for d in unix_dirs]
    return _first_file(Path(d) / name for d in _unique_dirs(dirs) for name in names)


def _bundled_bin_dirs() -> list[Path]:
    """随程序携带的 bin 目录（PyInstaller 打包后 / 源码目录），ffmpeg 常放这。"""
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).parent / "bin")
    dirs.append(Path(__file__).resolve().parent.parent / "bin")
    return dirs


# ---------------------------------------------------------------- 各工具

def find_7zip() -> Optional[str]:
    """找本机 7-Zip（用于解 RAR），兼容 Linux/macOS 的 7zz 与 Windows 7z。"""
    return find_exe(
        ("7zz", "7zzs", "7z"),
        registry_subkeys=("7-Zip",),
        app_path_entries=("7zFM.exe",),
        windows_dirs=(
            Path(r"C:\Program Files\7-Zip"),
            Path(r"C:\Program Files (x86)\7-Zip"),
        ),
        unix_dirs=("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"),
    )


def _winget_links() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    return [Path(local) / "Microsoft" / "WinGet" / "Links"] if local else []


def find_ffmpeg() -> Optional[str]:
    """找 ffmpeg：PATH → App Paths → 随程序携带的 bin → 受管目录 → 常见安装位。"""
    bundled = _bundled_bin_dirs()
    managed = managed_ffmpeg_dir()
    return find_exe(
        ("ffmpeg",),
        app_path_entries=("ffmpeg.exe",),
        windows_dirs=bundled + [managed] + _winget_links() + [
            Path(r"C:\ProgramData\chocolatey\bin"),
            Path(r"C:\ffmpeg\bin"),
        ],
        unix_dirs=bundled + [managed, "/opt/homebrew/bin", "/usr/local/bin"],
    )


def find_ffprobe() -> Optional[str]:
    """找 ffprobe；找不到时退一步看 ffmpeg 旁边（两者同属一个发行包）。"""
    bundled = _bundled_bin_dirs()
    managed = managed_ffmpeg_dir()
    hit = find_exe(
        ("ffprobe",),
        app_path_entries=("ffprobe.exe",),
        windows_dirs=bundled + [managed],
        unix_dirs=bundled + [managed],
    )
    if hit:
        return hit
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    return _first_file([Path(ffmpeg).parent / "ffprobe.exe",
                        Path(ffmpeg).parent / "ffprobe"])


def _java_home_exe(stem: str) -> Optional[str]:
    home = os.environ.get("JAVA_HOME", "").strip()
    return _first_file([Path(home) / "bin" / _exe_name(stem)]) if home else None


def _jdk_search_bases() -> list[Path]:
    if _is_windows():
        return [Path(r"C:\Program Files\Eclipse Adoptium"),
                Path(r"C:\Program Files\Java"),
                Path(r"C:\Program Files (x86)\Java"),
                Path(r"C:\Program Files\Amazon Corretto"),
                Path(r"C:\Program Files\Zulu")]
    return [Path("/usr/lib/jvm"), Path("/usr/java"),
            Path("/opt/java"), Path("/opt/jdk")]


def _scan_jdk_bases(stem: str) -> Optional[str]:
    """在 JDK 常见安装位里找可执行文件（有它就说明这套是 JDK 而非裸 JRE）。"""
    exe_name = _exe_name(stem)
    # 只检查浅层 bin/ 目录（覆盖 jdk/bin、vendor/jdk/bin、macOS Contents/Home/bin），
    # 避免对整个 Program Files / /usr/lib/jvm 做深度 rglob。
    patterns = (
        f"bin/{exe_name}",
        f"*/bin/{exe_name}",
        f"*/*/bin/{exe_name}",
        f"*/*/*/bin/{exe_name}",
    )
    for base in _jdk_search_bases():
        if not base.is_dir():
            continue
        for pat in patterns:
            for exe in sorted(base.glob(pat)):
                if exe.is_file():
                    return str(exe)
    return None


def find_java() -> Optional[str]:
    """找 java：PATH → App Paths → JAVA_HOME → JDK 常见安装位。"""
    return (find_exe(("java",), app_path_entries=("java.exe",))
            or _java_home_exe("java")
            or _scan_jdk_bases("java"))


def find_keytool() -> Optional[str]:
    """找 keytool（JDK 自带）：PATH → App Paths → JAVA_HOME → JDK 常见安装位。"""
    return (find_exe(("keytool",), app_path_entries=("keytool.exe",))
            or _java_home_exe("keytool")
            or _scan_jdk_bases("keytool"))


def find_oxipng() -> Optional[str]:
    """找可选的无损 PNG 极限压缩器 oxipng（没装不影响主流程）。"""
    bundled = _bundled_bin_dirs()
    cargo_bin = Path.home() / ".cargo" / "bin"
    scoop_shims = Path.home() / "scoop" / "shims"
    return find_exe(
        ("oxipng",),
        windows_dirs=bundled + _winget_links() + [cargo_bin, scoop_shims],
        unix_dirs=bundled + [cargo_bin, "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"],
    )


def find_pngquant() -> Optional[str]:
    """找可选的感知量化 PNG 压缩器 pngquant（没装时自动回退 Pillow）。"""
    bundled = _bundled_bin_dirs()
    scoop_shims = Path.home() / "scoop" / "shims"
    return find_exe(
        ("pngquant",),
        windows_dirs=bundled + _winget_links() + [scoop_shims],
        unix_dirs=bundled + ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"],
    )
