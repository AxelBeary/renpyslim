"""WinGet 安装清单（installer YAML）的窄解析器。

WinGet 仓库的清单是 YAML，但这里只需要读安装器列表里的少量标量字段
（PackageVersion / InstallerType / Architecture / InstallerUrl / InstallerSha256），
不执行任何标签、锚点或嵌套对象构造；结构不符或字段不完整就抛 ManifestError（fail closed）。
这样无需引入 PyYAML 运行时依赖，也不会因为 YAML 的隐式类型转换改变哈希字符串。
"""
from __future__ import annotations

import re


class ManifestError(ValueError):
    """WinGet 清单无法按预期读取或与目标版本/URL 不一致。"""


_FIELDS = ("Architecture", "InstallerUrl", "InstallerSha256", "InstallerType")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\'\"":
        return value[1:-1]
    return value


def _split_key(line: str) -> tuple[str, str] | None:
    if ":" not in line:
        return None
    key, _, value = line.partition(":")
    key = key.strip()
    if not key or " " in key:
        return None
    return key, _unquote(value)


def _scan_installers(text: str) -> tuple[str | None, str | None, list[dict[str, str]]]:
    package_version: str | None = None
    top_installer_type: str | None = None
    installers: list[dict[str, str]] = []
    found_installers = False
    in_installers = False
    item_indent: int | None = None
    field_indent: int | None = None
    current: dict[str, str] | None = None

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))

        if in_installers and (
                (item_indent is not None and indent <= item_indent
                 and not (stripped == "-" or stripped.startswith("- ")))
                or (item_indent is None and indent == 0
                    and not (stripped == "-" or stripped.startswith("- ")))):
            # 已离开 Installers 列表，继续扫后面的顶层键（YAML 键序不固定）。
            in_installers = False
            current = None

        if not in_installers:
            if indent == 0:
                parsed = _split_key(stripped)
                if parsed:
                    key, value = parsed
                    if key == "PackageVersion":
                        package_version = value
                    elif key == "InstallerType":
                        top_installer_type = value.lower()
                    elif key == "Installers" and not found_installers:
                        found_installers = True
                        in_installers = True
            continue

        # 安装器块：列表项 "- Architecture: x64" 或单独 "-" 开始一个条目。
        is_item_start = stripped == "-" or stripped.startswith("- ")
        if is_item_start and (item_indent is None or indent == item_indent):
            if item_indent is None:
                item_indent = indent
            current = {}
            installers.append(current)
            field_indent = None
            rest = stripped[2:].strip() if stripped.startswith("- ") else ""
            if rest:
                parsed = _split_key(rest)
                if parsed and parsed[0] in _FIELDS:
                    current[parsed[0]] = parsed[1]
                    field_indent = item_indent + 2
            continue

        if current is None:
            continue
        parsed = _split_key(stripped)
        if parsed is None:
            continue
        key, value = parsed
        if key not in _FIELDS:
            continue
        if field_indent is None:
            field_indent = indent
        if indent != field_indent:
            continue  # 嵌套对象里的同名字段不当作安装器字段
        current[key] = value

    if not found_installers:
        raise ManifestError("找不到 Installers 列表")
    return package_version, top_installer_type, installers


def find_x64_zip_installer(text: str, expected_version: str,
                           expected_url: str) -> str:
    """返回唯一匹配的 x64 zip 安装项 SHA-256；不匹配或歧义都抛 ManifestError。"""
    version, top_type, installers = _scan_installers(text)
    if not version:
        raise ManifestError("清单缺少 PackageVersion")
    if version != expected_version:
        raise ManifestError("清单 PackageVersion 与目标版本不一致")
    hashes: list[str] = []
    for item in installers:
        if (item.get("Architecture") or "").strip().lower() != "x64":
            continue
        if (item.get("InstallerUrl") or "").strip() != expected_url:
            continue
        item_type = (item.get("InstallerType") or top_type or "").strip().lower()
        if item_type != "zip":
            raise ManifestError("x64 安装项不是 zip")
        digest = (item.get("InstallerSha256") or "").strip().lower()
        if not _SHA256.match(digest):
            raise ManifestError("x64 安装项缺少有效的 SHA-256")
        hashes.append(digest)
    if not hashes:
        raise ManifestError("清单里没有与目标 URL 匹配的 x64 安装项")
    if len(set(hashes)) != 1:
        raise ManifestError("清单里存在多个互相冲突的 x64 安装项哈希")
    return hashes[0]
