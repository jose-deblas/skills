#!/usr/bin/env python3
"""
generate_report.py — Generates a beautiful, self-contained HTML report
from PageSpeed Insights data produced by fetch_psi.py.

Usage:
    python generate_report.py <psi_data.json> [--output <report.html>]
"""

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime


def score_color(score):
    if score >= 90:
        return "good"
    elif score >= 50:
        return "needs-improvement"
    else:
        return "poor"


def status_color(status):
    mapping = {"good": "good", "needs_improvement": "needs-improvement", "poor": "poor"}
    return mapping.get(status, "poor")


def format_bytes(b):
    if not b:
        return ""
    if b >= 1_000_000:
        return f"{b/1_000_000:.1f} MB"
    elif b >= 1000:
        return f"{b/1000:.0f} KB"
    return f"{b} B"


def format_ms(ms):
    if not ms:
        return ""
    if ms >= 1000:
        return f"{ms/1000:.1f}s"
    return f"{ms:.0f}ms"


def format_value(value, unit):
    if value is None:
        return "N/A"
    if unit == "ms":
        if value >= 1000:
            return f"{value/1000:.1f}s"
        return f"{value:.0f}ms"
    elif unit == "score":
        return f"{value:.3f}"
    return str(value)


def shorten_url(url, max_len=70):
    """Shorten a URL for display, keeping the most meaningful part."""
    if not url or len(url) <= max_len:
        return url
    # Try to keep the filename
    parts = url.split("/")
    filename = parts[-1] if parts else url
    if len(filename) <= max_len:
        return "…/" + filename
    return filename[:max_len] + "…"


def gauge_svg(score, size=80):
    """Generate an SVG gauge for a score 0-100."""
    if score is None:
        score = 0
    color_map = {"good": "#0CCE6B", "needs-improvement": "#FFA400", "poor": "#FF4E42"}
    cls = score_color(score)
    color = color_map[cls]
    cx = cy = size / 2
    r = (size / 2) - 8
    circumference = 2 * math.pi * r
    dash = (score / 100) * circumference
    gap = circumference - dash
    return f'''<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}">
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#e8eaed" stroke-width="6"/>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="6"
    stroke-dasharray="{dash:.1f} {gap:.1f}" stroke-linecap="round"
    transform="rotate(-90 {cx} {cy})"/>
  <text x="{cx}" y="{cy + 5}" text-anchor="middle" font-size="{size*0.22:.0f}"
    font-weight="700" fill="{color}" font-family="system-ui,sans-serif">{score}</text>
</svg>'''


def render_resource_items(items, action_id):
    """
    Render the specific resources affected by this audit as a collapsible list.
    This is the key feature: real file names/URLs from the actual page.
    """
    if not items:
        return ""

    rows = []
    for item in items:
        url = item.get("url", "")
        wasted_ms = item.get("wasted_ms", 0)
        wasted_bytes = item.get("wasted_bytes", 0)
        total_bytes = item.get("total_bytes", 0)

        if not url and not wasted_ms and not wasted_bytes:
            continue

        # Build the display URL (show filename prominently)
        if url:
            display = shorten_url(url)
            # Highlight the filename part
            parts = url.split("/")
            filename = parts[-1].split("?")[0] if parts else ""
            if filename and len(filename) > 3:
                display_html = f'<code class="resource-url" title="{url}">{display}</code>'
            else:
                display_html = f'<code class="resource-url" title="{url}">{display}</code>'
        else:
            display_html = '<span class="resource-url muted">—</span>'

        savings_parts = []
        if wasted_ms:
            savings_parts.append(f'<span class="saving-ms">-{format_ms(wasted_ms)}</span>')
        if wasted_bytes:
            savings_parts.append(f'<span class="saving-bytes">-{format_bytes(wasted_bytes)}</span>')
        elif total_bytes:
            savings_parts.append(f'<span class="saving-bytes">{format_bytes(total_bytes)}</span>')
        savings_html = " ".join(savings_parts)

        rows.append(f'<tr><td>{display_html}</td><td class="savings-cell">{savings_html}</td></tr>')

    if not rows:
        return ""

    uid = action_id.replace("-", "_")
    return f'''<div class="resources-wrapper">
  <button class="toggle-btn" onclick="toggleResources('{uid}')">
    ▶ Show {len(rows)} affected resource{"s" if len(rows) != 1 else ""}
  </button>
  <div class="resources-table" id="res_{uid}" style="display:none">
    <table>
      <thead><tr><th>Resource</th><th>Savings</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </div>
</div>'''


def build_actions(mobile_data, desktop_data):
    """
    Combine opportunities and diagnostics from both strategies,
    de-duplicate and score by impact, return sorted list.
    """
    action_map = {}

    def add_opp(opp, strategy):
        aid = opp["id"]
        if aid not in action_map:
            action_map[aid] = {
                "id": aid,
                "title": opp["title"],
                "description": opp.get("description", ""),
                "type": "opportunity",
                "mobile_savings_ms": 0,
                "desktop_savings_ms": 0,
                "mobile_savings_bytes": 0,
                "desktop_savings_bytes": 0,
                "display_value": {"mobile": "", "desktop": ""},
                "impact_score": 0,
                "items_mobile": [],
                "items_desktop": [],
            }
        entry = action_map[aid]
        if strategy == "mobile":
            entry["mobile_savings_ms"] = opp.get("savings_ms", 0)
            entry["mobile_savings_bytes"] = opp.get("savings_bytes", 0)
            entry["display_value"]["mobile"] = opp.get("display_value", "")
            entry["items_mobile"] = opp.get("items", [])
        else:
            entry["desktop_savings_ms"] = opp.get("savings_ms", 0)
            entry["desktop_savings_bytes"] = opp.get("savings_bytes", 0)
            entry["display_value"]["desktop"] = opp.get("display_value", "")
            entry["items_desktop"] = opp.get("items", [])

    def add_diag(diag, strategy):
        aid = diag["id"]
        if aid not in action_map:
            action_map[aid] = {
                "id": aid,
                "title": diag["title"],
                "description": diag.get("description", ""),
                "type": "diagnostic",
                "mobile_savings_ms": 0,
                "desktop_savings_ms": 0,
                "mobile_savings_bytes": 0,
                "desktop_savings_bytes": 0,
                "display_value": {"mobile": "", "desktop": ""},
                "impact_score": 0,
                "items_mobile": [],
                "items_desktop": [],
            }
        entry = action_map[aid]
        if strategy == "mobile":
            entry["display_value"]["mobile"] = diag.get("display_value", "")
            entry["items_mobile"] = diag.get("items", [])
        else:
            entry["display_value"]["desktop"] = diag.get("display_value", "")
            entry["items_desktop"] = diag.get("items", [])

    for opp in mobile_data.get("opportunities", []):
        add_opp(opp, "mobile")
    for opp in desktop_data.get("opportunities", []):
        add_opp(opp, "desktop")
    for diag in mobile_data.get("diagnostics", []):
        add_diag(diag, "mobile")
    for diag in desktop_data.get("diagnostics", []):
        add_diag(diag, "desktop")

    for entry in action_map.values():
        ms = entry["mobile_savings_ms"] * 2 + entry["desktop_savings_ms"]
        kb = (entry["mobile_savings_bytes"] * 2 + entry["desktop_savings_bytes"]) / 1024
        entry["impact_score"] = ms + (kb * 0.5)
        if entry["type"] == "diagnostic" and entry["impact_score"] == 0:
            entry["impact_score"] = 10

    actions = sorted(action_map.values(), key=lambda x: -x["impact_score"])
    return actions


def render_metric_card(metric):
    val_str = metric.get("display_value", "N/A")
    status = metric.get("status", "unknown")
    cls = status_color(status)
    badge = {"good": "✅ Good", "needs_improvement": "⚠️ Needs work", "poor": "❌ Poor", "unknown": "–"}.get(status, "–")
    cwv_badge = '<span class="cwv-badge">Core Web Vital</span>' if metric.get("is_cwv") else ""

    thresh = metric.get("thresholds", {})
    unit = metric.get("unit", "ms")
    good_str = format_value(thresh.get("good"), unit) if thresh else ""
    needs_str = format_value(thresh.get("needs_improvement"), unit) if thresh else ""
    threshold_text = f"<div class='threshold'>Good: &lt;{good_str} · Needs work: &lt;{needs_str}</div>" if good_str else ""

    return f'''<div class="metric-card {cls}">
  <div class="metric-header">
    <span class="metric-name">{metric["name"]}</span>
    {cwv_badge}
  </div>
  <div class="metric-value">{val_str}</div>
  <div class="metric-status {cls}">{badge}</div>
  {threshold_text}
</div>'''


def render_action_row(i, action):
    opp_type = action["type"]
    type_label = "🔧 Opportunity" if opp_type == "opportunity" else "🔍 Diagnostic"
    mobile_savings = action["mobile_savings_ms"]
    desktop_savings = action["desktop_savings_ms"]
    mobile_bytes = action["mobile_savings_bytes"]
    desktop_bytes = action["desktop_savings_bytes"]

    savings_parts = []
    if mobile_savings > 0:
        savings_parts.append(f"📱 ~{format_ms(mobile_savings)}")
    if desktop_savings > 0:
        savings_parts.append(f"🖥️ ~{format_ms(desktop_savings)}")
    if not savings_parts and mobile_bytes > 0:
        savings_parts.append(f"📱 ~{format_bytes(mobile_bytes)}")
    if not savings_parts and desktop_bytes > 0:
        savings_parts.append(f"🖥️ ~{format_bytes(desktop_bytes)}")

    savings_html = "<br>".join(f'<span class="savings">{s}</span>' for s in savings_parts) if savings_parts else "—"

    # Clean description: strip markdown links
    desc = action.get("description", "")
    desc = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', desc)
    desc_html = f'<div class="action-desc">{desc[:250]}{"…" if len(desc) > 250 else ""}</div>' if desc else ""

    impact_score = action["impact_score"]
    if impact_score > 2000:
        impact_label = '<span class="impact-badge high">High Impact</span>'
    elif impact_score > 500:
        impact_label = '<span class="impact-badge medium">Medium Impact</span>'
    else:
        impact_label = '<span class="impact-badge low">Low Impact</span>'

    # Merge mobile + desktop items, deduplicate by URL
    all_items = action.get("items_mobile", []) or action.get("items_desktop", [])
    if not all_items:
        all_items = action.get("items_desktop", [])
    resources_html = render_resource_items(all_items, f"{i}-{action['id']}")

    return f'''<tr>
  <td class="rank">#{i+1}</td>
  <td>
    <div class="action-title">{action["title"]} {impact_label} <span class="action-type-inline">{type_label}</span></div>
    {desc_html}
    {resources_html}
  </td>
  <td class="action-savings">{savings_html}</td>
</tr>'''


def generate_html(data, url):
    mobile = data.get("mobile", {})
    desktop = data.get("desktop", {})

    if mobile.get("error") and desktop.get("error"):
        return f"<html><body><h1>Error fetching data</h1><p>Mobile: {mobile['error']}</p><p>Desktop: {desktop['error']}</p></body></html>"

    fetch_time = mobile.get("fetch_time") or desktop.get("fetch_time", "")
    try:
        dt = datetime.fromisoformat(fetch_time.replace("Z", "+00:00"))
        fetch_date = dt.strftime("%B %d, %Y at %H:%M UTC")
    except Exception:
        fetch_date = fetch_time or datetime.now().strftime("%B %d, %Y")

    lh_version = mobile.get("lighthouse_version") or desktop.get("lighthouse_version", "")

    def scores_html(d, label, icon):
        s = d.get("scores", {})
        if not s:
            return f'<div class="strategy-scores"><div class="strategy-label">{icon} {label}</div><p class="error-msg">Data unavailable</p></div>'
        gauges = ""
        cat_labels = {"performance": "Performance", "accessibility": "Accessibility", "best-practices": "Best Practices", "seo": "SEO"}
        for cat, lbl in cat_labels.items():
            sc = s.get(cat, 0)
            gauges += f'<div class="gauge-item">{gauge_svg(sc, 72)}<div class="gauge-label">{lbl}</div></div>'
        return f'<div class="strategy-scores"><div class="strategy-label">{icon} {label}</div><div class="gauges">{gauges}</div></div>'

    scores_section = scores_html(mobile, "Mobile", "📱") + scores_html(desktop, "Desktop", "🖥️")

    def metrics_html(d, label, icon):
        metrics = d.get("metrics", {})
        if not metrics:
            return ""
        cwv_order = [
            "largest-contentful-paint", "interaction-to-next-paint", "cumulative-layout-shift",
            "first-contentful-paint", "total-blocking-time", "speed-index", "server-response-time",
        ]
        cards = "".join(render_metric_card(metrics[mid]) for mid in cwv_order if mid in metrics)
        return f'<div class="metrics-section"><h3>{icon} {label}</h3><div class="metrics-grid">{cards}</div></div>'

    metrics_section = metrics_html(mobile, "Mobile", "📱") + metrics_html(desktop, "Desktop", "🖥️")

    actions = build_actions(mobile, desktop)
    action_rows = "".join(render_action_row(i, a) for i, a in enumerate(actions))

    mob_perf = mobile.get("scores", {}).get("performance", 0)
    desk_perf = desktop.get("scores", {}).get("performance", 0)
    mob_cls = score_color(mob_perf)
    desk_cls = score_color(desk_perf)

    # CWV pass/fail summary
    cwv_checks = []
    for mid, name, icon in [
        ("largest-contentful-paint", "LCP", "⚡"),
        ("interaction-to-next-paint", "INP", "👆"),
        ("cumulative-layout-shift", "CLS", "📐"),
    ]:
        mob_m = mobile.get("metrics", {}).get(mid, {})
        desk_m = desktop.get("metrics", {}).get(mid, {})
        mob_status = mob_m.get("status", "unknown")
        desk_status = desk_m.get("status", "unknown")
        mob_val = mob_m.get("display_value", "N/A")
        desk_val = desk_m.get("display_value", "N/A")
        mob_ok = mob_status == "good"
        desk_ok = desk_status == "good"
        cwv_checks.append(f'''<div class="cwv-check">
  <span class="cwv-icon">{icon}</span>
  <span class="cwv-name">{name}</span>
  <span class="cwv-val">📱 {mob_val} {"✅" if mob_ok else "❌"}</span>
  <span class="cwv-val">🖥️ {desk_val} {"✅" if desk_ok else "❌"}</span>
</div>''')

    cwv_section = "".join(cwv_checks)

    html = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Lighthouse Report — {url}</title>
<style>
  :root {{
    --good: #0CCE6B; --needs: #FFA400; --poor: #FF4E42;
    --good-bg: #f0fff6; --needs-bg: #fff8e8; --poor-bg: #fff1f0;
    --border: #e8eaed; --text: #1f2937; --muted: #6b7280;
    --radius: 12px; --shadow: 0 1px 3px rgba(0,0,0,.1), 0 4px 16px rgba(0,0,0,.06);
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #f8f9fa; color: var(--text); }}

  .header {{
    background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
    color: white; padding: 36px 32px 28px; text-align: center;
  }}
  .header h1 {{ font-size: 1.7rem; font-weight: 700; margin-bottom: 6px; }}
  .header .url {{ font-size: 0.95rem; opacity: 0.8; word-break: break-all; margin-bottom: 6px; }}
  .header .meta {{ font-size: 0.78rem; opacity: 0.55; }}

  .container {{ max-width: 1100px; margin: 0 auto; padding: 28px 16px; }}
  .card {{ background: white; border-radius: var(--radius); box-shadow: var(--shadow); padding: 24px; margin-bottom: 20px; }}
  .card h2 {{ font-size: 1.15rem; font-weight: 700; margin-bottom: 18px; }}
  .card h3 {{ font-size: 0.95rem; font-weight: 600; margin-bottom: 12px; }}

  /* Summary bar */
  .summary-bar {{ display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 20px; }}
  .summary-item {{
    flex: 1; min-width: 110px; background: white; border-radius: 8px;
    padding: 14px; box-shadow: var(--shadow); text-align: center; border-top: 3px solid var(--border);
  }}
  .summary-item.good {{ border-top-color: var(--good); }}
  .summary-item.needs-improvement {{ border-top-color: var(--needs); }}
  .summary-item.poor {{ border-top-color: var(--poor); }}
  .summary-item .s-score {{ font-size: 2rem; font-weight: 800; }}
  .summary-item .s-label {{ font-size: 0.78rem; color: var(--muted); margin-top: 4px; }}
  .summary-item.good .s-score {{ color: var(--good); }}
  .summary-item.needs-improvement .s-score {{ color: var(--needs); }}
  .summary-item.poor .s-score {{ color: var(--poor); }}

  /* CWV summary */
  .cwv-row {{ display: flex; flex-wrap: wrap; gap: 10px; }}
  .cwv-check {{
    flex: 1; min-width: 200px; background: #f8f9fa; border-radius: 8px;
    padding: 12px 14px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  }}
  .cwv-icon {{ font-size: 1.2rem; }}
  .cwv-name {{ font-weight: 700; font-size: 0.9rem; min-width: 40px; }}
  .cwv-val {{ font-size: 0.82rem; color: var(--muted); }}

  /* Scores */
  .scores-wrapper {{ display: flex; flex-wrap: wrap; gap: 20px; }}
  .strategy-scores {{ flex: 1; min-width: 260px; }}
  .strategy-label {{ font-size: 0.95rem; font-weight: 600; margin-bottom: 10px; }}
  .gauges {{ display: flex; flex-wrap: wrap; gap: 14px; }}
  .gauge-item {{ text-align: center; }}
  .gauge-label {{ font-size: 0.72rem; color: var(--muted); margin-top: 3px; }}

  /* Metrics */
  .metrics-section {{ margin-bottom: 24px; }}
  .metrics-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); gap: 10px; }}
  .metric-card {{ border-radius: 8px; padding: 12px; border: 1px solid var(--border); }}
  .metric-card.good {{ background: var(--good-bg); border-color: var(--good); }}
  .metric-card.needs-improvement {{ background: var(--needs-bg); border-color: var(--needs); }}
  .metric-card.poor {{ background: var(--poor-bg); border-color: var(--poor); }}
  .metric-header {{ display: flex; align-items: center; gap: 6px; margin-bottom: 4px; flex-wrap: wrap; }}
  .metric-name {{ font-size: 0.78rem; font-weight: 600; }}
  .cwv-badge {{ font-size: 0.62rem; background: #4f46e5; color: white; padding: 1px 5px; border-radius: 99px; }}
  .metric-value {{ font-size: 1.4rem; font-weight: 700; margin-bottom: 2px; }}
  .metric-status {{ font-size: 0.73rem; font-weight: 600; margin-bottom: 4px; }}
  .metric-status.good {{ color: var(--good); }}
  .metric-status.needs-improvement {{ color: var(--needs); }}
  .metric-status.poor {{ color: var(--poor); }}
  .threshold {{ font-size: 0.66rem; color: var(--muted); }}

  /* Actions table */
  .actions-table {{ width: 100%; border-collapse: collapse; }}
  .actions-table thead tr {{ background: #f1f3f4; }}
  .actions-table th {{ padding: 9px 12px; text-align: left; font-size: 0.78rem; font-weight: 600; color: var(--muted); border-bottom: 2px solid var(--border); }}
  .actions-table td {{ padding: 14px 12px; vertical-align: top; border-bottom: 1px solid var(--border); }}
  .rank {{ font-weight: 700; color: var(--muted); font-size: 1rem; width: 36px; }}
  .action-title {{ font-weight: 600; font-size: 0.9rem; margin-bottom: 3px; }}
  .action-type-inline {{ font-size: 0.72rem; color: var(--muted); font-weight: 400; }}
  .action-desc {{ font-size: 0.78rem; color: #4b5563; line-height: 1.45; margin: 4px 0 8px; }}
  .action-savings {{ white-space: nowrap; font-size: 0.82rem; width: 120px; }}
  .savings {{ color: #059669; font-weight: 600; display: block; margin-bottom: 2px; }}

  .impact-badge {{ display: inline-block; font-size: 0.63rem; padding: 2px 6px; border-radius: 99px; font-weight: 600; margin-left: 5px; vertical-align: middle; }}
  .impact-badge.high {{ background: #fee2e2; color: #dc2626; }}
  .impact-badge.medium {{ background: #fef3c7; color: #d97706; }}
  .impact-badge.low {{ background: #f3f4f6; color: #6b7280; }}

  /* Resource items */
  .resources-wrapper {{ margin-top: 6px; }}
  .toggle-btn {{
    background: none; border: 1px solid var(--border); border-radius: 6px;
    padding: 4px 10px; font-size: 0.75rem; color: var(--muted); cursor: pointer;
    transition: background 0.15s;
  }}
  .toggle-btn:hover {{ background: #f3f4f6; color: var(--text); }}
  .toggle-btn.open {{ color: #4f46e5; border-color: #4f46e5; }}
  .resources-table {{ margin-top: 6px; border: 1px solid var(--border); border-radius: 6px; overflow: hidden; }}
  .resources-table table {{ width: 100%; border-collapse: collapse; font-size: 0.76rem; }}
  .resources-table th {{ background: #f8f9fa; padding: 6px 10px; text-align: left; font-weight: 600; color: var(--muted); border-bottom: 1px solid var(--border); }}
  .resources-table td {{ padding: 6px 10px; border-bottom: 1px solid #f1f3f4; vertical-align: top; }}
  .resources-table tr:last-child td {{ border-bottom: none; }}
  code.resource-url {{ font-family: 'SF Mono', 'Fira Code', monospace; font-size: 0.73rem; color: #1e3a5f; background: #f0f4ff; padding: 1px 5px; border-radius: 3px; word-break: break-all; }}
  .muted {{ color: var(--muted); }}
  .savings-cell {{ white-space: nowrap; }}
  .saving-ms {{ color: #dc2626; font-weight: 600; margin-right: 4px; }}
  .saving-bytes {{ color: #d97706; font-weight: 500; }}

  .no-actions {{ color: var(--muted); font-size: 0.9rem; padding: 12px 0; }}
  .footer {{ text-align: center; color: var(--muted); font-size: 0.76rem; padding: 20px; }}

  @media (max-width: 600px) {{
    .header {{ padding: 20px 14px; }}
    .card {{ padding: 14px; }}
    .metrics-grid {{ grid-template-columns: 1fr 1fr; }}
  }}
</style>
</head>
<body>

<div class="header">
  <h1>🔍 Lighthouse Performance Report</h1>
  <div class="url">{url}</div>
  <div class="meta">Generated {fetch_date} · Lighthouse {lh_version}</div>
</div>

<div class="container">

  <!-- Summary bar -->
  <div class="summary-bar">
    <div class="summary-item {mob_cls}">
      <div class="s-score">{mob_perf}</div>
      <div class="s-label">📱 Mobile Performance</div>
    </div>
    <div class="summary-item {desk_cls}">
      <div class="s-score">{desk_perf}</div>
      <div class="s-label">🖥️ Desktop Performance</div>
    </div>
    <div class="summary-item">
      <div class="s-score" style="font-size:1.3rem">{len(actions)}</div>
      <div class="s-label">Actions to fix</div>
    </div>
  </div>

  <!-- Core Web Vitals quick check -->
  <div class="card">
    <h2>🎯 Core Web Vitals</h2>
    <div class="cwv-row">{cwv_section}</div>
  </div>

  <!-- Category Scores -->
  <div class="card">
    <h2>📊 All Category Scores</h2>
    <div class="scores-wrapper">{scores_section}</div>
  </div>

  <!-- Detailed Metrics -->
  <div class="card">
    <h2>⚡ Performance Metrics</h2>
    {metrics_section}
  </div>

  <!-- Actions — the main deliverable -->
  <div class="card">
    <h2>🚀 Prioritized Action Plan</h2>
    <p style="color: var(--muted); font-size: 0.83rem; margin-bottom: 14px;">
      Ranked by estimated performance impact — mobile weighted 2× desktop (Google's mobile-first indexing).
      Click <em>"Show affected resources"</em> on each item to see the exact files to fix.
    </p>
    {f'<table class="actions-table"><thead><tr><th>#</th><th>What to fix</th><th>Est. savings</th></tr></thead><tbody>{action_rows}</tbody></table>' if actions else '<p class="no-actions">🎉 No significant issues found. Great job!</p>'}
  </div>

</div>

<div class="footer">
  Data: Google PageSpeed Insights API &amp; Chrome UX Report ·
  Scores 0–100: Good ≥ 90 · Needs improvement ≥ 50 · Poor &lt; 50
</div>

<script>
function toggleResources(uid) {{
  const el = document.getElementById('res_' + uid);
  const btn = el.previousElementSibling;
  if (el.style.display === 'none') {{
    el.style.display = 'block';
    btn.textContent = btn.textContent.replace('▶', '▼').replace('Show', 'Hide');
    btn.classList.add('open');
  }} else {{
    el.style.display = 'none';
    btn.textContent = btn.textContent.replace('▼', '▶').replace('Hide', 'Show');
    btn.classList.remove('open');
  }}
}}
</script>

</body>
</html>'''
    return html


def main():
    parser = argparse.ArgumentParser(description="Generate HTML Lighthouse report")
    parser.add_argument("input", help="Path to psi_data.json")
    parser.add_argument("--output", default="lighthouse_report.html", help="Output HTML file")
    args = parser.parse_args()

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    url = data.get("mobile", {}).get("url") or data.get("desktop", {}).get("url", "Unknown URL")
    html = generate_html(data, url)

    with open(args.output, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Report saved to {args.output}", file=sys.stderr)
    print(json.dumps({"output": args.output, "url": url}))


if __name__ == "__main__":
    main()
