"""CI/CD 体积预算闸门与分析摘要（Markdown）生成器。

供无头 CLI 的 `analyze` 子命令调用：
1. evaluate_analyze_gates：按预算/缺字/大小写错配规则评估只读分析结果；
2. render_markdown_summary：把分析结果与闸门结论渲染为安全的 GFM Markdown；
3. write_markdown_summary：原子写入指定路径（UTF-8 无 BOM）。
"""
from __future__ import annotations

import math
import os
import uuid
from pathlib import Path
from typing import Any

from .utils import fmt_size

_MIB = 1024 * 1024
_MISSING_GLYPH_SAMPLE_CAP = 50
_KIND_LABELS: tuple[tuple[str, str], ...] = (
    ("image", "图片"),
    ("audio", "音频"),
    ("video", "视频"),
    ("font", "字体"),
    ("other", "其他"),
)
_STATUS_LABELS: dict[str, str] = {
    "pass": "✅ 通过",
    "fail": "❌ 未通过",
    "skipped": "⏭️ 跳过",
}


def _md_cell(value: object) -> str:
    """转义 Markdown 表格单元格中的控制字符、链接/图片语法与 HTML 尖括号。"""
    text = str(value).replace("\r", " ").replace("\n", " ")
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("`", "\\`")
    )


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    return 0


def _fmt_glyph_count(count: int) -> str:
    return f"{count}+" if count >= _MISSING_GLYPH_SAMPLE_CAP else str(count)


def _collect_kind_stats(entries: list[Any]) -> tuple[dict[str, dict[str, int]], int, int]:
    stats: dict[str, dict[str, int]] = {
        k: {"count": 0, "size": 0, "est_saving": 0} for k, _ in _KIND_LABELS
    }
    total_size = 0
    total_saving = 0
    for item in entries:
        if not isinstance(item, dict):
            continue
        asset = _as_dict(item.get("asset"))
        raw_kind = str(asset.get("kind") or "other")
        kind = raw_kind if raw_kind in stats else "other"
        size = max(0, _as_int(asset.get("size")))
        saving = max(0, _as_int(item.get("est_saving")))
        stats[kind]["count"] += 1
        stats[kind]["size"] += size
        stats[kind]["est_saving"] += saving
        total_size += size
        total_saving += saving
    return stats, total_size, total_saving


def _missing_glyph_counts(report: dict[str, Any]) -> dict[str, int]:
    mg = report.get("missing_glyphs")
    if not isinstance(mg, dict):
        return {}
    counts: dict[str, int] = {}
    for key, val in mg.items():
        if isinstance(val, list) and val:
            counts[str(key)] = len(val)
    return counts


def _unreadable_fonts(report: dict[str, Any]) -> list[str]:
    raw = report.get("unreadable_fonts")
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if item]


def _case_mismatch_total(report: dict[str, Any]) -> tuple[list[Any], int]:
    cm_raw = report.get("case_mismatches")
    items = cm_raw if isinstance(cm_raw, list) else []
    total = max(len(items), _as_int(report.get("case_mismatch_total")))
    return items, total


def evaluate_analyze_gates(
    payload: dict[str, Any],
    *,
    max_total_mb: float | None = None,
    fail_on_missing_glyphs: bool = False,
    fail_on_case_mismatch: bool = False,
) -> dict[str, Any]:
    """根据分析结果评估 CI 闸门，返回 passed / checks / failures。"""
    report = _as_dict(payload.get("report"))
    apk_raw = payload.get("apk")
    apk_info = apk_raw if isinstance(apk_raw, dict) else None
    mode = str(report.get("mode") or payload.get("mode") or ("apk" if apk_info else ""))

    checks: list[dict[str, Any]] = []
    failures: list[str] = []

    if max_total_mb is not None:
        if apk_info is not None and apk_info.get("apk_size") is not None:
            actual_bytes = max(0, _as_int(apk_info.get("apk_size")))
            metric_label = "APK 体积"
        else:
            actual_bytes = max(0, _as_int(report.get("total_size")))
            metric_label = "资源总体积"
        scaled = max_total_mb * _MIB
        actual_mb = round(actual_bytes / _MIB, 2)
        if math.isfinite(scaled):
            budget_bytes: int | None = int(round(scaled))
            passed = actual_bytes <= budget_bytes
            if passed:
                detail = f"{metric_label} {actual_mb:.2f} MB <= {max_total_mb:g} MB"
            else:
                detail = (
                    f"{metric_label} {actual_mb:.2f} MB（{actual_bytes} B）"
                    f"超过预算 {max_total_mb:g} MB（{budget_bytes} B）"
                )
                failures.append(detail)
        else:
            budget_bytes = None
            passed = True
            detail = f"{metric_label} {actual_mb:.2f} MB <= {max_total_mb:g} MB（预算超出字节整数表示上限，视为通过）"
        checks.append({
            "name": "max_total_mb",
            "status": "pass" if passed else "fail",
            "actual_bytes": actual_bytes,
            "budget_bytes": budget_bytes,
            "actual_mb": actual_mb,
            "max_total_mb": max_total_mb,
            "detail": detail,
        })

    if fail_on_missing_glyphs:
        if mode != "project":
            checks.append({
                "name": "missing_glyphs",
                "status": "skipped",
                "detail": "仅工程（project）模式执行缺字检查，当前模式已跳过",
            })
        else:
            counts = _missing_glyph_counts(report)
            unreadable = _unreadable_fonts(report)
            if counts or unreadable:
                parts: list[str] = []
                if counts:
                    samples = "、".join(
                        f"{k}（{_fmt_glyph_count(v)}）"
                        for k, v in list(counts.items())[:3]
                    )
                    parts.append(f"检测到 {len(counts)} 个字体存在缺字：{samples}")
                if unreadable:
                    u_samples = "、".join(unreadable[:3])
                    parts.append(f"有 {len(unreadable)} 个字体无法解析：{u_samples}")
                detail = "；".join(parts)
                failures.append(detail)
                check_item: dict[str, Any] = {
                    "name": "missing_glyphs",
                    "status": "fail",
                    "fonts": len(counts),
                    "detail": detail,
                }
                if unreadable:
                    check_item["unreadable_fonts"] = unreadable
                checks.append(check_item)
            else:
                checks.append({
                    "name": "missing_glyphs",
                    "status": "pass",
                    "fonts": 0,
                    "detail": "未发现字体缺字",
                })

    if fail_on_case_mismatch:
        if mode != "project":
            checks.append({
                "name": "case_mismatch",
                "status": "skipped",
                "detail": "仅工程（project）模式执行大小写一致性检查，当前模式已跳过",
            })
        else:
            items, total = _case_mismatch_total(report)
            if total > 0:
                sample_parts: list[str] = []
                for entry in items[:3]:
                    if isinstance(entry, dict):
                        ref = str(entry.get("ref") or "")
                        actual = str(entry.get("actual") or "")
                        sample_parts.append(f"{ref} ≠ {actual}")
                samples = "、".join(p for p in sample_parts if p)
                detail = f"检测到 {total} 处引用大小写不一致：{samples}"
                failures.append(detail)
                checks.append({
                    "name": "case_mismatch",
                    "status": "fail",
                    "count": total,
                    "detail": detail,
                })
            else:
                checks.append({
                    "name": "case_mismatch",
                    "status": "pass",
                    "count": 0,
                    "detail": "未发现引用大小写不一致",
                })

    return {
        "passed": len(failures) == 0,
        "checks": checks,
        "failures": failures,
    }


def render_markdown_summary(
    payload: dict[str, Any],
    gate: dict[str, Any] | None = None,
    *,
    title: str = "",
) -> str:
    """将分析报告与可选闸门结果渲染为转义安全的 GFM Markdown 摘要。"""
    report = _as_dict(payload.get("report"))
    apk_raw = payload.get("apk")
    apk_info = apk_raw if isinstance(apk_raw, dict) else None
    mode = str(report.get("mode") or payload.get("mode") or ("apk" if apk_info else "unknown"))
    entries_raw = report.get("entries")
    entries = entries_raw if isinstance(entries_raw, list) else []
    kind_stats, entry_total_size, entry_total_saving = _collect_kind_stats(entries)

    if apk_info is not None and apk_info.get("apk_size") is not None:
        total_size = max(0, _as_int(apk_info.get("apk_size")))
        total_label = "APK 体积"
    else:
        total_size = max(0, _as_int(report.get("total_size")))
        total_label = "资源总体积"

    heading = "## RenPySlim 分析摘要"
    if title:
        heading = f"{heading} — {_md_cell(title)}"
    lines: list[str] = [heading, ""]

    lines.extend([
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 模式 | `{_md_cell(mode)}` |",
        f"| {total_label} | {_md_cell(fmt_size(total_size))}（{total_size / _MIB:.2f} MB） |",
    ])
    if apk_info is not None:
        opt_size = max(0, _as_int(apk_info.get("size")))
        est_norm = max(0, _as_int(apk_info.get("est_saving")))
        est_remap = max(0, _as_int(apk_info.get("est_saving_remap")))
        lines.append(f"| 可优化资源体积 | {_md_cell(fmt_size(opt_size))} |")
        lines.append(
            f"| 预计可省（常规 / 重映射） | {_md_cell(fmt_size(est_norm))} / {_md_cell(fmt_size(est_remap))} |"
        )
    else:
        lines.append(f"| 预计可省 | {_md_cell(fmt_size(entry_total_saving))} |")

    lines.append(f"| 资源条目数 | {len(entries)} |")
    langs_raw = report.get("languages")
    langs = [str(x) for x in langs_raw] if isinstance(langs_raw, list) else []
    lines.append(f"| 检测语言 | {_md_cell(', '.join(langs) if langs else '无')} |")
    if report.get("charset_size") is not None:
        lines.append(f"| 字符集大小 | {_as_int(report.get('charset_size'))} |")

    mg_counts = _missing_glyph_counts(report)
    unreadable = _unreadable_fonts(report)
    case_mismatches, cm_total = _case_mismatch_total(report)
    if mode == "project":
        lines.append(f"| 缺字字体数 | {len(mg_counts)} |")
        if unreadable:
            lines.append(f"| 无法解析字体数 | {len(unreadable)} |")
        lines.append(f"| 大小写错配数 | {cm_total} |")

    if gate is not None:
        checks_raw = gate.get("checks")
        checks = checks_raw if isinstance(checks_raw, list) else []
        if checks:
            lines.extend(["", "### CI 闸门结果", "", "| 闸门 | 状态 | 说明 |", "|---|---|---|"])
            for chk in checks:
                if not isinstance(chk, dict):
                    continue
                name = _md_cell(chk.get("name") or "")
                status_key = str(chk.get("status") or "")
                status = _STATUS_LABELS.get(status_key, _md_cell(status_key))
                detail = _md_cell(chk.get("detail") or "")
                lines.append(f"| `{name}` | {status} | {detail} |")

    if entries:
        lines.extend([
            "",
            "### 资源分布",
            "",
            "| 类型 | 件数 | 体积 | 占比 | 预计可省 |",
            "|---|---:|---:|---:|---:|",
        ])
        for kind, label in _KIND_LABELS:
            st = kind_stats[kind]
            if st["count"] == 0:
                continue
            pct = (st["size"] / entry_total_size * 100.0) if entry_total_size > 0 else 0.0
            lines.append(
                f"| {label} | {st['count']} | {_md_cell(fmt_size(st['size']))} | "
                f"{pct:.1f}% | {_md_cell(fmt_size(st['est_saving']))} |"
            )

    if mg_counts:
        mg_dict = _as_dict(report.get("missing_glyphs"))
        lines.extend(["", "### 缺字明细", "", "| 字体 | 缺字数 | 示例 |", "|---|---:|---|"])
        for font_rel, count in list(mg_counts.items())[:10]:
            chars_val = mg_dict.get(font_rel)
            sample = "".join(str(c) for c in chars_val[:12]) if isinstance(chars_val, list) else ""
            lines.append(f"| `{_md_cell(font_rel)}` | {_fmt_glyph_count(count)} | {_md_cell(sample)} |")

    if unreadable:
        lines.extend(["", "### 无法解析的字体", ""])
        for font_rel in unreadable[:10]:
            lines.append(f"- `{_md_cell(font_rel)}`")

    if case_mismatches:
        lines.extend(["", "### 大小写错配明细", "", "| 引用 | 磁盘文件 | 位置 |", "|---|---|---|"])
        for item in case_mismatches[:10]:
            if not isinstance(item, dict):
                continue
            ref = _md_cell(item.get("ref") or "")
            actual = _md_cell(item.get("actual") or "")
            script = str(item.get("script") or "")
            line_no = _as_int(item.get("line"))
            loc = _md_cell(f"{script}:{line_no}" if script and line_no else script)
            lines.append(f"| `{ref}` | `{actual}` | `{loc}` |")

    warns_raw = report.get("warnings")
    warnings = [w for w in warns_raw if w] if isinstance(warns_raw, list) else []
    if warnings:
        lines.extend(["", "### 警告提示", ""])
        for w in warnings[:15]:
            lines.append(f"- {_md_cell(w)}")

    return "\n".join(lines) + "\n"


def write_markdown_summary(path: str | Path, content: str) -> str:
    """以 UTF-8 原子写入 Markdown 摘要文件并返回绝对路径。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex}.rtools.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return str(target.resolve())
