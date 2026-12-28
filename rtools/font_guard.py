"""图标/符号字体的识别、字形画像与瘦身后审计。

现场案例（《青芽季遇》tabler-icons.ttf）：图标码位（U+F93F/U+EAE4 等）
没进字符集时，fontTools 子集化会把 5,469 个字形的图标字体剃成 7 个全角标点，
整排按钮图标空白。这里集中三件事，工程/成品/APK/独立字体工具共用：
1. 字形画像：cmap 总数、私用区（PUA）与图标/符号码位计数；
2. 判定图标/符号字体：PUA/兼容表意符/符号占主导，或经 displayable 的
   font 属性引用且几乎不覆盖游戏文本；
3. 瘦身结果核对：字形大减或 PUA/图标码位被删时产出明确告警，
   并生成可写进报告的 before/after 审计条目。
"""
from __future__ import annotations

import unicodedata

# 私用区（BMP / Plane 15 / Plane 16）：图标字体最常见的映射区段
_PUA_RANGES = ((0xE000, 0xF8FF), (0xF0000, 0xFFFFD), (0x100000, 0x10FFFD))
# 再并入 CJK 兼容表意文字：Tabler Icons 等把大量图标放在 U+F900–U+FAFF，
# 不能只认 PUA。正常 CJK 字体里这段占比很低，不会误伤。
_ICON_RANGES = _PUA_RANGES + ((0xF900, 0xFAFF), (0x2F800, 0x2FA1F))

# 判定阈值：至少 16 个图标码位且占 cmap 25% 以上；
# 极小字体（非图标码位 ≤8）只要图标占 25% 就按图标字体保护，
# 避免测试夹具或精简图标字体因为总字数少而漏判。
ICON_MIN_GLYPHS = 16
ICON_MIN_RATIO = 0.25
ICON_TINY_NON_ICON_MAX = 8
# 符号字体：至少 16 个 Unicode 符号（So/Sm/Sk/Sc），且与图标码位合计过半
SYMBOL_MIN_GLYPHS = 16
SYMBOL_MIN_RATIO = 0.50
# displayable 的 font 属性引用且几乎不覆盖扫描文本 → 疑似图标/符号字体
DISPLAYABLE_COVERAGE_MAX = 128
DISPLAYABLE_COVERAGE_RATIO = 0.05
# 瘦身后保留字形骤减告警门槛：原 cmap ≥256 且保留不足 5%
DRASTIC_DROP_MIN_GLYPHS = 256
DRASTIC_DROP_RATIO = 0.05


def is_pua_codepoint(cp: int) -> bool:
    """是否为私用区码位（BMP / Plane 15 / Plane 16）。"""
    return any(lo <= cp <= hi for lo, hi in _PUA_RANGES)


def is_icon_codepoint(cp: int) -> bool:
    """是否为图标字体常用码位（私用区 + CJK 兼容表意文字）。"""
    return any(lo <= cp <= hi for lo, hi in _ICON_RANGES)


def profile_font(font) -> dict:
    """统计一个已打开 TTFont 的 cmap 画像（只读，不修改字体）。"""
    cmap = font.getBestCmap() or {}
    pua = icon = symbols = letters = 0
    for cp in cmap:
        if is_pua_codepoint(cp):
            pua += 1
        if is_icon_codepoint(cp):
            icon += 1
        try:
            cat = unicodedata.category(chr(cp))
        except (ValueError, TypeError):
            cat = "Cn"
        if cat.startswith("S"):
            symbols += 1
        elif cat.startswith("L"):
            letters += 1
    return {"total": len(cmap), "pua": pua, "icon": icon,
            "symbols": symbols, "letters": letters}


def profile_path(path: str) -> dict | None:
    """打开字体文件取 cmap 画像；读取失败返回 None（不阻断流程）。"""
    from fontTools.ttLib import TTFont
    font = None
    try:
        font = TTFont(path, fontNumber=0, lazy=True)
        return profile_font(font)
    except Exception:
        return None
    finally:
        if font is not None:
            try:
                font.close()
            except Exception:
                pass


def _icon_profile_reason(profile: dict) -> str:
    """仅按 cmap 画像判断图标/符号字体，返回原因码或空串。"""
    total = profile.get("total") or 0
    if total <= 0:
        return ""
    icon = profile.get("icon") or 0
    symbols = profile.get("symbols") or 0
    if icon and icon / total >= ICON_MIN_RATIO:
        if icon >= ICON_MIN_GLYPHS or (total - icon) <= ICON_TINY_NON_ICON_MAX:
            return "icon_glyphs"
    if symbols >= SYMBOL_MIN_GLYPHS and (symbols + icon) / total >= SYMBOL_MIN_RATIO:
        return "symbol_glyphs"
    return ""


def classify_font(path: str, *, rel: str = "", ref_index=None,
                  scanned_chars=None) -> tuple[bool, str, dict | None]:
    """判定一个字体是否应按图标/符号字体保护。

    返回 (是否保护, 原因码, cmap 画像)。原因码：icon_glyphs / symbol_glyphs /
    displayable_font_attr；空串表示普通文本字体，可按字符集瘦身。
    """
    from fontTools.ttLib import TTFont
    font = None
    try:
        font = TTFont(path, fontNumber=0, lazy=True)
        cmap = font.getBestCmap() or {}
        profile = profile_font(font)
        if profile.get("total"):
            reason = _icon_profile_reason(profile)
            if reason:
                return True, reason, profile
            if ref_index is not None and scanned_chars and cmap:
                # 主要经 displayable 的 font 属性引用（screen 的 font "x" /
                # Text(..., font="x")），且扫描到的游戏字符几乎都不在字体里：
                # 正常文本字体应覆盖大部分正文；覆盖极少说明它是图标/符号用途。
                try:
                    attr_refs = ref_index.font_attr_ref_count(rel)
                except Exception:
                    attr_refs = 0
                if attr_refs > 0:
                    hits = sum(1 for c in scanned_chars if ord(c) in cmap)
                    ratio = hits / max(1, len(scanned_chars))
                    if (hits <= DISPLAYABLE_COVERAGE_MAX
                            and ratio <= DISPLAYABLE_COVERAGE_RATIO):
                        return True, "displayable_font_attr", profile
        return False, "", profile
    except Exception:
        return False, "", None
    finally:
        if font is not None:
            try:
                font.close()
            except Exception:
                pass


def audit_entry(mode: str, reason: str, before: dict | None,
                after: dict | None = None) -> dict:
    """生成报告里的字体字形审计条目（前后对比）。"""
    before = before or {}
    after = after or before
    return {
        "mode": mode,
        "reason": reason,
        "glyphs_before": before.get("total"),
        "glyphs_after": after.get("total"),
        "icon_glyphs_before": before.get("icon"),
        "icon_glyphs_after": after.get("icon"),
        "pua_glyphs_before": before.get("pua"),
        "pua_glyphs_after": after.get("pua"),
    }


def subset_audit_entry(mode: str, res: dict) -> dict:
    """由 subset_font 的返回结果生成审计条目。"""
    return {
        "mode": mode,
        "reason": "subset",
        "glyphs_before": res.get("glyphs_before"),
        "glyphs_after": res.get("glyphs_after"),
        "icon_glyphs_before": res.get("icon_glyphs_before"),
        "icon_glyphs_after": res.get("icon_glyphs_after"),
        "pua_glyphs_before": res.get("pua_glyphs_before"),
        "pua_glyphs_after": res.get("pua_glyphs_after"),
    }


def subset_result_warnings(rel: str, res: dict) -> list[str]:
    """核对一次成功子集化的前后结果，返回必须明确报出的告警。"""
    warnings: list[str] = []
    gb, ga = res.get("glyphs_before"), res.get("glyphs_after")
    icon_b, icon_a = res.get("icon_glyphs_before"), res.get("icon_glyphs_after")
    pua_b, pua_a = res.get("pua_glyphs_before"), res.get("pua_glyphs_after")
    if pua_b and pua_a is not None and pua_a < pua_b:
        warnings.append(
            f"{rel}：字体瘦身删除了 {pua_b - pua_a} 个图标/私用区码位"
            f"（PUA 原有 {pua_b} 个，保留 {pua_a} 个）。"
            "界面若用到这些图标会显示空白；请确认，或把该字体写进 renpyslim.toml "
            "的 exclude 列表、或加 --no-font-subset 跳过字体瘦身。")
    elif (icon_b and icon_a is not None and icon_a < icon_b
          and gb and icon_b / gb >= ICON_MIN_RATIO):
        # 只有图标占比高的字体才把 CJK 兼容表意符的删除当图标丢失报；
        # 普通 CJK 正文自带少量兼容表意符，瘦身删掉它们是正常现象。
        warnings.append(
            f"{rel}：字体瘦身删除了 {icon_b - icon_a} 个图标/兼容表意符码位"
            f"（原有 {icon_b} 个，保留 {icon_a} 个）。"
            "界面若用到这些图标会显示空白；请确认，或把该字体写进 renpyslim.toml "
            "的 exclude 列表、或加 --no-font-subset 跳过字体瘦身。")
    if (gb and ga is not None and gb >= DRASTIC_DROP_MIN_GLYPHS
            and ga <= gb * DRASTIC_DROP_RATIO):
        warnings.append(
            f"{rel}：字体保留字形数大幅减少（{gb} -> {ga}，仅保留 "
            f"{ga / gb:.1%}），请确认被删字形确实未被游戏使用；"
            "如该字体用于图标或动态拼字，请在 renpyslim.toml 中排除或加 --no-font-subset。")
    return warnings


def preserve_warning(rel: str, reason: str, profile: dict | None) -> str:
    """图标/符号字体被保护（跳过瘦身）时的说明文案。"""
    profile = profile or {}
    total = profile.get("total") or 0
    if reason == "displayable_font_attr":
        return (f"{rel}：该字体主要通过 displayable 的 font 属性引用且几乎不覆盖游戏文本，"
                f"已按图标/符号字体保护、跳过字体瘦身，保留全部 {total} 个字形。")
    if reason == "symbol_glyphs":
        count = profile.get("symbols") or 0
        label = "符号码位"
    else:
        count = profile.get("icon") or 0
        label = "图标/私用区码位"
    pct = (count / total) if total else 0.0
    return (f"{rel}：检测到图标/符号字体（{label} {count} 个，占字体码位 {pct:.0%}），"
            f"已跳过字体瘦身并保留全部 {total} 个字形，避免图标被删导致界面空白。")
