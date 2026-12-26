from __future__ import annotations

import html
import json
from pathlib import Path


def render_trace_html(trace_path: str | Path, output_path: str | Path) -> None:
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    rows = []
    for item in trace.get("results", []):
        evidence = item.get("evidence", [])
        evidence_html = "".join(
            f"<li><b>{html.escape(e.get('claim', ''))}</b> — {html.escape(e.get('quote', ''))}</li>"
            for e in evidence
        ) or "<li>暂无证据片段</li>"
        rows.append(
            "<article><h3>" + html.escape(item.get("title", "")) + "</h3>"
            + f"<p><a href='{html.escape(item.get('url', ''), quote=True)}'>{html.escape(item.get('url', ''))}</a></p>"
            + f"<p>来源：{html.escape(item.get('source_type', ''))} · 发布时间：{html.escape(item.get('published_at', ''))}</p>"
            + f"<p>Facet：{html.escape(', '.join(item.get('facets', [])))}</p><ul>{evidence_html}</ul></article>"
        )
    score = trace.get("score", {})
    html_doc = f"""<!doctype html><meta charset='utf-8'><title>SearchForge Trace</title>
    <style>body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;max-width:980px;margin:40px auto;padding:0 20px;color:#202124}} .score{{display:flex;gap:14px;flex-wrap:wrap}} .metric{{padding:12px 16px;background:#eef6ff;border-radius:10px}} article{{border-top:1px solid #ddd;padding:20px 0}} a{{color:#1769aa}} li{{margin:8px 0}}</style>
    <h1>{html.escape(trace.get('task_id', 'SearchForge'))}</h1>
    <p>Recipe: {html.escape(trace.get('recipe_id', ''))} · 查询数：{trace.get('query_count', 0)} · 结果数：{trace.get('unique_result_count', 0)}</p>
    <div class='score'>{''.join(f"<div class='metric'><b>{html.escape(k)}</b><br>{html.escape(str(v))}</div>" for k,v in score.items() if isinstance(v, (int,float)))}</div>
    {''.join(rows)}
    """
    Path(output_path).write_text(html_doc, encoding="utf-8")
