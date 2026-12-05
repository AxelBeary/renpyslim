"""通用小工具：各处共用的小函数归一到这里，避免复制粘贴。"""
from __future__ import annotations

import os
from pathlib import Path
import unicodedata
from typing import Iterable, Optional


def fmt_size(size: Optional[int]) -> str:
    """把字节数格式成人话体积。None 显示为 —。"""
    if size is None:
        return "—"
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    return f"{size / 1024:.0f} KB"


def safe_join(base: Path, member: str) -> Optional[Path]:
    """把压缩包/封包里的条目名安全地拼到 base 下（防 zip-slip / NUL / 盘符 / 软链逃逸）。

    条目名来自不可信输入：含 NUL、..、绝对路径、盘符或反斜杠穿越的
    一律拒绝（返回 None），由调用方跳过并告警。
    """
    if not member or "\x00" in member:
        return None
    norm = member.replace("\\", "/")
    if norm.startswith("/"):
        return None
    parts = [seg for seg in norm.split("/") if seg and seg != "."]
    if not parts or any(seg == ".." for seg in parts):
        return None
    # 冒号要分两种情况（原注释写"合法文件名里不会出现冒号"，在 POSIX 上是错的）：
    # - **盘符**必须一律拒绝：C:/x、D:x 这种在 Windows 上会被解析成绝对路径，
    #   是 zip-slip 的经典写法，且 Windows 上冒号还意味着 NTFS 备用数据流
    #   （a.txt:b 会写到 a.txt 的隐藏流里）。这条与平台无关，永远拒。
    # - **仅出现在文件名中部的冒号**在 POSIX 上完全合法（"12:30.png"），
    #   以前被一并拒掉属于误杀；只在 Windows 上继续拒。
    if any(":" in seg for seg in parts) and os.name == "nt":
        return None
    # 盘符形态与平台无关地拦住（也是下面 resolve 之前最便宜的一道）
    if len(parts[0]) >= 2 and parts[0][1] == ":":
        return None
    base_res = base.resolve()
    out = base.joinpath(*parts)
    try:
        out.relative_to(base)
        out.resolve().relative_to(base_res)
    except (ValueError, OSError):
        return None
    return out


def find_suffix_clashes(rels: Iterable[str], new_ext: str,
                        existing: Iterable[str] = ()) -> set[str]:
    """找出换后缀转换会撞车的目标，返回撞车目标相对路径集合。

    两种撞车（调用方对这些目标降级为同名压缩）：
    1. 多个源文件换后同名（foo.png 和 foo.jpg 都要变 foo.webp，
       并行转换会互覆，重映射表也会两个键指同一目标）；
    2. 审核修复（高-3/中-33）：转换目标与现存资源同名（含封包内
       资源）——转换会直接覆写既有文件/静默遮蔽封包资源，
       通过 existing 参照集传入全部资源名即可拦截。
    """
    # 比较键用 NFC + casefold：Windows / macOS 文件系统大小写不敏感（且
    # macOS 常以 NFD 存名），Foo.png 与 foo.jpg 都会落到同一个 Foo.webp。
    # 返回值仍保留原始拼写，调用方才能用原始目标路径做成员判断。
    def norm(value: str) -> str:
        return unicodedata.normalize("NFC", value).casefold()

    seen: dict[str, int] = {}
    spellings: dict[str, set[str]] = {}
    targets: set[str] = set()
    for rel in rels:
        target = Path(rel).with_suffix(new_ext).as_posix()
        key = norm(target)
        seen[key] = seen.get(key, 0) + 1
        spellings.setdefault(key, set()).add(target)
        targets.add(target)
    clash_keys = {key for key, n in seen.items() if n > 1}
    if existing:
        existing_keys = {norm(Path(r).as_posix()) for r in existing}
        clash_keys |= {norm(t) for t in targets} & existing_keys
    clashes: set[str] = set()
    for key in clash_keys:
        clashes |= spellings.get(key, set())
    return clashes
