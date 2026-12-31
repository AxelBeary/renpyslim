"""APK 瘦身（BACKLOG F1，实验性）。

Ren'Py 安卓版结构：assets/x-game/** 是游戏资源，assets/x-renpy/** 是引擎。
策略（同名同格式，绝不改名）：
- 只压 assets/x-game/ 下的图片/音频/字体；引擎目录一律不碰
- 字体字符集来自 APK 内的编译脚本（x-scripts/x-tl 的 rpyc）+ 保底字符集
- 重打包时未改动的条目保留原内容与原压缩方式标记（审核修复
  中-16：DEFLATE 条目经 zipfile 重压字节流可能变，"逐字节保留"
  仅对 STORED 条目成立），只替换改动项
- 改动后原签名必然失效：删除旧签名；提供了钥匙和密码就用
  Android SDK 的 apksigner 重签，否则产出未签名包并明确警告
"""
from __future__ import annotations

import logging
import os
import secrets
import shutil
import string
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from . import analyzer as analyzer_mod
from . import ast_scanner
from . import charset as charset_mod
from . import font_guard
from . import remap as remap_mod
from . import sdk as sdk_mod
from . import toolpath
from .archives import _PRECOMPRESSED_EXTS
from .audio_optimizer import convert_audio, find_ffmpeg, reencode_audio
from .backup import BackupError, ensure_free_space
from .config import PRESETS, DEFAULT_PRESET, CharsetOptions
from .font_optimizer import FontNotSmaller, subset_font
from .image_optimizer import optimize_image, quantize_png, safe_downscale_image
from .models import AssetInfo, AssetKind, Progress, kind_of
from .procutil import run_quiet
from .utils import find_suffix_clashes, fmt_size as _fmt, safe_join
from .video_optimizer import compress_video

logger = logging.getLogger(__name__)

# 引擎与杂项目录（APK 内相对路径前缀），一律不碰
UNTOUCHABLE_PREFIXES = ("assets/x-renpy/", "assets/dexopt/", "lib/", "res/",
                        "kotlin/", "META-INF/")
SIGNATURE_SUFFIXES = (".SF", ".RSA", ".DSA", ".EC")
X_GAME_PREFIX = "assets/x-game/"


class ApkError(Exception):
    pass


def apk_entry_to_game_rel(entry: str) -> Optional[str]:
    """APK 条目名 → 游戏内相对路径（去掉 x- 前缀体系）。

    assets/x-game/x-images/x-foo.png -> images/foo.png
    非 x-game 下的条目返回 None。
    """
    if not entry.startswith(X_GAME_PREFIX):
        return None
    parts = entry[len(X_GAME_PREFIX):].split("/")
    parts = [seg[2:] if seg.startswith("x-") else seg for seg in parts]
    return "/".join(parts)


def game_rel_to_apk_entry(rel: str) -> str:
    """游戏内相对路径 → APK 条目名（每个段加 x- 前缀）。

    images/foo.webp -> assets/x-game/x-images/x-foo.webp
    """
    parts = rel.split("/")
    return X_GAME_PREFIX + "/".join("x-" + p for p in parts)


def _apk_protected_textures(x_game_root: Path) -> set[str]:
    """扫描 APK 内 Live2D/Spine 清单，把 x- 前缀路径归一为 game_rel 集合。"""
    if not x_game_root.is_dir():
        return set()
    raw = ast_scanner.find_protected_external_textures(x_game_root)
    out: set[str] = set()
    for rel in raw:
        parts = [seg[2:] if seg.startswith("x-") else seg
                 for seg in rel.replace("\\", "/").split("/")]
        out.add("/".join(parts))
    return out


def _apk_av1_allowed(x_game_root: Path, use_av1: bool,
                     warnings: list[str]) -> bool:
    """APK 内视频 AV1 门控（fail-closed：确认 x-script_version >= 8.0.0 才放行）。"""
    if not use_av1:
        return False
    import ast as _ast
    sv = x_game_root / "x-script_version.txt"
    if not sv.is_file():
        warnings.append(
            "APK 内缺少 x-script_version.txt，无法确认引擎版本 >= 8.0，"
            "已停用 AV1 视频编码，改用兼容性更好的默认编码。")
        return False
    try:
        ver = tuple(int(x) for x in _ast.literal_eval(
            sv.read_text(encoding="utf-8", errors="ignore").strip()))
        if ver >= (8, 0, 0):
            return True
    except Exception:
        pass
    warnings.append(
        "APK 目标引擎低于 8.0 或版本无法解析，已停用 AV1 视频编码。")
    return False


def compile_remap_rpyc(script_text: str, sdk: str) -> Optional[bytes]:
    """用 SDK 把重映射脚本编译成 rpyc 字节（APK 里只认编译产物）。"""
    renpy_exe = sdk_mod.find_launcher(sdk)
    if not renpy_exe:
        return None
    proj = Path(tempfile.mkdtemp(prefix="renpyslim_rpyc_"))
    try:
        game = proj / "game"
        game.mkdir()
        (game / remap_mod.REMAP_SCRIPT_NAME).write_text(script_text,
                                                        encoding="utf-8")
        run_quiet([renpy_exe, str(proj), "compile"],
                  capture_output=True, timeout=300, cwd=str(sdk))
        rpyc = game / (remap_mod.REMAP_SCRIPT_NAME + "c")
        return rpyc.read_bytes() if rpyc.exists() else None
    except Exception:
        return None
    finally:
        shutil.rmtree(proj, ignore_errors=True)


# 同一份 build-tools 里两种命名可能并存（跨平台 SDK 备份很常见），
# 按“本平台优先”排列：Windows 先找 .exe/.bat，POSIX 先找无后缀版本。
_ZIPALIGN_NAMES = (("zipalign.exe", "zipalign") if os.name == "nt"
                   else ("zipalign", "zipalign.exe"))
_APKSIGNER_NAMES = (("apksigner.bat", "apksigner") if os.name == "nt"
                    else ("apksigner", "apksigner.bat"))


def _bt_version(d: Path) -> Optional[tuple]:
    """build-tools 目录名 → 数字版本元组（"35.0.0" → (35,0,0)），
    解析失败返回 None（排序时垫底）。不能用字符串排序：
    "9.0.0" 字典序大于 "35.0.0" 会选错版本。"""
    try:
        return tuple(int(x) for x in d.name.split("."))
    except ValueError:
        return None


def find_build_tools(sdk: str) -> tuple[Optional[str], Optional[str]]:
    """在 SDK 的 rapt/Sdk/build-tools 里找 zipalign 和 apksigner。"""
    bt_root = Path(sdk) / "rapt" / "Sdk" / "build-tools"
    if not bt_root.is_dir():
        return None, None

    def _key(d: Path):
        v = _bt_version(d)
        # 可解析的 (1, 版本元组) 优先；解析失败的 (0, ()) 排最后
        return (1, v) if v is not None else (0, ())

    def _usable(path: Path) -> bool:
        """必须真的是文件；POSIX 上的 shell 脚本还要有执行位。

        旧版只看 exists：最新版工具若是 0644（解压/拷贝丢执行位），
        会选中一个根本跑不起来的 zipalign，也不回退旧版，最后整个
        APK 静默“未对齐/未签名”。
        """
        if not path.is_file():
            return False
        if os.name == "nt":
            return True     # Windows 上 .exe/.bat 由系统按后缀执行
        # POSIX（含 WSL 挂载盘）：.exe/.bat 即使有 0777 也跑不起来，显式拒绝
        if path.suffix.lower() in (".exe", ".bat", ".cmd"):
            return False
        return os.access(str(path), os.X_OK)

    # build-tools 的产物名按宿主平台不同：Windows 是 zipalign.exe +
    # apksigner.bat，Linux/macOS 是无后缀的 zipalign + apksigner（shell 脚本）。
    # 逐版本找“同一目录里两者都齐且可用”的那一份，缺一个就继续往下找。
    versions = sorted((d for d in bt_root.iterdir() if d.is_dir()),
                      key=_key, reverse=True)
    for d in versions:
        zipalign = next((d / n for n in _ZIPALIGN_NAMES if _usable(d / n)),
                        None)
        signer = next((d / n for n in _APKSIGNER_NAMES if _usable(d / n)),
                      None)
        if zipalign is not None and signer is not None:
            return str(zipalign), str(signer)
    return None, None


def _has_non_ascii(s: str) -> bool:
    return any(ord(c) > 127 for c in s)


def _short_path_fallback(p: Path, what: str,
                         warnings: Optional[list[str]] = None) -> Path:
    """非 ASCII 路径兜底：Windows 上试取 8.3 短路径。

    背景：apksigner(Java) 对含乱码/生僻字符的路径会报 Bad pathname。
    短路径仍含非 ASCII 或调用失败时保留原路径，只打警告不阻断。
    """
    if not _has_non_ascii(str(p)):
        return p
    if os.name != "nt":
        logger.warning("%s路径含非 ASCII 字符（非 Windows 无短路径兜底）：%s",
                       what, p)
        return p
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, 32768)
        if 0 < n < 32768 and not _has_non_ascii(buf.value):
            logger.info("%s路径含非 ASCII 字符，已改用 8.3 短路径：%s -> %s",
                        what, p, buf.value)
            return Path(buf.value)
        msg = f"{what}路径含非 ASCII 字符且无法取得纯英文短路径，按原路径继续。"
    except Exception as e:
        msg = f"{what}路径含非 ASCII 字符，短路径兜底失败（{e}），按原路径继续。"
    logger.warning("%s", msg)
    if warnings is not None:
        warnings.append(msg)
    return p


def _find_java() -> Optional[str]:
    """找 java：PATH -> App Paths -> JAVA_HOME -> JDK 常见安装位。"""
    return toolpath.find_java()


# 回退 .bat 时密码里出现这些字符会被 cmd.exe 解释（拆参/注入）
_CMD_DANGEROUS = set('"%&|<>^!\r\n();')


def _apksigner_cmd(signer: str) -> list:
    """拼 apksigner 调用命令。

    审核修复（中-14）：优先 java -jar 直调——apksigner.bat 由 cmd.exe
    解释命令行，密码/路径含 \" % & 等字符会拆断参数甚至命令注入；
    java -jar 无 shell 层，参数按列表直传。

    POSIX 上同理：build-tools 里的 apksigner 是 shell 脚本，直接执行要
    依赖它自己的解释器与 shebang；能拿到 java + apksigner.jar 就走直调，
    一条路径两端一致，换平台不换语义。
    """
    jar = Path(signer).parent / "lib" / "apksigner.jar"
    java = _find_java()
    if jar.exists() and java:
        return [java, "-jar", str(jar)]
    return [signer]


def find_keytool() -> Optional[str]:
    """找 keytool（JDK 自带）：PATH -> App Paths -> JAVA_HOME -> JDK 安装位。

    有 keytool 的就是 JDK，光有 jre 不算；找不到返回 None，由调用方提示装 JDK。
    """
    return toolpath.find_keytool()


def generate_keystore(dest_dir: str, password: Optional[str] = None,
                      alias: str = "renpyslim") -> dict:
    """现场生成一把新 keystore（模式③）。

    密码不传则自动生成随机密码；密码写进钥匙旁边的备忘文件，
    请用户妥善保管——丢了就无法再给这个应用签更新包。
    """
    kt = find_keytool()
    if not kt:
        raise ApkError("未找到 keytool（生成钥匙需要 JDK）。请先安装 JDK。")
    password = password or "".join(
        secrets.choice(string.ascii_letters + string.digits) for _ in range(18))
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    ks = dest / "renpyslim.keystore"
    if ks.exists():
        ks = dest / f"renpyslim-{int(__import__('time').time())}-{secrets.token_hex(3)}.keystore"
    kt_env = os.environ.copy()
    kt_env["RENPYSLIM_KS_PASS"] = password
    cmd = [kt, "-genkeypair", "-keystore", str(ks), "-alias", alias,
           "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
           "-storepass:env", "RENPYSLIM_KS_PASS", "-keypass:env", "RENPYSLIM_KS_PASS",
           "-dname", "CN=RenPySlim, O=RenPySlim"]
    proc = run_quiet(cmd, capture_output=True, timeout=120, env=kt_env)
    if proc.returncode != 0 or not ks.exists():
        err = proc.stderr.decode("utf-8", "replace")[-300:]
        raise ApkError(f"生成钥匙失败：{err}")
    memo = ks.with_name(ks.stem + "-钥匙备忘.txt")
    memo_text = (
        "RenPySlim 自动生成的签名钥匙（请妥善保管！）\n\n"
        f"钥匙文件：{ks}\n"
        f"别　　名：{alias}\n"
        f"密　　码：{password}\n\n"
        "重要：\n"
        "1. 这个密码是打开钥匙的唯一凭据，丢了就无法再给这个应用签更新包。\n"
        "2. 用这把钥匙签的包，玩家需先卸载旧版再安装（签名不同不能覆盖更新）。\n"
        "3. 建议把钥匙文件和这份备忘一起备份到安全的地方。\n")
    # 备忘里是明文密码：POSIX 下按 0600 创建，别人读不到；
    # Windows 的 os.open 模式位不生效，由用户目录 ACL 兜底。
    fd = os.open(str(memo), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(memo_text)
    if os.name != "nt":
        try:
            os.chmod(memo, 0o600)
            os.chmod(ks, 0o600)
        except OSError:
            pass
    return {"keystore": str(ks), "password": password, "alias": alias,
            "memo": str(memo)}


def _extract_charset_from_apk(extract_root: Path,
                              opts: CharsetOptions) -> set[str]:
    """从 APK 里的编译脚本提取字符集。

    编译产物（rpyc/rpymc）走 zlib 解压宽容解码；纯文本（rpy/txt）
    走稳健文本读取——以前全部按 rpyc 解，文本文件 zlib 失败
    返回空串，白白丢字符。（审核修复）
    """
    chars: set[str] = set()
    for p in extract_root.rglob("*"):
        if not p.is_file():
            continue
        suffix = p.suffix.lower()
        if suffix in (".rpyc", ".rpymc"):
            text = charset_mod.read_rpyc_text(p)
        elif suffix in (".rpy", ".txt"):
            text = charset_mod.read_text_robust(p)
            if suffix == ".rpy" and text:
                text = charset_mod.decode_script_escapes(text)
        else:
            continue
        chars.update(c for c in set(text) if charset_mod.is_text_char(c))
    chars.update(opts.base_text())
    chars.discard("\x00")
    return chars


def analyze_apk(apk_path: str,
                progress: Optional[Progress] = None) -> dict:
    """只读预分析 APK：只读 ZIP 条目表，不解包、不改动原包。

    返回 {"report": AnalysisReport(mode="apk"), "apk": 汇总}；
    汇总同时给出默认档与“最大瘦身”档两套预估，供用户决定怎么跑。
    """
    p = progress or Progress()
    apk = Path(apk_path)
    if not apk.exists():
        raise ApkError(f"APK 不存在：{apk_path}")
    if apk.suffix.lower() != ".apk":
        raise ApkError(f"只接受 .apk 文件：{apk_path}")
    p.emit("analyze", f"正在分析 APK（只读，不会修改原包）：{apk.name}",
           code="apk_analyze_start", params={"name": apk.name})
    try:
        zf = zipfile.ZipFile(str(apk))
    except (zipfile.BadZipFile, OSError) as e:
        raise ApkError(f"无法打开 APK（不是有效的 APK/ZIP 文件）：{e}") from e

    assets: list[AssetInfo] = []
    total_entries = 0
    script_count = 0
    signed = False
    has_renpy_layout = False
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            total_entries += 1
            name = info.filename
            suffix = Path(name).suffix.lower()
            if name.startswith("META-INF/") and suffix in (".rsa", ".dsa", ".ec"):
                signed = True
            if name.startswith(X_GAME_PREFIX) or name.startswith("assets/x-renpy/"):
                has_renpy_layout = True
            if (name.startswith(X_GAME_PREFIX)
                    and suffix in (".rpyc", ".rpymc", ".rpy", ".txt")):
                script_count += 1
            if any(name.startswith(pre) for pre in UNTOUCHABLE_PREFIXES):
                continue
            # 预分析口径与瘦身一致：只统计 assets/x-game/ 内的游戏资源
            if not name.startswith(X_GAME_PREFIX):
                continue
            kind = kind_of(suffix)
            if kind == AssetKind.OTHER:
                continue
            rel = apk_entry_to_game_rel(name) or name
            assets.append(AssetInfo(path=f"{apk_path}!/{name}", rel=rel,
                                    kind=kind, size=info.file_size))

    base = analyzer_mod.analyze(assets, str(apk), "apk", apk_remap=False)
    maxi = analyzer_mod.analyze(assets, str(apk), "apk", apk_remap=True)
    base_saving = sum(e.est_saving or 0 for e in base.entries)
    remap_saving = sum(e.est_saving or 0 for e in maxi.entries)
    if not has_renpy_layout:
        base.warnings.append(
            "包里没找到 assets/x-game 或 assets/x-renpy，"
            "看起来不像 Ren'Py 游戏的 APK；请确认选对了文件。")
    if not signed:
        base.warnings.append(
            "原 APK 未签名或签名信息不可见；瘦身后必须重新签名才能安装。")
    base.warnings.append(
        f"这是只读预分析：没有解包、没有修改原 APK。"
        f"可优化资源 {len(assets)} 个；实际节省以执行结果为准。")

    summary = {
        "apk": str(apk),
        "apk_size": apk.stat().st_size,
        "total_entries": total_entries,
        "optimizable": len(assets),
        "size": base.total_size,
        "script_count": script_count,
        "signed": signed,
        "est_saving": base_saving,
        "est_saving_remap": remap_saving,
        "remap_gain": max(0, remap_saving - base_saving),
        "has_renpy_layout": has_renpy_layout,
    }
    p.emit("analyze", f"APK 分析完成：可优化资源 {len(assets)} 个",
           code="apk_analyze_done", params={"n": len(assets)})
    return {"report": base, "apk": summary}


def slim_apk(apk_path: str, preset_name: str,
              charset_opts: Optional[CharsetOptions] = None,
              sdk: Optional[str] = None,
              keystore: Optional[str] = None,
              ks_pass: Optional[str] = None,
              key_alias: Optional[str] = None,
              key_pass: Optional[str] = None,
              generate_key: bool = False,
              new_key_password: Optional[str] = None,
              remap_convert: bool = False,
              max_image_dim: int = 0,
              do_videos: bool = False,
              png_quant: bool = False,
              use_av1: bool = False,
              no_font_subset: bool = False,
              progress: Optional[Progress] = None) -> dict:
    """瘦身一个 APK。签名三种姿势：
    ① 传 keystore+ks_pass → 用原钥匙（可覆盖安装旧版）
    ② 传自有 keystore+密码 → 用自己的身份签
    ③ generate_key=True → 现场生成新钥匙+密码备忘（新身份，需卸载重装）
    都不传 → 未签名产出 + 警告。
    remap_convert=True（实验性）：图片转 WebP、音频转 OGG，并注入编译好的
    重映射脚本把请求透明指到新文件（B9 的 APK 版，不改任何引用）。
    返回 {output, saved_bytes, changes, signed, keystore, warnings}。
    """
    p = progress or Progress()
    preset = PRESETS.get(preset_name, PRESETS[DEFAULT_PRESET])
    cs_opts = charset_opts or CharsetOptions()

    apk = Path(apk_path)
    if not apk.exists():
        raise ApkError(f"APK 不存在：{apk_path}")

    warnings: list[str] = []
    if no_font_subset:
        warnings.append(
            "已按 --no-font-subset 跳过 APK 内全部字体瘦身，字体文件保持原样。")
    # 非 ASCII 兜底：工作目录落在含乱码/生僻字符的用户名路径下时，
    # 后续 zipalign/apksigner 可能报 Bad pathname，改用 8.3 短路径（同目录）
    work = _short_path_fallback(
        Path(tempfile.mkdtemp(prefix="renpyslim_apk_")), "临时工作目录",
        warnings)
    changes = 0
    saved = 0
    total_before = apk.stat().st_size
    saved_by_kind = {"image": 0, "audio": 0, "video": 0, "font": 0, "other": 0}
    zf = None
    try:
        zf = zipfile.ZipFile(str(apk))
        names = zf.namelist()

        # 空间预检：先把要解出的资源量与最终新包各占一份的空间算清，
        # 不足时立刻给人话错误，不等到解压到一半才写满磁盘。
        try:
            ensure_free_space(
                str(work), sum(i.file_size for i in zf.infolist()),
                "解压 APK 内资源")
            ensure_free_space(str(apk.parent), apk.stat().st_size,
                              "写出瘦身后的 APK")
        except BackupError as e:
            raise ApkError(str(e)) from e

        # 1. 提取可优化目标（只解出本轮会处理或扫描的条目，跳过不处理的视频/小字体等）
        info_by_name = {i.filename: i for i in zf.infolist()}
        all_game_media: list[str] = []
        targets = []
        script_entries = []   # x-game 内脚本/文本：只供字符集提取，不参与优化
        for name in names:
            if name.endswith("/"):
                continue
            if any(name.startswith(pre) for pre in UNTOUCHABLE_PREFIXES):
                continue
            # 红线：只碰 assets/x-game/。旧版放宽到整个 assets/，会把
            # assets/licenses/logo.png 之类的包资源也改写，可能弄坏 APK。
            if not name.startswith(X_GAME_PREFIX):
                continue
            suf = Path(name).suffix.lower()
            k_ent = kind_of(suf)
            if k_ent == AssetKind.OTHER:
                # 审核修复：rpyc/rpy/txt 属 OTHER 以前从不解出，字符集扫空，
                # 中文字体被剃成保底集（文字变方框）
                if suf in (".rpyc", ".rpymc", ".rpy", ".txt"):
                    script_entries.append(name)
                continue
            all_game_media.append(name)
            # 跳过明确不会被本轮处理的条目，避免无谓把几百 MB 视频/小字体解出到磁盘
            ent_size = info_by_name[name].file_size if name in info_by_name else 0
            if k_ent == AssetKind.VIDEO and not do_videos:
                continue
            if k_ent == AssetKind.FONT and (
                no_font_subset or suf not in (".ttf", ".otf") or ent_size < 256 * 1024
            ):
                continue
            if k_ent == AssetKind.IMAGE and suf == ".gif":
                continue
            targets.append(name)
        p.emit("apk", f"APK 共 {len(names)} 个条目，可优化资源 {len(targets)} 个",
               code="apk_entries",
               params={"total": len(names), "optimizable": len(targets)})

        skipped: set[str] = set()        # 审核修复（中-11）：被拒/解出失败的条目
        extracted_names: set[str] = set()  # 已解出到 work 的条目（中-16 复用）
        for name in targets + script_entries:
            # 审核修复：条目名来自不可信输入，净化后再落盘（防 zip-slip）
            out = safe_join(work, name)
            if out is None:
                warnings.append(f"条目名异常（疑似路径穿越），已跳过：{name}")
                skipped.add(name)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zf.open(name) as src_f, open(out, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f, 1024 * 1024)
            except (OSError, KeyError, RuntimeError,
                    zipfile.BadZipFile) as e:
                # 审核修复（中-11）：解出失败也得移出 targets，否则
                # 优化循环 stat 直接 FileNotFoundError 崩掉整个瘦身
                warnings.append(f"条目解出失败，已跳过：{name}（{e}）")
                skipped.add(name)
                continue
            extracted_names.add(name)
        if skipped:
            targets = [n for n in targets if n not in skipped]

        # 2. 从脚本提取字符集（供字体瘦身）
        chars = _extract_charset_from_apk(work, cs_opts)
        p.emit("apk", f"从 APK 内脚本提取到 {len(chars)} 个字符",
               code="apk_charset", params={"n": len(chars)})

        # 3. 并行逐个优化（支持降采样/量化/视频重编，开了 remap_convert 则图/音先试换格式）
        x_game_dir = work / "assets" / "x-game"
        protected_textures = _apk_protected_textures(x_game_dir)
        if protected_textures:
            warnings.append(
                f"检测到 {len(protected_textures)} 个 Live2D/Spine 纹理，"
                "已保护不改名、不缩放。")
        has_ffmpeg = bool(find_ffmpeg())
        if do_videos and not has_ffmpeg:
            warnings.append("未找到 FFmpeg，APK 内视频压缩已跳过。")
        av1_ok = _apk_av1_allowed(x_game_dir, use_av1, warnings) if do_videos else False

        remap_usable = remap_convert and bool(sdk) \
            and sdk_mod.find_launcher(sdk) is not None
        if remap_convert and not remap_usable:
            warnings.append("未找到 Ren'Py SDK，无法编译重映射脚本，"
                            "图片/音频降级为同名压缩。")
        remap_entry = game_rel_to_apk_entry(
            remap_mod.REMAP_SCRIPT_NAME + "c")
        data_entry = game_rel_to_apk_entry(remap_mod.REMAP_V2_DATA_NAME)
        occupied = {n.casefold() for n in names} if remap_usable else set()
        if remap_usable and {remap_entry, remap_entry[:-1]} & occupied:
            # 已经注入过映射脚本：再叠一份会丢掉旧映射（旧格式文件的
            # 请求没人接），同名条目还会重复。宁可不转换，不破坏游戏。
            remap_usable = False
            warnings.append(
                "这个 APK 已经注入过重映射脚本：为避免旧映射丢失或"
                "同名条目重复，本次不再叠加格式转换，原脚本与原资源保持不变。")
        if remap_usable:
            # 预检与成品入口共用同一份实现：引擎版本 + 回调冲突，
            # 两处各写一份就会各自漂移（版本文件在 APK 里叫
            # x-script_version.txt，由 remap 侧统一识别）。
            ok_support, reason = remap_mod.check_remap_support(x_game_dir)
            if not ok_support:
                remap_usable = False
                warnings.append(f"重映射预检未通过（{reason}），"
                                "本次降级为同名压缩。")
        changed: set[str] = set()
        pending_remap = []   # (旧条目, 新条目名, 本地新文件, 节省字节, 资产类型)
        # 审核修复：预检同名撞车——foo.png 与 foo.jpg 都会变 foo.webp，
        # 撞车项不转换（降级同名压缩），避免互覆丢文件
        # 审核修复（中-33）：参照集合并入全部资源名（含未解出条目），转换目标与
        # 现存资源同名（如 foo.png 撞上已有的 foo.webp）也拦截
        all_game_rels = [r for r in (apk_entry_to_game_rel(n) for n in all_game_media)
                         if r]
        clash_webp = find_suffix_clashes(
            [r for r in all_game_rels
             if Path(r).suffix.lower() in (".png", ".jpg", ".jpeg")],
            ".webp", existing=all_game_rels)
        clash_ogg = find_suffix_clashes(
            [r for r in all_game_rels
             if Path(r).suffix.lower() in (".wav", ".mp3", ".flac", ".m4a")],
            ".ogg", existing=all_game_rels)

        def _opt_target(name: str) -> dict:
            item_out: dict = {
                "name": name,
                "saved": 0,
                "saved_kind": {},
                "changes": 0,
                "changed": False,
                "pending_remap": None,
                "warnings": [],
            }
            f = work / name
            # 审核修复（中-11）：双保险，文件不在直接跳过
            if not f.exists():
                return item_out
            ext = f.suffix.lower()
            k_asset = kind_of(ext)
            size_before = f.stat().st_size
            game_rel = apk_entry_to_game_rel(name)
            is_prot = bool(game_rel and game_rel in protected_textures)
            downscaled_here = False

            # 3.1 图片长边上限（D32：与成品保持同等 gui/雪碧图/动图豁免）
            if (k_asset == AssetKind.IMAGE and ext != ".gif"
                    and max_image_dim and int(max_image_dim) > 0
                    and not is_prot):
                try:
                    dres = safe_downscale_image(
                        str(f), int(max_image_dim), rel=game_rel or "",
                        quality=preset.image_quality, enforce_limit=True)
                    if dres and dres.get("ok"):
                        new_sz = f.stat().st_size
                        gained = size_before - new_sz
                        item_out["saved"] += gained
                        item_out["saved_kind"]["image"] = (
                            item_out["saved_kind"].get("image", 0) + gained)
                        item_out["changes"] += 1
                        item_out["changed"] = True
                        size_before = new_sz
                        downscaled_here = True
                except Exception as e:
                    item_out["warnings"].append(f"{name}：缩放失败，保留原尺寸（{e}）")

            # 3.2 实验性：PNG 有损量化深度压缩
            if (png_quant and k_asset == AssetKind.IMAGE and ext == ".png"
                    and size_before >= 64 * 1024 and not is_prot):
                try:
                    qres = quantize_png(str(f), str(f))
                    if qres:
                        gained = size_before - f.stat().st_size
                        if gained > 0:
                            item_out["saved"] += gained
                            item_out["saved_kind"]["image"] = (
                                item_out["saved_kind"].get("image", 0) + gained)
                            if not downscaled_here:
                                item_out["changes"] += 1
                            item_out["changed"] = True
                            return item_out
                except Exception as e:
                    item_out["warnings"].append(
                        f"{name}：PNG 量化失败，改走常规压缩（{e}）")

            # 3.3 实验性：图片转 WebP / 音频转 OGG + 运行时重映射（不改引用，安全）
            if (remap_usable and game_rel and not is_prot
                    and size_before >= preset.min_size_kb * 1024):
                new_suffix = None
                if k_asset == AssetKind.IMAGE \
                        and ext in (".png", ".jpg", ".jpeg"):
                    new_suffix = ".webp"
                elif k_asset == AssetKind.AUDIO \
                        and ext in (".wav", ".mp3", ".flac", ".m4a"):
                    new_suffix = ".ogg"
                if new_suffix:
                    new_rel = Path(game_rel).with_suffix(new_suffix).as_posix()
                    clash = clash_webp if new_suffix == ".webp" else clash_ogg
                    if new_rel in clash:
                        item_out["warnings"].append(
                            f"{name}：换格式目标与另一资源撞名，已降级为同名压缩。")
                        new_suffix = None
                if new_suffix:
                    new_rel = Path(game_rel).with_suffix(new_suffix).as_posix()
                    new_entry = game_rel_to_apk_entry(new_rel)
                    new_local = work / new_entry
                    new_local.parent.mkdir(parents=True, exist_ok=True)
                    res = None
                    try:
                        if new_suffix == ".webp":
                            res = optimize_image(str(f), str(new_local),
                                                 preset.image_quality,
                                                 convert_webp=True)
                        else:
                            res = convert_audio(str(f), str(new_local),
                                                preset.audio_bitrate_k)
                    except Exception as e:
                        item_out["warnings"].append(
                            f"{name}：换格式失败，保留原样（{e}）")
                    if res:
                        k_name = "image" if new_suffix == ".webp" else "audio"
                        item_out["pending_remap"] = (
                            name, new_entry, new_local,
                            size_before - res["new_size"], k_name)
                        return item_out
                    # 转换失败落到同名压缩
            res = None
            try:
                if k_asset == AssetKind.IMAGE and ext != ".gif" \
                        and not downscaled_here \
                        and size_before >= preset.min_size_kb * 1024:
                    res = optimize_image(str(f), str(f), preset.image_quality)
                elif k_asset == AssetKind.AUDIO and ext in (".ogg", ".mp3", ".opus"):
                    res = reencode_audio(str(f), str(f), preset.audio_bitrate_k)
                elif (do_videos and k_asset == AssetKind.VIDEO
                      and ext in (".mp4", ".webm", ".mkv", ".ogv")
                      and has_ffmpeg):
                    res = compress_video(str(f), str(f), preset_name,
                                         use_av1=av1_ok)
                    if not res and res.get("reason"):
                        item_out["warnings"].append(f"{name}：{res['reason']}")
                elif k_asset == AssetKind.FONT and ext in (".ttf", ".otf") \
                        and size_before >= 256 * 1024:
                    if no_font_subset:
                        res = None
                    else:
                        is_icon, reason, prof = font_guard.classify_font(
                            str(f), rel=game_rel or "", scanned_chars=chars)
                        if is_icon:
                            item_out["warnings"].append(
                                font_guard.preserve_warning(name, reason, prof))
                            res = None
                        else:
                            res = subset_font(str(f), str(f), chars)
                            item_out["warnings"].extend(
                                font_guard.subset_result_warnings(name, res))
            except FontNotSmaller as e:
                item_out["warnings"].append(f"{name}：{e}")
            except Exception as e:
                item_out["warnings"].append(f"{name}：优化失败，保留原样（{e}）")
            if res:
                gained = size_before - f.stat().st_size
                if gained > 0:
                    item_out["saved"] += gained
                    k_name = k_asset.value if k_asset.value in saved_by_kind else "other"
                    item_out["saved_kind"][k_name] = (
                        item_out["saved_kind"].get(k_name, 0) + gained)
                    if not downscaled_here:
                        item_out["changes"] += 1
                    item_out["changed"] = True
            return item_out

        def _merge_item(i: int, item_out: dict) -> None:
            nonlocal saved, changes
            name = item_out["name"]
            if i % 10 == 1 or i == len(targets):
                p.emit("apk", f"瘦身 {i}/{len(targets)}：{name}",
                       code="apk_progress",
                       params={"i": i, "total": len(targets), "name": name})
            saved += item_out["saved"]
            changes += item_out["changes"]
            for k_name, v in item_out["saved_kind"].items():
                saved_by_kind[k_name] = saved_by_kind.get(k_name, 0) + v
            if item_out["changed"]:
                changed.add(name)
            if item_out["pending_remap"] is not None:
                pending_remap.append(item_out["pending_remap"])
            if item_out["warnings"]:
                warnings.extend(item_out["warnings"])

        if len(targets) > 1:
            max_workers = min(8, os.cpu_count() or 4, len(targets))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futs = [pool.submit(_opt_target, name) for name in targets]
                for i, fut in enumerate(futs, start=1):
                    _merge_item(i, fut.result())
        else:
            for i, name in enumerate(targets, start=1):
                _merge_item(i, _opt_target(name))

        # 3.5 重映射落地：编译脚本成功才生效，失败则原图原样保留
        converted: set[str] = set()
        new_entries: dict[str, Path] = {}
        rpyc_entry_name = None
        remap_rpyc: Optional[bytes] = None
        remap_data = None
        if pending_remap:
            mapping = {}
            for old, new_entry, _local, _g, _k in pending_remap:
                mapping[apk_entry_to_game_rel(old)] = \
                    apk_entry_to_game_rel(new_entry)
            script, remap_data = remap_mod.build_remap_files(
                mapping, external_allowed=data_entry not in occupied)
            remap_rpyc = compile_remap_rpyc(script, sdk)
        if pending_remap and remap_rpyc:
            for old, new_entry, local, gained, k_name in pending_remap:
                converted.add(old)
                new_entries[new_entry] = local
                saved += gained
                saved_by_kind[k_name] = saved_by_kind.get(k_name, 0) + gained
                if old not in changed:
                    changes += 1
            rpyc_entry_name = game_rel_to_apk_entry(
                remap_mod.REMAP_SCRIPT_NAME + "c")
            p.emit("apk", f"已注入重映射脚本，{len(pending_remap)} 个资源"
                          "将在运行时透明换格式（实验性）",
                   code="apk_remap", params={"n": len(pending_remap)})
            warnings.append(
                f"实验性功能：{len(pending_remap)} 个资源已换格式（图→WebP、"
                "音→OGG）并注入运行时重映射脚本"
                "（assets/x-game/x-rtools_remap.rpyc）。"
                "若游戏异常，用未开启该开关的版本重跑即可还原。")
        elif pending_remap:
            warnings.append(f"重映射脚本编译失败，{len(pending_remap)} 个资源"
                            "未转换，已原样保留。")

        # 4. 流式重打包：未改动条目保持原压缩方式，已压缩媒体使用 ZIP_STORED
        p.emit("apk", f"重新打包（替换 {changes} 个条目）……",
               code="apk_repack", params={"n": changes})
        out_apk = work / "slim-unsigned.apk"
        seen_norm: dict[str, str] = {}   # 归一化名（casefold）→ 首次出现的条目名
        with zipfile.ZipFile(str(out_apk), "w") as out_zf:
            for info in zf.infolist():
                if info.filename.endswith("/"):
                    continue
                # 撞名检测：大小写不同或重复的条目名在部分文件系统上会互覆，
                # 仅告警不阻断（行为保持现状）
                norm = info.filename.casefold()
                prev = seen_norm.get(norm)
                if prev is not None:
                    logger.warning("APK 内条目撞名（大小写不敏感）：%r 与 %r",
                                   prev, info.filename)
                    warnings.append(
                        f"包内条目撞名（忽略大小写）：{prev} 与 {info.filename}，"
                        "解压到不区分大小写的文件系统时可能互覆。")
                else:
                    seen_norm[norm] = info.filename
                # 原签名一律作废（内容变了签名必然失效）
                if info.filename.startswith("META-INF/") and \
                        info.filename.upper().endswith(SIGNATURE_SUFFIXES + (".MF",)):
                    continue
                # 已转 WebP 的旧图不再入包（请求会被重映射到新文件）
                if info.filename in converted:
                    continue
                if info.filename in changed:
                    new_info = zipfile.ZipInfo(info.filename,
                                               date_time=info.date_time)
                    ext_i = Path(info.filename).suffix.lower()
                    new_info.compress_type = (
                        zipfile.ZIP_STORED if ext_i in _PRECOMPRESSED_EXTS
                        else zipfile.ZIP_DEFLATED)
                    with open(work / info.filename, "rb") as fsrc, \
                            out_zf.open(new_info, "w") as fdst:
                        shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
                else:
                    # 审核修复（中-16）：优先流式读 work 下已解出的文件，
                    # 消除大 APK 全量二次解压与峰值内存膨胀
                    out_info = zipfile.ZipInfo(info.filename,
                                               date_time=info.date_time)
                    out_info.compress_type = info.compress_type
                    out_info.external_attr = info.external_attr
                    out_info.create_system = info.create_system
                    if info.filename in extracted_names:
                        with open(work / info.filename, "rb") as fsrc, \
                                out_zf.open(out_info, "w") as fdst:
                            shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
                    else:
                        with zf.open(info) as fsrc, \
                                out_zf.open(out_info, "w") as fdst:
                            shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
            # 新增条目：WebP 新图 + 重映射脚本（原清单里没有，循环后追加）
            for new_entry, local in new_entries.items():
                ninfo = zipfile.ZipInfo(new_entry)
                ninfo.compress_type = (
                    zipfile.ZIP_STORED
                    if Path(new_entry).suffix.lower() in _PRECOMPRESSED_EXTS
                    else zipfile.ZIP_DEFLATED)
                with open(local, "rb") as fsrc, out_zf.open(ninfo, "w") as fdst:
                    shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
            if remap_rpyc and rpyc_entry_name:
                out_zf.writestr(rpyc_entry_name, remap_rpyc)
                if remap_data is not None:
                    out_zf.writestr(data_entry, remap_data, compress_type=zipfile.ZIP_DEFLATED)

        # 重打包完成即刻释放解出的资源目录，降低后续 zipalign/apksigner 磁盘峰值
        zf.close()
        zf = None
        shutil.rmtree(work / "assets", ignore_errors=True)

        # 5. 对齐
        zipalign, apksigner = find_build_tools(sdk) if sdk else (None, None)
        aligned = work / "slim-aligned.apk"
        if zipalign:
            p.emit("apk", "正在对齐 APK（zipalign）……", code="apk_align")
            # 审核修复（中-15）：先试现代 Android 页对齐参数 -p，不兼容时回退基础对齐
            for za_cmd in (
                [zipalign, "-p", "-f", "4", str(out_apk), str(aligned)],
                [zipalign, "-f", "4", str(out_apk), str(aligned)],
            ):
                try:
                    za_proc = run_quiet(za_cmd, capture_output=True, timeout=600)
                    if za_proc.returncode == 0 and aligned.exists():
                        break
                    aligned.unlink(missing_ok=True)
                except Exception:
                    aligned.unlink(missing_ok=True)
        if aligned.exists():
            out_apk.unlink(missing_ok=True)
        else:
            aligned = out_apk
            if zipalign:
                warnings.append("zipalign 对齐失败，产出未对齐的包（可安装，性能略差）。")

        # 6. 签名（三种姿势）
        # 输出目录含非 ASCII（如乱码用户名）时改走短路径；
        # final 保留原路径作展示/返回值，实际写入走 final_real。
        # 注：短路径只对已存在的目录有效，故兜底的是父目录而非文件本身。
        final = apk.parent / (apk.stem + "-瘦身" + apk.suffix)
        final_real = _short_path_fallback(apk.parent, "输出目录", warnings) \
            / final.name
        signed = False
        keystore_info = None
        use_ks, use_pass = keystore, ks_pass
        use_alias = key_alias
        if not (use_ks and use_pass) and generate_key:
            p.emit("apk", "正在生成新的签名钥匙……", code="apk_keygen")
            keystore_info = generate_keystore(str(apk.parent),
                                              password=new_key_password)
            p.emit("apk",
                   f"签名钥匙已生成：{Path(keystore_info['keystore']).name}",
                   code="apk_keygen_done",
                   params={"name": Path(keystore_info["keystore"]).name})
            use_ks = keystore_info["keystore"]
            use_pass = keystore_info["password"]
            use_alias = use_alias or keystore_info["alias"]
        if apksigner and use_ks and use_pass:
            # keystore 路径含非 ASCII 时，apksigner(Java) 可能报 Bad pathname，
            # 先复制为 work 内的纯英文临时名再用，结束时随 work 一并清理
            if _has_non_ascii(use_ks):
                ks_tmp = work / "renpyslim_sign.keystore"
                try:
                    shutil.copyfile(use_ks, ks_tmp)
                    logger.info("keystore 路径含非 ASCII 字符，已改用工作目录"
                                "内的纯英文临时副本：%s", ks_tmp)
                    use_ks = str(ks_tmp)
                except OSError as e:
                    logger.warning("keystore 路径含非 ASCII 字符，纯英文临时"
                                   "副本创建失败（%s），按原路径尝试。", e)
                    warnings.append(f"钥匙路径含非 ASCII 字符，临时副本创建失败"
                                    f"（{e}），按原路径尝试签名。")
            # apksigner(Java) 对含乱码/生僻字符的输出路径会报 Bad pathname，
            # 先签到纯英文临时路径再落位，稳
            signer_cmd = _apksigner_cmd(apksigner)
            via_bat = (os.name == "nt") and (signer_cmd[0] == apksigner)
            tmp_signed = work / "slim-signed.apk"
            bat_args = "".join(
                str(x or "") for x in (use_pass, key_pass, use_alias, use_ks, aligned, tmp_signed)
            )
            if via_bat and any(c in _CMD_DANGEROUS for c in bat_args):
                # 审核修复：回退 .bat 且任一参数含 cmd 特殊字符，拒签并给指引
                warnings.append(
                    "签名参数或路径含有 cmd.exe 无法安全处理的特殊字符，已跳过签名。"
                    "安装 JDK（java 命令可用）后会自动改用安全通道，"
                    "或更换路径/密码重跑。")
            else:
                sign_env = os.environ.copy()
                sign_env["RENPYSLIM_KS_PASS"] = use_pass or ""
                cmd = [*signer_cmd, "sign", "--ks", use_ks,
                       "--ks-pass", "env:RENPYSLIM_KS_PASS"]
                if use_alias:
                    cmd += ["--ks-key-alias", use_alias]
                if key_pass:
                    sign_env["RENPYSLIM_KEY_PASS"] = key_pass
                    cmd += ["--key-pass", "env:RENPYSLIM_KEY_PASS"]
                cmd += ["--out", str(tmp_signed), str(aligned)]
                try:
                    # 审核修复（中-15）：超时/异常捕获，不再让整个瘦身失败
                    proc = run_quiet(cmd, capture_output=True, timeout=600, env=sign_env)
                except Exception as e:
                    proc = None
                    warnings.append(f"签名工具调用异常（{e}），产出未签名的包。")
                if proc is not None and proc.returncode == 0 and tmp_signed.exists():
                    shutil.move(str(tmp_signed), str(final_real))
                    aligned.unlink(missing_ok=True)
                    signed = True
                    if keystore_info:
                        warnings.append(
                            "已用新生成的钥匙签名。密码在钥匙旁边的备忘文件里，"
                            "请妥善保管；玩家需先卸载旧版再安装本包。")
                else:
                    err = (proc.stderr.decode("utf-8", "replace")[-400:]
                           if proc is not None else "")
                    warnings.append(f"重签名失败（钥匙或密码不对？）：{err}")
        if not signed:
            shutil.move(str(aligned), str(final_real))
            warnings.append(
                "产出为未签名 APK（未提供 keystore/密码，或签名失败）。"
                "未签名的 APK 无法直接安装；可加 --gen-key 自动生成新钥匙重跑。")

        p.emit("apk", f"APK 瘦身完成，共节省约 {_fmt(saved)}",
               code="apk_done",
               params={"saved": _fmt(saved), "changes": changes,
                       "signed": signed})
        return {
            "output": str(final_real),
            "total_before_bytes": total_before,
            "saved_bytes": saved,
            "saved_by_kind": saved_by_kind,
            "changes": changes,
            "signed": signed,
            "keystore": keystore_info,
            "warnings": warnings,
        }
    finally:
        # 审核修复：异常路径上句柄也要关，否则 Windows 上原 APK 被锁死
        if zf is not None:
            zf.close()
        shutil.rmtree(work, ignore_errors=True)
