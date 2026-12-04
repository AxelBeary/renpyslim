"""词法安全 + Python AST + pickletools 零执行混合扫描引擎。

职责：
1. 识别 Live2D (.model3.json) 与 Spine (.atlas) 引用的纹理图集，返回禁止改名/缩放的保护集合；
2. 零执行提取 .rpyc 字节码中的字符串常量池（基于 pickletools.genops，无反序列化 RCE 风险）；
3. 词法安全扫描 .rpy/.py 中的动态模板（config.auto_voice、imagebutton auto、Movie side_mask、renpy.list_files）。
"""
from __future__ import annotations

import ast
import json
import pickletools
import re
import zlib
from pathlib import Path


def find_protected_external_textures(game_dir: str | Path) -> set[str]:
    """扫描 Live2D (.model3.json) 与 Spine (.atlas) 清单，返回禁止改名/有损/缩放的相对路径集合。"""
    gdir = Path(game_dir)
    protected: set[str] = set()

    # Live2D Cubism 3/4: *.model3.json -> FileReferences.Textures
    for m3 in gdir.rglob("*.model3.json"):
        try:
            data = json.loads(m3.read_text(encoding="utf-8", errors="replace"))
            textures = data.get("FileReferences", {}).get("Textures", [])
            for tex in textures:
                if isinstance(tex, str):
                    tp = (m3.parent / tex).resolve()
                    try:
                        protected.add(tp.relative_to(gdir.resolve()).as_posix())
                    except ValueError:
                        pass
        except Exception:
            continue

    # Spine: *.atlas 中非缩进且带图片后缀的行即为纹理页名
    for atlas in gdir.rglob("*.atlas"):
        try:
            for line in atlas.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.strip()
                if s and not line.startswith((" ", "\t")) and ":" not in s:
                    if Path(s).suffix.lower() in (".png", ".webp", ".jpg", ".jpeg"):
                        tp = (atlas.parent / s).resolve()
                        try:
                            protected.add(tp.relative_to(gdir.resolve()).as_posix())
                        except ValueError:
                            pass
        except Exception:
            continue

    return protected


def extract_rpyc_strings_safe(rpyc_bytes: bytes, *, max_uncompressed: int = 32 * 1024 * 1024) -> list[str]:
    """零执行提取 .rpyc 字节码字符串常量（基于 pickletools.genops，不执行任何反序列化）。"""
    if not rpyc_bytes:
        return []
    payloads: list[bytes] = []
    if rpyc_bytes.startswith(b"RENPY RPC2"):
        import struct
        pos = 10
        while pos + 12 <= len(rpyc_bytes):
            slot, start, length = struct.unpack("<III", rpyc_bytes[pos:pos + 12])
            pos += 12
            if slot == 0:
                break
            if 0 <= start and start + length <= len(rpyc_bytes):
                payloads.append(rpyc_bytes[start:start + length])
    else:
        payloads.append(rpyc_bytes)

    strings: list[str] = []
    for raw in payloads:
        try:
            dc = zlib.decompressobj()
            buf = dc.decompress(raw, max_uncompressed + 1)
            if len(buf) > max_uncompressed or dc.unconsumed_tail:
                continue
        except zlib.error:
            continue
        try:
            for op, arg, _pos in pickletools.genops(buf):
                if op.name in ("SHORT_BINUNICODE", "BINUNICODE", "UNICODE", "BINUNICODE8") and isinstance(arg, str):
                    strings.append(arg)
        except Exception:
            continue
    return strings


def scan_script_patterns(game_dir: str | Path) -> dict:
    """词法安全扫描脚本中的动态模式：auto_voice、imagebutton auto、side_mask、list_files。"""
    gdir = Path(game_dir)
    auto_voice: list[str] = []
    auto_templates: list[str] = []
    uses_list_files = False
    side_mask_movies: list[str] = []

    re_av = re.compile(r'config\.auto_voice\s*=\s*["\']([^"\']+)["\']')
    re_ib = re.compile(r'auto\s+["\']([^"\']*%s[^"\']*)["\']')
    re_sm = re.compile(r'Movie\([^)]*side_mask\s*=\s*True', re.S)

    for fp in gdir.rglob("*.rpy"):
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        clean_lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
        clean = "\n".join(clean_lines)
        auto_voice.extend(re_av.findall(clean))
        auto_templates.extend(re_ib.findall(clean))
        if "renpy.list_files" in clean:
            uses_list_files = True
        if re_sm.search(clean):
            side_mask_movies.append(fp.relative_to(gdir).as_posix())

    for fp in gdir.rglob("*.py"):
        try:
            tree = ast.parse(fp.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "list_files":
                uses_list_files = True

    return {
        "auto_voice": sorted(set(auto_voice)),
        "auto_templates": sorted(set(auto_templates)),
        "uses_list_files": uses_list_files,
        "side_mask_files": sorted(set(side_mask_movies)),
        "protected_textures": sorted(find_protected_external_textures(gdir)),
    }
