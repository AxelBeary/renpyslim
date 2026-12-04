"""离线单文件 HTML 瘦身前后差异审计报告生成器（零外部 CDN 依赖）。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .utils import fmt_size


def generate_html_report(summary: dict[str, Any], out_path: str | Path) -> str:
    """把优化前后的体积与改动明细渲染为单文件离线 HTML 报告。"""
    title = html.escape(str(summary.get("title") or "RenPySlim 瘦身审计报告"))
    old_total = int(summary.get("old_bytes", 0) or 0)
    new_total = int(summary.get("new_bytes", 0) or 0)
    saved = max(0, old_total - new_total)
    pct = (saved / old_total * 100.0) if old_total > 0 else 0.0
    keep_pct = max(0.0, min(100.0, 100.0 - pct))

    rows_html = []
    for item in (summary.get("top_changes") or [])[:30]:
        src = html.escape(str(item.get("src", "")))
        action = html.escape(str(item.get("action", "")))
        b_old = int(item.get("old_size", 0) or 0)
        b_new = int(item.get("new_size", 0) or 0)
        delta = max(0, b_old - b_new)
        rows_html.append(
            f"<tr><td><code>{src}</code></td><td>{action}</td>"
            f"<td>{html.escape(fmt_size(b_old))}</td>"
            f"<td>{html.escape(fmt_size(b_new))}</td>"
            f"<td>-{html.escape(fmt_size(delta))}</td></tr>"
        )
    table_body = "\n".join(rows_html) or '<tr><td colspan="5">无改动明细</td></tr>'

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; font-family: system-ui, -apple-system, sans-serif; }}
body {{ max-width: 960px; margin: 24px auto; padding: 0 16px; line-height: 1.6; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 16px 0; }}
.card {{ border: 1px solid #cbd5e1; border-radius: 10px; padding: 14px; }}
.num {{ font-size: 1.5rem; font-weight: 700; }}
.bar {{ height: 14px; border-radius: 999px; background: #e2e8f0; overflow: hidden; margin: 12px 0; }}
.bar > span {{ display: block; height: 100%; background: #16a34a; width: {keep_pct:.1f}%; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 16px; font-size: 0.92rem; }}
th, td {{ border-bottom: 1px solid #cbd5e1; text-align: left; padding: 8px; }}
code {{ word-break: break-all; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="grid">
  <div class="card"><div>瘦身前体积</div><div class="num">{html.escape(fmt_size(old_total))}</div></div>
  <div class="card"><div>瘦身后体积</div><div class="num">{html.escape(fmt_size(new_total))}</div></div>
  <div class="card"><div>累计节省</div><div class="num">-{html.escape(fmt_size(saved))} ({pct:.1f}%)</div></div>
</div>
<div class="bar" title="瘦身后剩余占比 {keep_pct:.1f}%"><span></span></div>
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
