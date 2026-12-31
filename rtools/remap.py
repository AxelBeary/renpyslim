"""运行时文件重映射（实验性，BACKLOG B9）。

场景：成品没有 .rpy 源码，引用改写无从下手，但文件名的"请求"
都经过引擎的加载管线。往 game/ 注入一个极小的一次性脚本，
在 config.file_open_callback / config.loadable_callback 里把
"旧名字的请求"透明指到"新文件"，即可在不碰编译脚本的前提下
完成格式转换（如 PNG→WebP）。

安全约束：
- 只在用户显式开启实验选项时注入；
- 脚本只查表转发，表外请求一律返回 None（引擎走原流程），零侵入；
- 新文件名不进入映射表键，杜绝回调自递归；
- 脚本语法保持 Ren'Py 7/8 双兼容（py2/py3）。
钩子依据：Ren'Py 官方 loader.py 的 file_open_callbacks 链与
loadable() 对 config.loadable_callback 的短路判断（8.5 已核实）。
"""
from __future__ import annotations

import ast
import json
import tempfile
from pathlib import Path
from typing import Optional

from .charset import read_rpyc_text

REMAP_SCRIPT_NAME = "rtools_remap.rpy"

# 钩子最低引擎版本：config.file_open_callback / loadable_callback
# 链在 8.0 之前行为不一致，注入可能导致游戏加载错乱（审核修复）
_MIN_REMAP_VERSION = (8, 0, 0)

_TEMPLATE = '''# 由 RenPySlim 自动生成：运行时文件重映射（实验性功能）。
# 转换后的图片/音频依赖此映射。完整回滚请使用原始成品或备份。请勿手动编辑。
init -999 python:
    import os as _rtools_os, threading as _rtools_thr
    _renpyslim_local = _rtools_thr.local()
    _renpyslim_remap = {mapping}

    def _renpyslim_resolve(name):
        if not name or _rtools_os.environ.get("RENPYSLIM_DISABLE_REMAP") == "1":
            return None
        _key = name.replace("\\\\", "/").lower()
        return _renpyslim_remap.get(_key)

    def _renpyslim_wrap_callbacks():
        prev_open = getattr(config, "file_open_callback", None)
        prev_load = getattr(config, "loadable_callback", None)
        if getattr(prev_open, "_renpyslim_v2", False):
            return

        def _renpyslim_remap_open(name):
            if getattr(_renpyslim_local, "busy", False):
                return prev_open(name) if prev_open else None
            _new = _renpyslim_resolve(name)
            if _new:
                _renpyslim_local.busy = True
                try:
                    _loader = getattr(renpy.loader, "load_core", None) or renpy.loader.load
                    return _loader(_new)
                except Exception:
                    pass
                finally:
                    _renpyslim_local.busy = False
            return prev_open(name) if prev_open else None

        def _renpyslim_remap_loadable(name):
            if getattr(_renpyslim_local, "busy", False):
                return prev_load(name) if prev_load else None
            _new = _renpyslim_resolve(name)
            if _new:
                _renpyslim_local.busy = True
                try:
                    _check = getattr(renpy.loader, "loadable_core", None) or renpy.loader.loadable
                    return _check(_new)
                except Exception:
                    pass
                finally:
                    _renpyslim_local.busy = False
            return prev_load(name) if prev_load else None

        _renpyslim_remap_open._renpyslim_v2 = True
        config.file_open_callback = _renpyslim_remap_open
        config.loadable_callback = _renpyslim_remap_loadable

    _renpyslim_wrap_callbacks()
    try:
        renpy.game.post_init.append(_renpyslim_wrap_callbacks)
    except Exception:
        pass
    try:
        config.start_callbacks.append(_renpyslim_wrap_callbacks)
    except Exception:
        pass
'''


def build_remap_script(mapping: dict[str, str]) -> str:
    """生成重映射脚本文本。mapping: 旧路径 -> 新路径（相对 game/）。

    键统一为小写正斜杠形式（引擎加载前会 lowercase 归一）。
    """
    norm = {}
    for old, new in mapping.items():
        key = old.replace("\\", "/").lower()
        norm[key] = new.replace("\\", "/")
    body = json.dumps(norm, ensure_ascii=False, indent=8, sort_keys=True)
    # 缩进对齐到 python 块内
    lines = body.split("\n")
    body = lines[0] + "\n" + "\n".join("    " + ln for ln in lines[1:])
    return _TEMPLATE.format(mapping=body)


def parse_remap_targets(script_text: str) -> int:
    """数一数脚本里映射了多少条（供报告/测试用）。"""
    return script_text.count('": ')


def _find_script_version(game_root: Path) -> Optional[Path]:
    """定位引擎版本文件；找不到返回 None。

    Ren'Py 打包时按平台改名：成品目录里是 script_version.txt，APK 的
    assets/x-game 下是 x-script_version.txt。APK 预检与成品预检共用这
    一处口径，避免"一个入口认、另一个不认"的分叉（审核修复）。
    """
    for name in ("x-script_version.txt", "script_version.txt"):
        candidate = Path(game_root) / name
        if candidate.exists():
            return candidate
    return None


def check_remap_support(game_root: Path) -> tuple[bool, str]:
    """注入前预检：该游戏能不能安全启用运行时重映射（审核修复）。

    两项检查：
    1. script_version.txt 解析出的引擎版本必须 >= 8.0.0（钩子链的
       行为边界）；文件缺失或格式坏一律拒绝注入。
    2. 扫描 .rpy 源码（排除本工具注入的脚本）：游戏自己设置了
       config.file_open_callback / config.loadable_callback 时，
       注入会直接覆盖游戏回调，拒绝注入。
    返回 (支持, 人类可读原因)；支持时原因恒为空串。
    """
    game_root = Path(game_root)
    sv_path = _find_script_version(game_root)
    if sv_path is None:
        return False, ("缺少 script_version.txt（或 APK 的 x-script_version.txt），"
                       "无法确认引擎版本，已拒绝注入 remap")
    try:
        raw = sv_path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return False, "读取 script_version.txt 失败，已拒绝注入 remap"
    try:
        parsed = ast.literal_eval(raw)
        version = tuple(int(x) for x in parsed)
    except Exception:
        return False, f"无法解析 script_version.txt 内容（{raw!r}），已拒绝注入 remap"
    if version < _MIN_REMAP_VERSION:
        v_show = ".".join(str(x) for x in version)
        return False, f"引擎版本 {v_show} 低于 remap 要求的 8.0.0，已拒绝注入"

    # 回调冲突扫描：明文 .rpy 直接查；编译脚本（rpyc/rpymc）的文本在
    # zlib 压缩槽里，必须解压后再搜（裸字节特征串搜不到）。
    for p in game_root.rglob("*"):
        if not p.is_file():
            continue
        suffix = p.suffix.lower()
        if suffix not in (".rpy", ".rpyc", ".rpymc"):
            continue
        if p.name == REMAP_SCRIPT_NAME or p.name == REMAP_SCRIPT_NAME + "c":
            continue
        if suffix == ".rpy":
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
        else:
            text = read_rpyc_text(p)
        if "file_open_callback" in text or "loadable_callback" in text:
            return False, "检测到游戏自身设置了文件加载回调，remap 可能冲突"
    return True, ""


def parse_remap_mapping(script_text: str) -> tuple[dict[str, str], bool]:
    """从已注入的重映射脚本里把映射表读回来。

    二次运行时用来合并旧映射：只拿新表覆盖写会把旧条目弄丢，
    而旧表里的原文件已被删除，丢了映射 = 图加载不到。（审核修复）
    返回 (映射, 是否解析成功)：任何失败（缺标记/无花括号/JSON 错/
    非 dict）返回 ({}, False)，调用方据此决定是信任旧表还是报警。
    """
    marker = "_renpyslim_remap = "
    idx = script_text.find(marker)
    if idx < 0:
        return {}, False
    brace = script_text.find("{", idx)
    if brace < 0:
        return {}, False
    try:
        obj, _end = json.JSONDecoder().raw_decode(script_text[brace:])
    except ValueError:
        return {}, False
    if not isinstance(obj, dict):
        return {}, False
    return {str(k): str(v) for k, v in obj.items()}, True


REMAP_V2_DATA_NAME = "rtools_remap.json"
# 小表沿用单文件格式，避免为几张图片增加一个必须随包携带的文件。
REMAP_V2_THRESHOLD = 256
_V2_HEADER = "# Auto-generated by RenPySlim (Remap v2)"


def build_remap_v2_files(mapping: dict[str, str], *, dir_rules: dict[str, dict[str, str]] | None = None) -> tuple[str, str]:
    """生成 Remap v2（外置 rtools_remap.json + 固定 <3KB 链式回调脚本）。

    优势：
    - 万级资源映射不再膨胀 .rpy/.rpyc 启动编译；
    - init -999 + init 999 双阶段链式包装，兼容游戏自定义 file_open_callback；
    - 支持 RENPYSLIM_DISABLE_REMAP=1，调用方仍需通过 8.0+ 预检。
    """
    # 键必须小写成正斜杠——与 v1（build_remap_script）同一口径。
    # 引擎在调 file_open_callback 前会把名字 lowercase，v2 若保留
    # "Images/BG.png" 这种混合大小写，查表永远落空：转换后的资源 404，
    # 而游戏“看起来还能启动”，属于最难查的一类。dir_rules 的前缀同理。
    exact = {k.replace("\\", "/").lower(): v.replace("\\", "/")
             for k, v in mapping.items()}
    payload = {
        "schema": 2,
        "dir_rules": {
            k.replace("\\", "/").lower(): {
                str(o).lower(): str(n) for o, n in (v or {}).items()
            }
            for k, v in (dir_rules or {}).items()
        },
        "exact": dict(sorted(exact.items())),
    }
    json_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    script_text = (
        f"{_V2_HEADER}\n"
        "# 请同时保留 rtools_remap.json。完整回滚请恢复原始成品或备份。\n"
        "init -999 python:\n"
        "    import json as _rtools_json, os as _rtools_os, threading as _rtools_thr\n"
        "    _rtools_local = _rtools_thr.local()\n"
        "    _rtools_cfg = {'exact': {}, 'dir_rules': {}}\n"
        "    if _rtools_os.environ.get('RENPYSLIM_DISABLE_REMAP') != '1':\n"
        "        try:\n"
        f"            with renpy.loader.load('{REMAP_V2_DATA_NAME}') as _f:\n"
        "                _rtools_cfg = _rtools_json.loads(_f.read().decode('utf-8'))\n"
        "                if _rtools_cfg.get('schema') != 2:\n"
        "                    _rtools_cfg = {'exact': {}, 'dir_rules': {}}\n"
        "        except Exception:\n"
        "            _rtools_cfg = {'exact': {}, 'dir_rules': {}}\n"
        "    def _rtools_resolve(name):\n"
        "        if not name or _rtools_os.environ.get('RENPYSLIM_DISABLE_REMAP') == '1':\n"
        "            return None\n"
        "        n = name.replace('\\\\', '/').lower()\n"
        "        hit = _rtools_cfg.get('exact', {}).get(n)\n"
        "        if hit:\n"
        "            return hit\n"
        "        for prefix, exts in _rtools_cfg.get('dir_rules', {}).items():\n"
        "            if n.startswith(prefix):\n"
        "                for old_e, new_e in exts.items():\n"
        "                    if n.endswith(old_e):\n"
        "                        return n[:-len(old_e)] + new_e\n"
        "        return None\n"
        "    def _rtools_wrap_callbacks():\n"
        "        prev_open = getattr(config, 'file_open_callback', None)\n"
        "        prev_load = getattr(config, 'loadable_callback', None)\n"
        "        if getattr(prev_open, '_rtools_v2', False):\n"
        "            return\n"
        "        def _open_cb(name):\n"
        "            if getattr(_rtools_local, 'busy', False):\n"
        "                return prev_open(name) if prev_open else None\n"
        "            target = _rtools_resolve(name)\n"
        "            if target:\n"
        "                _rtools_local.busy = True\n"
        "                try:\n"
        "                    loader = getattr(renpy.loader, 'load_core', None) or renpy.loader.load\n"
        "                    return loader(target)\n"
        "                except Exception:\n"
        "                    pass\n"
        "                finally:\n"
        "                    _rtools_local.busy = False\n"
        "            return prev_open(name) if prev_open else None\n"
        "        def _load_cb(name):\n"
        "            target = _rtools_resolve(name)\n"
        "            if target and not getattr(_rtools_local, 'busy', False):\n"
        "                _rtools_local.busy = True\n"
        "                try:\n"
        "                    if renpy.loader.loadable(target):\n"
        "                        return True\n"
        "                except Exception:\n"
        "                    pass\n"
        "                finally:\n"
        "                    _rtools_local.busy = False\n"
        "            return prev_load(name) if prev_load else None\n"
        "        _open_cb._rtools_v2 = True\n"
        "        config.file_open_callback = _open_cb\n"
        "        config.loadable_callback = _load_cb\n"
        "    _rtools_wrap_callbacks()\n"
        "    config.start_callbacks.append(_rtools_wrap_callbacks)\n\n"
        "init 999 python:\n"
        "    _rtools_wrap_callbacks()\n"
    )
    return script_text, json_text


def read_installed_mapping(game: Path) -> tuple[dict[str, str], bool] | None:
    """读回本工具生成的映射。None 表示已有映射不可安全合并，须在转换前停用。"""
    script = game / REMAP_SCRIPT_NAME
    if not script.exists():
        return None if script.with_suffix(".rpyc").exists() else ({}, False)
    try:
        text = script.read_text("utf-8")
        if not text.startswith(_V2_HEADER):
            mapping, ok = parse_remap_mapping(text)
            return (mapping, False) if ok else None
        # 自动写出的表只含精确映射。拒绝吞掉手工目录规则或未知版本的数据。
        data = json.loads((game / REMAP_V2_DATA_NAME).read_text("utf-8"))
        if (not isinstance(data, dict) or data.get("schema") != 2
                or data.get("dir_rules") != {} or not isinstance(data.get("exact"), dict)):
            return None
        mapping = data["exact"]
        if not all(k and isinstance(v, str) and v for k, v in mapping.items()):
            return None
        return mapping, True
    except (OSError, ValueError, RecursionError):
        return None


def build_remap_files(mapping: dict[str, str], *, external_allowed: bool,
                      already_external: bool = False) -> tuple[str, str | None]:
    """成品与 APK 共用格式选择。遇到游戏同名数据文件时保留内嵌格式。"""
    if already_external or (external_allowed and len(mapping) >= REMAP_V2_THRESHOLD):
        return build_remap_v2_files(mapping)
    return build_remap_script(mapping), None


def _replace_text(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_text(text, encoding="utf-8", newline="\n")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def write_remap_files(game: Path, script: str, data: str | None, *, already_external: bool) -> None:
    """先落数据再切换脚本。首次写表独占创建，失败时仅清理自己创建的文件。"""
    sidecar = game / REMAP_V2_DATA_NAME
    created = False
    try:
        if data is not None:
            if already_external:
                _replace_text(sidecar, data)
            else:
                with sidecar.open("x", encoding="utf-8") as f:
                    created = True
                    f.write(data)
        _replace_text(game / REMAP_SCRIPT_NAME, script)
    except BaseException:
        if created:
            sidecar.unlink(missing_ok=True)
        raise
