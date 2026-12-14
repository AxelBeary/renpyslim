"""离线单文件 HTML 瘦身前后差异审计报告生成器（零外部 CDN 依赖）。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .utils import fmt_size


def generate_html_report(summary: dict[str, Any], out_path: str | Path) -> str:
    """把优化前后的体积、分类型节省、官方 lint 与改动明细渲染为单文件离线 HTML 报告。"""
    title = html.escape(str(summary.get("title") or "RenPySlim 瘦身审计报告"))
    old_total = int(summary.get("old_bytes", 0) or 0)
    new_total = int(summary.get("new_bytes", 0) or 0)
    saved = max(0, old_total - new_total)
    pct = (saved / old_total * 100.0) if old_total > 0 else 0.0
    keep_pct = max(0.0, min(100.0, 100.0 - pct))
    mode = html.escape(str(summary.get("mode") or ""))
    preset = html.escape(str(summary.get("preset") or ""))
    lint = summary.get("lint") if isinstance(summary.get("lint"), dict) else None
    saved_by_kind = (summary.get("saved_by_kind")
                     if isinstance(summary.get("saved_by_kind"), dict) else {})
    warnings = summary.get("warnings") if isinstance(summary.get("warnings"), list) else []

    kind_meta = (
        ("image", "图片", "#d97706"),
        ("audio", "音频", "#16a34a"),
        ("video", "视频", "#2563eb"),
        ("font", "字体", "#7c3aed"),
        ("other", "其他/清理", "#64748b"),
    )
    kind_total = sum(max(0, int(saved_by_kind.get(k, 0) or 0)) for k, _, _ in kind_meta)
    kind_bar_html = ""
    if kind_total > 0:
        segs = []
        legs = []
        for k, label, color in kind_meta:
            val = int(saved_by_kind.get(k, 0) or 0)
            if val <= 0:
                continue
            wpct = val / kind_total * 100.0
            segs.append(f'<span style="width:{wpct:.2f}%;background:{color}" title="{label}: {html.escape(fmt_size(val))}"></span>')
            legs.append(f'<span class="leg"><i style="background:{color}"></i>{label} {html.escape(fmt_size(val))} ({wpct:.1f}%)</span>')
        kind_bar_html = (
            '<h2>分类型节省构成</h2>'
            f'<div class="stack">{"".join(segs)}</div>'
            f'<div class="legend">{"".join(legs)}</div>'
        )

    lint_card = ""
    if lint and lint.get("ran"):
        ok_cls = "ok" if lint.get("ok") else "warn"
        ok_txt = "通过" if lint.get("ok") else "发现提示"
        lint_card = (
            f'<div class="card {ok_cls}"><div>官方 Lint 验证</div>'
            f'<div class="num">{ok_txt}</div>'
            f'<div class="sub">{html.escape(str(lint.get("summary") or ""))}</div></div>'
        )

    meta_pills = "".join(
        f'<span class="pill">{html.escape(v)}</span>'
        for v in (f"模式: {mode}" if mode else "", f"档位: {preset}" if preset else "")
        if v
    )

    warn_html = ""
    if warnings:
        items = "".join(f"<li>{html.escape(str(w))}</li>" for w in warnings[:20])
        warn_html = f'<div class="warnbox"><b>注意事项（{len(warnings)}）</b><ul>{items}</ul></div>'

    rows_html = []
    for item in (summary.get("top_changes") or [])[:30]:
        src = html.escape(str(item.get("src", "")))
        action = html.escape(str(item.get("action", "")))
        b_old = int(item.get("old_size", 0) or 0)
        b_new = int(item.get("new_size", 0) or 0)
        delta = max(0, b_old - b_new)
        row_pct = (delta / b_old * 100.0) if b_old > 0 else 0.0
        rows_html.append(
            f"<tr><td><code>{src}</code></td><td><span class='tag'>{action}</span></td>"
            f"<td>{html.escape(fmt_size(b_old))}</td>"
            f"<td>{html.escape(fmt_size(b_new))}</td>"
            f"<td class='saved'>-{html.escape(fmt_size(delta))} ({row_pct:.0f}%)</td></tr>"
        )
    table_body = "\n".join(rows_html) or '<tr><td colspan="5">无改动明细</td></tr>'

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; font-family: system-ui, -apple-system, sans-serif;
  --bg: #ffffff; --fg: #1f2328; --muted: #64748b; --bd: #cbd5e1; --card: #f8fafc;
  --ok: #16a34a; --warn: #d97706; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg: #0f1115; --fg: #e2e8f0; --muted: #94a3b8; --bd: #2a3140; --card: #171a21; }}
}}
body {{ max-width: 1020px; margin: 24px auto; padding: 0 18px 40px; line-height: 1.6;
  background: var(--bg); color: var(--fg); }}
h1 {{ margin-bottom: 6px; }}
.pills {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }}
.pill {{ font-size: 12px; padding: 2px 10px; border-radius: 999px; background: var(--card); border: 1px solid var(--bd); color: var(--muted); }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 16px 0; }}
.card {{ border: 1px solid var(--bd); background: var(--card); border-radius: 12px; padding: 14px; }}
.card.ok {{ border-color: var(--ok); }}
.card.warn {{ border-color: var(--warn); }}
.num {{ font-size: 1.45rem; font-weight: 700; margin-top: 2px; }}
.sub {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
.bar, .stack {{ display: flex; height: 14px; border-radius: 999px; background: var(--bd); overflow: hidden; margin: 12px 0; }}
.bar > span {{ display: block; height: 100%; background: var(--ok); width: {keep_pct:.1f}%; }}
.stack > span {{ display: block; height: 100%; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 8px 16px; font-size: 13px; color: var(--muted); margin-bottom: 16px; }}
.leg {{ display: inline-flex; align-items: center; gap: 6px; }}
.leg i {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
.warnbox {{ border: 1px solid var(--warn); background: var(--card); border-radius: 12px; padding: 12px 16px; margin: 16px 0; font-size: 0.9rem; }}
.warnbox ul {{ margin: 6px 0 0 18px; padding: 0; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 0.9rem; }}
th, td {{ border-bottom: 1px solid var(--bd); text-align: left; padding: 8px 6px; }}
code {{ word-break: break-all; font-size: 0.85em; }}
.tag {{ display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; background: var(--card); border: 1px solid var(--bd); }}
.saved {{ color: var(--ok); font-weight: 600; white-space: nowrap; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="pills">{meta_pills}</div>
<div class="grid">
  <div class="card"><div>瘦身前体积</div><div class="num">{html.escape(fmt_size(old_total))}</div></div>
  <div class="card"><div>瘦身后体积</div><div class="num">{html.escape(fmt_size(new_total))}</div></div>
  <div class="card ok"><div>累计节省</div><div class="num">-{html.escape(fmt_size(saved))} ({pct:.1f}%)</div></div>
  {lint_card}
</div>
<div class="bar" title="瘦身后剩余占比 {keep_pct:.1f}%"><span></span></div>
{kind_bar_html}
{warn_html}
<h2>Top 体积节省明细</h2>
<table>
  <thead><tr><th>资源路径</th><th>操作</th><th>原体积</th><th>新体积</th><th>节省</th></tr></thead>
  <tbody>{table_body}</tbody>
</table>
</body>
</html>
"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8", newline="\n")
    return str(out)
