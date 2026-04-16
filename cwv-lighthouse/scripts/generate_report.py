#!/usr/bin/env python3
"""
generate_report.py — Generates a self-contained HTML report from PageSpeed Insights data.

Features:
  - Top Actions section with specific resources and code-level fix examples
  - Mobile + Desktop side-by-side scores and Core Web Vitals
  - Prioritized action plan with expandable resource lists
  - Code snippets showing exactly what to change for each issue type

Usage:
    python generate_report.py <psi_data.json> [--output <report.html>]
"""

import argparse
import html as html_module
import json
import math
import os
import re
import sys
from datetime import datetime
from urllib.parse import urlparse


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------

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
        return f"{b / 1_000_000:.1f} MB"
    elif b >= 1000:
        return f"{b / 1000:.0f} KB"
    return f"{b} B"


def format_ms(ms):
    if not ms:
        return ""
    if ms >= 1000:
        return f"{ms / 1000:.1f}s"
    return f"{ms:.0f}ms"


def format_value(value, unit):
    if value is None:
        return "N/A"
    if unit == "ms":
        if value >= 1000:
            return f"{value / 1000:.1f}s"
        return f"{value:.0f}ms"
    elif unit == "score":
        return f"{value:.3f}"
    return str(value)


def esc(text):
    """HTML-escape text."""
    return html_module.escape(str(text)) if text else ""


def shorten_url(url, max_len=80):
    if not url or len(url) <= max_len:
        return url
    parts = url.split("/")
    filename = parts[-1].split("?")[0] if parts else url
    if filename and len(filename) <= max_len - 2:
        return ".../" + filename
    return url[:max_len] + "..."


def filename_from_url(url):
    """Extract just the filename from a URL."""
    if not url:
        return ""
    path = urlparse(url).path
    parts = path.rstrip("/").split("/")
    return parts[-1] if parts else ""


# ---------------------------------------------------------------------------
# SVG Gauges
# ---------------------------------------------------------------------------

def gauge_svg(score, size=80):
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
  <text x="{cx}" y="{cy + 5}" text-anchor="middle" font-size="{size * 0.22:.0f}"
    font-weight="700" fill="{color}" font-family="system-ui,sans-serif">{score}</text>
</svg>'''


# ---------------------------------------------------------------------------
# Resource items (the expandable tables under each action)
# ---------------------------------------------------------------------------

def render_resource_items(items, action_id):
    if not items:
        return ""

    rows = []
    for item in items:
        url = item.get("url", "")
        wasted_ms = item.get("wasted_ms", item.get("wastedMs", 0)) or 0
        wasted_bytes = item.get("wasted_bytes", item.get("wastedBytes", 0)) or 0
        total_bytes = item.get("total_bytes", item.get("totalBytes", 0)) or 0

        if not url and not wasted_ms and not wasted_bytes and not total_bytes:
            continue

        if url:
            display = shorten_url(url)
            display_html = f'<code class="resource-url" title="{esc(url)}">{esc(display)}</code>'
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

    uid = re.sub(r'[^a-zA-Z0-9_]', '_', f"{action_id}")
    return f'''<div class="resources-wrapper">
  <button class="toggle-btn" onclick="toggleResources('{uid}')">
    &#9654; Show {len(rows)} affected resource{"s" if len(rows) != 1 else ""}
  </button>
  <div class="resources-table" id="res_{uid}" style="display:none">
    <table>
      <thead><tr><th>Resource</th><th>Savings</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </div>
</div>'''


# ---------------------------------------------------------------------------
# Code example generators — produce <pre><code> blocks for specific audit types
# ---------------------------------------------------------------------------

def _get_raw_items(data, *audit_ids):
    """Get raw items from one of several possible audit IDs."""
    raw = data.get("raw_audits", {})
    for aid in audit_ids:
        if aid in raw and raw[aid].get("items"):
            return raw[aid]["items"]
    return []


def _get_urls_from_items(items, max_count=5):
    """Extract URLs from raw audit items."""
    urls = []
    for item in items[:max_count * 2]:
        url = item.get("url", "")
        if url and url.startswith("http"):
            urls.append(url)
        if len(urls) >= max_count:
            break
    return urls


def code_example_unused_js(data):
    """Generate code example for reducing unused JavaScript."""
    items = _get_raw_items(data, "unused-javascript")
    if not items:
        return ""

    # Group scripts by type
    gtm_scripts = []
    third_party = []
    first_party = []

    for item in items[:12]:
        url = item.get("url", "")
        wasted = item.get("wastedBytes", 0)
        if not url:
            continue
        fname = filename_from_url(url)
        if "googletagmanager" in url or "gtag" in url:
            gtm_scripts.append((url, wasted))
        elif any(x in url for x in ["cdn.", "assets.", "cookielaw", "onlive", "adobedtm"]):
            third_party.append((url, wasted, fname))
        else:
            first_party.append((url, wasted, fname))

    sections = []

    # GTM consolidation
    if len(gtm_scripts) > 1:
        gtm_ids = []
        for url, _ in gtm_scripts:
            # Extract GTM/GA IDs from URLs
            for param in url.split("?")[-1].split("&"):
                if param.startswith("id="):
                    gtm_ids.append(param.split("=")[1])
        total_wasted = sum(w for _, w in gtm_scripts)
        gtm_id_list = ", ".join(gtm_ids[:6]) if gtm_ids else "multiple IDs"

        sections.append(f'''<div class="code-example">
<h4>1. Consolidate {len(gtm_scripts)} Google Tag Manager scripts into one container ({format_bytes(total_wasted)} savings)</h4>
<p class="code-desc">You are loading <strong>{len(gtm_scripts)} separate gtag.js scripts</strong> for IDs: <code>{esc(gtm_id_list)}</code>. Each one downloads ~130 KB of nearly identical code. Use a single GTM container instead:</p>
<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; Current: {len(gtm_scripts)} separate script tags</div>
<pre><code>{chr(10).join(f'&lt;script src="https://www.googletagmanager.com/gtag/js?id={gid}"&gt;&lt;/script&gt;' for gid in gtm_ids[:4])}
...</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Fix: Single GTM container with all tags inside</div>
<pre><code>&lt;!-- Single GTM container — configure all tags inside GTM UI --&gt;
&lt;script&gt;
  (function(w,d,s,l,i){{w[l]=w[l]||[];w[l].push(
    {{'gtm.start':new Date().getTime(),event:'gtm.js'}});
    var f=d.getElementsByTagName(s)[0],
    j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';
    j.async=true;
    j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;
    f.parentNode.insertBefore(j,f);
  }})(window,document,'script','dataLayer','GTM-XXXXXXX');
&lt;/script&gt;
&lt;!-- Then add GA4, Ads, Floodlight as TAGS inside GTM --&gt;</code></pre>
</div>
</div>
</div>''')

    # Third-party lazy loading
    if third_party:
        biggest = sorted(third_party, key=lambda x: -x[1])[:3]
        examples = []
        for url, wasted, fname in biggest:
            examples.append(f"  // {fname} — {format_bytes(wasted)} unused on load")
        tp_names = ", ".join(f"<code>{esc(fname)}</code>" for _, _, fname in biggest)

        sections.append(f'''<div class="code-example">
<h4>2. Lazy-load heavy third-party scripts: {tp_names}</h4>
<p class="code-desc">These scripts load eagerly but most of their code isn't needed for the initial page render. Load them after the page is interactive:</p>
<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; Current: blocks page load</div>
<pre><code>&lt;script src="{esc(biggest[0][0][:90])}"&gt;&lt;/script&gt;</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Fix: load after user interaction or idle</div>
<pre><code>&lt;script&gt;
// Load heavy widget only when user scrolls near it or after 5s
function loadWidget() {{
  if (document.querySelector('#widget-loaded')) return;
  const s = document.createElement('script');
  s.src = '{esc(biggest[0][0][:90])}';
  s.id = 'widget-loaded';
  document.head.appendChild(s);
}}

// Strategy A: Intersection Observer (loads when widget area is visible)
const observer = new IntersectionObserver((entries) =&gt; {{
  if (entries[0].isIntersecting) {{
    loadWidget();
    observer.disconnect();
  }}
}});
observer.observe(document.querySelector('#widget-placeholder'));

// Strategy B: Fallback timeout (max 5s delay)
setTimeout(loadWidget, 5000);
&lt;/script&gt;</code></pre>
</div>
</div>
</div>''')

    return "\n".join(sections)


def code_example_cls(data):
    """Generate code example for fixing CLS issues."""
    # Try to find CLS culprit elements from raw audits
    raw = data.get("raw_audits", {})

    elements = []
    for aid in ["cls-culprits-insight", "layout-shift-elements", "layout-shifts"]:
        if aid in raw:
            for item in raw[aid].get("items", [])[:5]:
                # Items may have nested structure
                node = item.get("node", {})
                if isinstance(node, dict):
                    snippet = node.get("snippet", "")
                    selector = node.get("selector", "")
                    if snippet or selector:
                        elements.append({"snippet": snippet, "selector": selector,
                                         "score": item.get("score", 0)})
                # Also check subItems
                sub_items = item.get("subItems", {})
                if isinstance(sub_items, dict):
                    for si in sub_items.get("items", [])[:3]:
                        sn = si.get("node", {})
                        if isinstance(sn, dict) and (sn.get("snippet") or sn.get("selector")):
                            elements.append({"snippet": sn.get("snippet", ""),
                                             "selector": sn.get("selector", ""),
                                             "score": si.get("score", 0)})
                # Handle items that have direct table rows
                if isinstance(item.get("items"), list):
                    for sub in item["items"][:3]:
                        sn = sub.get("node", {})
                        if isinstance(sn, dict) and (sn.get("snippet") or sn.get("selector")):
                            elements.append({"snippet": sn.get("snippet", ""),
                                             "selector": sn.get("selector", ""),
                                             "score": sub.get("score", 0)})

    if not elements:
        return ""

    # Find the biggest shift
    top = sorted(elements, key=lambda x: -(x.get("score") or 0))[:3]
    top_snippet = esc(top[0].get("snippet", "")[:100]) if top else ""
    top_selector = esc(top[0].get("selector", "")) if top else ""

    # Check for unsized images
    unsized = _get_raw_items(data, "unsized-images")
    unsized_html = ""
    if unsized:
        img_urls = [item.get("url", "") for item in unsized[:3] if item.get("url")]
        if img_urls:
            unsized_html = f'''<div class="code-example">
<h4>Also: Add explicit dimensions to unsized images</h4>
<p class="code-desc">Images without <code>width</code>/<code>height</code> cause layout shifts when they load:</p>
<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; Missing dimensions</div>
<pre><code>&lt;img src="{esc(shorten_url(img_urls[0], 60))}" alt="..."&gt;</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Explicit dimensions + CSS aspect-ratio</div>
<pre><code>&lt;img src="{esc(shorten_url(img_urls[0], 60))}"
     width="800" height="450" alt="..."
     style="aspect-ratio: 16/9; width: 100%; height: auto;"&gt;</code></pre>
</div>
</div>
</div>'''

    return f'''<div class="code-example">
<h4>Reserve space for dynamic elements that cause layout shifts</h4>
<p class="code-desc">The biggest shift ({top[0].get("score", 0):.3f}) comes from: <code>{top_selector or top_snippet}</code>. This typically happens when cookie banners, navigation bars, or lazy-loaded content pushes the page down after render.</p>
<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; No space reserved — content jumps when banner appears</div>
<pre><code>/* Cookie banner has no reserved space */
#onetrust-banner-sdk {{
  position: relative;  /* pushes everything down */
}}

/* Top navigation loads late and shifts content */
.cmp-global-top__actions {{
  /* height depends on content — unknown at render */
}}</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Fix: Reserve space + use transform instead of layout shift</div>
<pre><code>/* Option A: Fixed positioning (no layout impact) */
#onetrust-banner-sdk {{
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  z-index: 9999;
  /* Fixed elements don't cause CLS */
}}

/* Option B: Reserve exact height for top bar */
.cmp-global-top {{
  min-height: 56px; /* measured actual rendered height */
}}

/* Option C: Use CSS containment to isolate shifts */
.cmp-global-top__actions {{
  contain: layout style;
  min-height: 48px;
}}

/* For elements that animate in, use transform (not height/margin) */
.banner-enter {{
  transform: translateY(100%);
  transition: transform 0.3s ease;
}}
.banner-enter.visible {{
  transform: translateY(0);
}}</code></pre>
</div>
</div>
</div>
{unsized_html}'''


def code_example_cache(data):
    """Generate code example for improving cache policy."""
    items = _get_raw_items(data, "cache-insight", "uses-long-cache-ttl")
    if not items:
        return ""

    resources = []
    for item in items[:8]:
        url = item.get("url", "")
        total = item.get("totalBytes", item.get("wastedBytes", 0)) or 0
        cache_life = item.get("cacheLifetimeMs", 0)
        cache_prob = item.get("cacheHitProbability", 0)
        if url:
            resources.append({
                "url": url,
                "fname": filename_from_url(url),
                "size": total,
                "cache_h": cache_life / 3_600_000 if cache_life else 0,
                "hit_prob": cache_prob,
            })

    if not resources:
        return ""

    # Group by CDN/origin
    cdn_resources = [r for r in resources if any(x in r["url"] for x in ["cdn.", "assets.", "cdnjs.", "cloudflare"])]
    origin_resources = [r for r in resources if r not in cdn_resources]

    resource_list = "\n".join(
        f'  # {r["fname"][:50]:50s} {format_bytes(r["size"]):>8s}  cache: {r["cache_h"]:.0f}h'
        for r in resources[:6]
    )

    return f'''<div class="code-example">
<h4>Set proper Cache-Control headers for static assets</h4>
<p class="code-desc">These resources are served with short or missing cache lifetimes, forcing browsers to re-download them on every visit:</p>
<pre class="code-info"><code>{resource_list}</code></pre>

<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; Current: Short or missing cache headers</div>
<pre><code># Typical problematic response headers:
Cache-Control: no-cache
# or
Cache-Control: max-age=3600   # only 1 hour
# or no Cache-Control header at all</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Fix: Long cache with versioned filenames</div>
<pre><code># Apache (.htaccess) — for versioned assets (with hash in filename)
&lt;FilesMatch "\\.(js|css|woff2|png|jpg|webp|svg)$"&gt;
  Header set Cache-Control "public, max-age=31536000, immutable"
&lt;/FilesMatch&gt;

# Nginx — for versioned assets
location ~* \\.(js|css|woff2|png|jpg|webp|svg)$ {{
    expires 1y;
    add_header Cache-Control "public, immutable";
}}

# For third-party scripts you can't control (GTM, OnLive, etc.),
# self-host a copy behind your own CDN with proper cache headers:
# 1. Download the script to your build pipeline
# 2. Serve from your domain: /static/vendor/widget-v0.1.398.js
# 3. Set immutable cache + update filename on version change</code></pre>
</div>
</div>
</div>'''


def code_example_main_thread(data):
    """Generate code example for reducing main-thread work."""
    # Get third-party data
    tp_items = _get_raw_items(data, "third-parties-insight", "third-party-summary")
    mt_items = _get_raw_items(data, "mainthread-work-breakdown")

    third_parties = []
    for item in tp_items[:10]:
        entity = item.get("entity", "")
        if isinstance(entity, dict):
            entity = entity.get("text", str(entity))
        bt = item.get("blockingTime", 0)
        ts = item.get("transferSize", 0)
        mt = item.get("mainThreadTime", 0)
        if entity:
            third_parties.append({"name": entity, "blocking": bt, "transfer": ts, "main_thread": mt})

    mt_breakdown = []
    for item in mt_items[:7]:
        group = item.get("groupLabel", item.get("group", ""))
        duration = item.get("duration", 0)
        if group and duration:
            mt_breakdown.append({"group": group, "duration": duration})

    if not third_parties and not mt_breakdown:
        return ""

    tp_rows = "\n".join(
        f'  # {tp["name"][:35]:35s} transfer: {format_bytes(tp["transfer"]):>8s}  blocking: {format_ms(tp["blocking"]):>6s}'
        for tp in sorted(third_parties, key=lambda x: -(x.get("transfer", 0)))[:6]
    )

    mt_rows = "\n".join(
        f'  # {m["group"][:35]:35s} {format_ms(m["duration"])}'
        for m in mt_breakdown[:5]
    )

    return f'''<div class="code-example">
<h4>Reduce main-thread work by deferring third-party scripts</h4>
<p class="code-desc">Total main-thread breakdown:</p>
<pre class="code-info"><code>{mt_rows}</code></pre>
<p class="code-desc" style="margin-top:8px">Third-party impact:</p>
<pre class="code-info"><code>{tp_rows}</code></pre>

<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; Current: All scripts load and execute on page load</div>
<pre><code>&lt;!-- All these compete for the main thread simultaneously --&gt;
&lt;script src="https://www.googletagmanager.com/gtm.js?..."&gt;&lt;/script&gt;
&lt;script src="https://cdn.onlive.site/widget/..."&gt;&lt;/script&gt;
&lt;script src="https://assets.adobedtm.com/..."&gt;&lt;/script&gt;
&lt;script src="https://cdn.cookielaw.org/..."&gt;&lt;/script&gt;</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Fix: Stagger execution with requestIdleCallback + Web Workers</div>
<pre><code>&lt;script&gt;
// Priority queue: load scripts in order of business importance
const scriptQueue = [
  // P0: Cookie consent (legal requirement, load first)
  {{ src: 'https://cdn.cookielaw.org/.../otBannerSdk.js', priority: 0 }},
  // P1: Analytics (important but not render-blocking)
  {{ src: 'https://www.googletagmanager.com/gtm.js?id=GTM-XXX', priority: 1 }},
  // P2: Chat widget (only needed if user wants to chat)
  {{ src: 'https://cdn.onlive.site/widget/.../widget.js', priority: 2 }},
  // P3: Adobe Launch (can wait)
  {{ src: 'https://assets.adobedtm.com/.../launch-XXX.min.js', priority: 3 }},
];

function loadScript(config) {{
  return new Promise(resolve =&gt; {{
    const s = document.createElement('script');
    s.src = config.src;
    s.async = true;
    s.onload = resolve;
    document.head.appendChild(s);
  }});
}}

// Load P0 immediately, then stagger the rest
async function initScripts() {{
  // P0: critical — load now
  await loadScript(scriptQueue[0]);

  // P1: load after first paint
  requestAnimationFrame(() =&gt; {{
    loadScript(scriptQueue[1]);
  }});

  // P2-P3: load during idle time
  if ('requestIdleCallback' in window) {{
    requestIdleCallback(() =&gt; {{
      scriptQueue.slice(2).forEach(loadScript);
    }}, {{ timeout: 5000 }});
  }} else {{
    setTimeout(() =&gt; {{
      scriptQueue.slice(2).forEach(loadScript);
    }}, 3000);
  }}
}}

// Start after DOM is ready
if (document.readyState === 'loading') {{
  document.addEventListener('DOMContentLoaded', initScripts);
}} else {{
  initScripts();
}}
&lt;/script&gt;

&lt;!-- For analytics that don't need main thread: use Partytown --&gt;
&lt;!-- https://partytown.builder.io — moves scripts to Web Worker --&gt;
&lt;script&gt;
  // partytown config: run GTM in a worker thread
  partytown = {{ forward: ['dataLayer.push'] }};
&lt;/script&gt;
&lt;script src="/~partytown/partytown.js"&gt;&lt;/script&gt;
&lt;script type="text/partytown" src="https://www.googletagmanager.com/gtm.js?id=GTM-XXX"&gt;&lt;/script&gt;</code></pre>
</div>
</div>
</div>'''


def code_example_render_blocking(data):
    """Generate code example for render-blocking AEM client libraries."""
    items = _get_raw_items(data, "render-blocking-insight", "render-blocking-resources")
    if not items:
        return ""

    aem_libs = []
    other_libs = []
    for item in items[:35]:
        url = item.get("url", "")
        wm = item.get("wastedMs", 0)
        if not url:
            continue
        fname = filename_from_url(url)
        if "clientlibs" in url or "etc.clientlibs" in url:
            # Extract AEM component path
            # e.g. /etc.clientlibs/cupra-website/components/content/info/content -> info/content
            match = re.search(r'/components/(?:content|feature|page)/(.+?)/', url)
            component = match.group(1) if match else fname
            aem_libs.append({"url": url, "component": component, "fname": fname, "wasted_ms": wm})
        else:
            other_libs.append({"url": url, "fname": fname, "wasted_ms": wm})

    if not aem_libs:
        return ""

    # Group AEM libs by component
    components = {}
    for lib in aem_libs:
        comp = lib["component"]
        if comp not in components:
            components[comp] = []
        components[comp].append(lib)

    comp_list = "\n".join(
        f'  # {comp[:45]:45s} ({len(libs)} file{"s" if len(libs)>1 else ""})'
        for comp, libs in sorted(components.items())
    )

    # Pick specific examples for the code
    examples = list(components.keys())[:6]

    return f'''<div class="code-example">
<h4>Defer {len(aem_libs)} render-blocking AEM ClientLibs</h4>
<p class="code-desc">These AEM component ClientLibrary CSS/JS files block rendering. {len(components)} distinct components:</p>
<pre class="code-info"><code>{comp_list}</code></pre>

<div class="code-block-pair">
<div class="code-bad">
<div class="code-label">&#10060; Current: All clientlibs in &lt;head&gt; block render</div>
<pre><code>&lt;!-- In your AEM page component (e.g. page.html / customheaderlibs.html) --&gt;
&lt;sly data-sly-use.clientLib="/libs/granite/sightly/templates/clientlib.html"&gt;
  &lt;!-- These ALL block rendering --&gt;
  ${{clientLib.css @ categories='cupra-website.components.scrollytelling'}};
  ${{clientLib.css @ categories='cupra-website.components.trim-table'}};
  ${{clientLib.css @ categories='cupra-website.components.diagonal'}};
  ${{clientLib.css @ categories='cupra-website.components.cc-lite'}};
  ${{clientLib.js  @ categories='cupra-website.components.vdm'}};
  &lt;!-- ... {len(aem_libs)} total render-blocking requests --&gt;
&lt;/sly&gt;</code></pre>
</div>
<div class="code-good">
<div class="code-label">&#9989; Fix: Split critical vs deferred, use async loading patterns</div>
<pre><code>&lt;!-- STEP 1: In customheaderlibs.html — only critical above-fold CSS --&gt;
&lt;sly data-sly-use.clientLib="/libs/granite/sightly/templates/clientlib.html"&gt;
  &lt;!-- ONLY hero + global nav CSS in head (critical path) --&gt;
  ${{clientLib.css @ categories='cupra-website.critical'}};
&lt;/sly&gt;

&lt;!-- STEP 2: In customfooterlibs.html — defer everything else --&gt;
&lt;sly data-sly-use.clientLib="/libs/granite/sightly/templates/clientlib.html"&gt;
  &lt;!-- Component JS: defer all, they're below the fold --&gt;
  ${{clientLib.js @ categories='cupra-website.components.deferred' loading='defer'}};
&lt;/sly&gt;

&lt;!-- STEP 3: For below-fold component CSS, use media="print" trick --&gt;
&lt;link rel="stylesheet"
      href="/etc.clientlibs/cupra-website/components/feature/scrollytelling/..."
      media="print" onload="this.media='all'"&gt;

&lt;!-- STEP 4: AEM clientlib categories restructure (content-policy.xml):
  Create two categories per component:
  - cupra-website.COMPONENT.critical  (above-fold CSS only)
  - cupra-website.COMPONENT.deferred  (everything else)

  Components to defer (not visible on initial viewport):
{chr(10).join(f"    - {comp}" for comp in examples)}
--&gt;</code></pre>
</div>
</div>
</div>'''


# ---------------------------------------------------------------------------
# TOP ACTIONS section — the main narrative summary
# ---------------------------------------------------------------------------

def build_top_actions_html(mobile, desktop):
    """
    Build the 'Top Actions' narrative section — the most valuable part of the report.
    This combines data from opportunities, diagnostics, and raw audits to produce
    actionable, specific recommendations with code examples.
    """
    sections = []

    # 1. Unused JavaScript
    js_code = code_example_unused_js(mobile)
    if not js_code:
        js_code = code_example_unused_js(desktop)
    if js_code:
        # Get savings numbers
        mob_savings = 0
        desk_savings = 0
        for opp in mobile.get("opportunities", []):
            if "javascript" in opp.get("id", "").lower() or "javascript" in opp.get("title", "").lower():
                mob_savings = opp.get("savings_bytes", 0)
        for opp in desktop.get("opportunities", []):
            if "javascript" in opp.get("id", "").lower() or "javascript" in opp.get("title", "").lower():
                desk_savings = opp.get("savings_bytes", 0)
        savings = max(mob_savings, desk_savings)
        mob_ms = 0
        for opp in mobile.get("opportunities", []):
            if "javascript" in opp.get("id", "").lower():
                mob_ms = opp.get("savings_ms", 0)

        sections.append(f'''<div class="top-action">
  <div class="top-action-header">
    <span class="top-action-num">1</span>
    <div>
      <h3>Reduce unused JavaScript</h3>
      <p class="top-action-impact">Potential savings: <strong>{format_bytes(savings)}</strong>
      {f" / <strong>{format_ms(mob_ms)}</strong> on mobile" if mob_ms else ""}</p>
    </div>
  </div>
  {js_code}
</div>''')

    # 2. CLS
    mob_cls = mobile.get("metrics", {}).get("cumulative-layout-shift", {})
    desk_cls = desktop.get("metrics", {}).get("cumulative-layout-shift", {})
    mob_cls_val = mob_cls.get("value", 0) or 0
    desk_cls_val = desk_cls.get("value", 0) or 0
    worst_cls = max(mob_cls_val, desk_cls_val)

    if worst_cls > 0.1:
        cls_data = desktop if desk_cls_val >= mob_cls_val else mobile
        cls_code = code_example_cls(cls_data)
        if cls_code:
            sections.append(f'''<div class="top-action">
  <div class="top-action-header">
    <span class="top-action-num">{len(sections) + 1}</span>
    <div>
      <h3>Fix Cumulative Layout Shift (CLS)</h3>
      <p class="top-action-impact">Current: <strong class="poor-text">{worst_cls:.3f}</strong>
        ({"mobile" if mob_cls_val >= desk_cls_val else "desktop"})
        — Target: &lt; 0.1</p>
    </div>
  </div>
  {cls_code}
</div>''')

    # 3. Cache policy
    cache_code = code_example_cache(mobile)
    if not cache_code:
        cache_code = code_example_cache(desktop)
    if cache_code:
        sections.append(f'''<div class="top-action">
  <div class="top-action-header">
    <span class="top-action-num">{len(sections) + 1}</span>
    <div>
      <h3>Improve cache policy</h3>
      <p class="top-action-impact">Multiple static assets served with short cache lifetimes</p>
    </div>
  </div>
  {cache_code}
</div>''')

    # 4. Main thread work
    mt_code = code_example_main_thread(mobile)
    if not mt_code:
        mt_code = code_example_main_thread(desktop)
    if mt_code:
        mob_tbt = mobile.get("metrics", {}).get("total-blocking-time", {}).get("value", 0) or 0
        desk_tbt = desktop.get("metrics", {}).get("total-blocking-time", {}).get("value", 0) or 0
        sections.append(f'''<div class="top-action">
  <div class="top-action-header">
    <span class="top-action-num">{len(sections) + 1}</span>
    <div>
      <h3>Reduce main-thread work</h3>
      <p class="top-action-impact">TBT: <strong class="poor-text">{format_ms(mob_tbt)}</strong> mobile /
        <strong class="poor-text">{format_ms(desk_tbt)}</strong> desktop — Target: &lt; 200ms</p>
    </div>
  </div>
  {mt_code}
</div>''')

    # 5. Render-blocking
    rb_code = code_example_render_blocking(mobile)
    if not rb_code:
        rb_code = code_example_render_blocking(desktop)
    if rb_code:
        sections.append(f'''<div class="top-action">
  <div class="top-action-header">
    <span class="top-action-num">{len(sections) + 1}</span>
    <div>
      <h3>Defer render-blocking requests</h3>
      <p class="top-action-impact">AEM ClientLibs CSS/JS loading synchronously in &lt;head&gt;</p>
    </div>
  </div>
  {rb_code}
</div>''')

    if not sections:
        return ""

    return f'''<div class="card top-actions-card">
  <h2>&#128293; Top Actions — What to Fix First</h2>
  <p class="section-desc">Prioritized by performance impact. Each action includes the specific resources
  and code examples showing exactly what to change.</p>
  {"".join(sections)}
</div>'''


# ---------------------------------------------------------------------------
# Build & combine actions for the priority table
# ---------------------------------------------------------------------------

def build_actions(mobile_data, desktop_data):
    action_map = {}

    def add_opp(opp, strategy):
        aid = opp["id"]
        if aid not in action_map:
            action_map[aid] = {
                "id": aid, "title": opp["title"],
                "description": opp.get("description", ""), "type": "opportunity",
                "mobile_savings_ms": 0, "desktop_savings_ms": 0,
                "mobile_savings_bytes": 0, "desktop_savings_bytes": 0,
                "display_value": {"mobile": "", "desktop": ""}, "impact_score": 0,
                "items_mobile": [], "items_desktop": [],
            }
        e = action_map[aid]
        if strategy == "mobile":
            e["mobile_savings_ms"] = opp.get("savings_ms", 0)
            e["mobile_savings_bytes"] = opp.get("savings_bytes", 0)
            e["display_value"]["mobile"] = opp.get("display_value", "")
            e["items_mobile"] = opp.get("items", [])
        else:
            e["desktop_savings_ms"] = opp.get("savings_ms", 0)
            e["desktop_savings_bytes"] = opp.get("savings_bytes", 0)
            e["display_value"]["desktop"] = opp.get("display_value", "")
            e["items_desktop"] = opp.get("items", [])

    def add_diag(diag, strategy):
        aid = diag["id"]
        if aid not in action_map:
            action_map[aid] = {
                "id": aid, "title": diag["title"],
                "description": diag.get("description", ""), "type": "diagnostic",
                "mobile_savings_ms": 0, "desktop_savings_ms": 0,
                "mobile_savings_bytes": 0, "desktop_savings_bytes": 0,
                "display_value": {"mobile": "", "desktop": ""}, "impact_score": 0,
                "items_mobile": [], "items_desktop": [],
            }
        e = action_map[aid]
        if strategy == "mobile":
            e["display_value"]["mobile"] = diag.get("display_value", "")
            e["items_mobile"] = diag.get("items", [])
        else:
            e["display_value"]["desktop"] = diag.get("display_value", "")
            e["items_desktop"] = diag.get("items", [])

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

    return sorted(action_map.values(), key=lambda x: -x["impact_score"])


# ---------------------------------------------------------------------------
# Render helpers for metrics + actions table
# ---------------------------------------------------------------------------

def render_metric_card(metric):
    val_str = metric.get("display_value", "N/A")
    status = metric.get("status", "unknown")
    cls = status_color(status)
    badge = {"good": "&#9989; Good", "needs_improvement": "&#9888;&#65039; Needs work",
             "poor": "&#10060; Poor", "unknown": "–"}.get(status, "–")
    cwv_badge = '<span class="cwv-badge">Core Web Vital</span>' if metric.get("is_cwv") else ""

    thresh = metric.get("thresholds", {})
    unit = metric.get("unit", "ms")
    good_str = format_value(thresh.get("good"), unit) if thresh else ""
    needs_str = format_value(thresh.get("needs_improvement"), unit) if thresh else ""
    threshold_text = f"<div class='threshold'>Good: &lt;{good_str} &middot; Needs work: &lt;{needs_str}</div>" if good_str else ""

    return f'''<div class="metric-card {cls}">
  <div class="metric-header"><span class="metric-name">{metric["name"]}</span>{cwv_badge}</div>
  <div class="metric-value">{val_str}</div>
  <div class="metric-status {cls}">{badge}</div>
  {threshold_text}
</div>'''


def render_action_row(i, action):
    type_label = "&#128295; Opportunity" if action["type"] == "opportunity" else "&#128269; Diagnostic"
    ms_m = action["mobile_savings_ms"]
    ms_d = action["desktop_savings_ms"]
    by_m = action["mobile_savings_bytes"]
    by_d = action["desktop_savings_bytes"]

    parts = []
    if ms_m > 0: parts.append(f"&#128241; ~{format_ms(ms_m)}")
    if ms_d > 0: parts.append(f"&#128421;&#65039; ~{format_ms(ms_d)}")
    if not parts and by_m > 0: parts.append(f"&#128241; ~{format_bytes(by_m)}")
    if not parts and by_d > 0: parts.append(f"&#128421;&#65039; ~{format_bytes(by_d)}")
    savings_html = "<br>".join(f'<span class="savings">{s}</span>' for s in parts) if parts else "—"

    desc = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', action.get("description", ""))
    desc_html = f'<div class="action-desc">{esc(desc[:250])}{"..." if len(desc) > 250 else ""}</div>' if desc else ""

    imp = action["impact_score"]
    impact_label = (
        '<span class="impact-badge high">High Impact</span>' if imp > 2000
        else '<span class="impact-badge medium">Medium Impact</span>' if imp > 500
        else '<span class="impact-badge low">Low Impact</span>'
    )

    all_items = action.get("items_mobile", []) or action.get("items_desktop", [])
    if not all_items:
        all_items = action.get("items_desktop", [])
    resources_html = render_resource_items(all_items, f"{i}_{action['id']}")

    return f'''<tr>
  <td class="rank">#{i + 1}</td>
  <td>
    <div class="action-title">{esc(action["title"])} {impact_label} <span class="action-type-inline">{type_label}</span></div>
    {desc_html}{resources_html}
  </td>
  <td class="action-savings">{savings_html}</td>
</tr>'''


# ---------------------------------------------------------------------------
# Main HTML generation
# ---------------------------------------------------------------------------

def generate_html(data, url):
    mobile = data.get("mobile", {})
    desktop = data.get("desktop", {})

    if mobile.get("error") and desktop.get("error"):
        return f"<html><body><h1>Error</h1><p>Mobile: {mobile['error']}</p><p>Desktop: {desktop['error']}</p></body></html>"

    fetch_time = mobile.get("fetch_time") or desktop.get("fetch_time", "")
    try:
        dt = datetime.fromisoformat(fetch_time.replace("Z", "+00:00"))
        fetch_date = dt.strftime("%B %d, %Y at %H:%M UTC")
    except Exception:
        fetch_date = fetch_time or datetime.now().strftime("%B %d, %Y")

    lh_version = mobile.get("lighthouse_version") or desktop.get("lighthouse_version", "")

    # Scores
    def scores_html(d, label, icon):
        s = d.get("scores", {})
        if not s:
            return f'<div class="strategy-scores"><div class="strategy-label">{icon} {label}</div><p class="error-msg">Data unavailable</p></div>'
        gauges = ""
        for cat, lbl in [("performance", "Performance"), ("accessibility", "Accessibility"),
                         ("best-practices", "Best Practices"), ("seo", "SEO")]:
            sc = s.get(cat, 0)
            gauges += f'<div class="gauge-item">{gauge_svg(sc, 72)}<div class="gauge-label">{lbl}</div></div>'
        return f'<div class="strategy-scores"><div class="strategy-label">{icon} {label}</div><div class="gauges">{gauges}</div></div>'

    scores_section = scores_html(mobile, "Mobile", "&#128241;") + scores_html(desktop, "Desktop", "&#128421;&#65039;")

    # Metrics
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

    metrics_section = metrics_html(mobile, "Mobile", "&#128241;") + metrics_html(desktop, "Desktop", "&#128421;&#65039;")

    # CWV quick check
    cwv_checks = []
    for mid, name, icon in [("largest-contentful-paint", "LCP", "&#9889;"),
                             ("interaction-to-next-paint", "INP", "&#128070;"),
                             ("cumulative-layout-shift", "CLS", "&#128208;")]:
        mob_m = mobile.get("metrics", {}).get(mid, {})
        desk_m = desktop.get("metrics", {}).get(mid, {})
        mob_val = mob_m.get("display_value", "N/A")
        desk_val = desk_m.get("display_value", "N/A")
        mob_ok = mob_m.get("status") == "good"
        desk_ok = desk_m.get("status") == "good"
        cwv_checks.append(f'''<div class="cwv-check">
  <span class="cwv-icon">{icon}</span><span class="cwv-name">{name}</span>
  <span class="cwv-val">&#128241; {mob_val} {"&#9989;" if mob_ok else "&#10060;"}</span>
  <span class="cwv-val">&#128421;&#65039; {desk_val} {"&#9989;" if desk_ok else "&#10060;"}</span>
</div>''')
    cwv_section = "".join(cwv_checks)

    # Top Actions with code examples
    top_actions_html = build_top_actions_html(mobile, desktop)

    # All actions table
    actions = build_actions(mobile, desktop)
    action_rows = "".join(render_action_row(i, a) for i, a in enumerate(actions))

    mob_perf = mobile.get("scores", {}).get("performance", 0)
    desk_perf = desktop.get("scores", {}).get("performance", 0)
    mob_cls = score_color(mob_perf)
    desk_cls = score_color(desk_perf)

    html = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Lighthouse Report — {esc(url)}</title>
<style>
  :root {{
    --good: #0CCE6B; --needs: #FFA400; --poor: #FF4E42;
    --good-bg: #f0fff6; --needs-bg: #fff8e8; --poor-bg: #fff1f0;
    --border: #e8eaed; --text: #1f2937; --muted: #6b7280;
    --radius: 12px; --shadow: 0 1px 3px rgba(0,0,0,.1), 0 4px 16px rgba(0,0,0,.06);
    --code-bg: #1e1e2e; --code-text: #cdd6f4;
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
  .section-desc {{ color: var(--muted); font-size: 0.83rem; margin-bottom: 18px; line-height: 1.5; }}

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

  /* CWV */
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

  /* ============================================================
     TOP ACTIONS — Code examples section
     ============================================================ */
  .top-actions-card {{ border-left: 4px solid var(--poor); }}
  .top-actions-card h2 {{ font-size: 1.3rem; color: #dc2626; }}
  .top-action {{
    border: 1px solid var(--border); border-radius: 10px;
    padding: 20px; margin-bottom: 18px; background: #fafbfc;
  }}
  .top-action-header {{
    display: flex; align-items: flex-start; gap: 14px; margin-bottom: 16px;
  }}
  .top-action-num {{
    background: linear-gradient(135deg, #dc2626, #f97316);
    color: white; width: 32px; height: 32px; border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    font-weight: 800; font-size: 0.9rem; flex-shrink: 0;
  }}
  .top-action h3 {{ font-size: 1.05rem; font-weight: 700; margin-bottom: 2px; }}
  .top-action-impact {{ font-size: 0.82rem; color: var(--muted); }}
  .poor-text {{ color: var(--poor); }}

  .code-example {{ margin-bottom: 18px; }}
  .code-example h4 {{
    font-size: 0.88rem; font-weight: 700; margin-bottom: 6px;
    color: #1e3a5f; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px;
  }}
  .code-desc {{
    font-size: 0.82rem; color: #4b5563; line-height: 1.5; margin-bottom: 10px;
  }}
  .code-desc code {{ background: #f0f4ff; padding: 1px 4px; border-radius: 3px; font-size: 0.8rem; }}

  .code-block-pair {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
  }}
  @media (max-width: 800px) {{
    .code-block-pair {{ grid-template-columns: 1fr; }}
  }}
  .code-bad, .code-good {{
    border-radius: 8px; overflow: hidden;
  }}
  .code-bad {{ border: 1px solid #fca5a5; }}
  .code-good {{ border: 1px solid #86efac; }}
  .code-label {{
    padding: 6px 12px; font-size: 0.75rem; font-weight: 600;
  }}
  .code-bad .code-label {{ background: #fef2f2; color: #dc2626; }}
  .code-good .code-label {{ background: #f0fdf4; color: #16a34a; }}

  pre {{ margin: 0; }}
  pre code, pre.code-info code {{
    display: block; padding: 12px 14px; font-size: 0.76rem; line-height: 1.55;
    font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', monospace;
    overflow-x: auto; white-space: pre; tab-size: 2;
  }}
  .code-bad pre code {{ background: #1a1a2e; color: #fca5a5; }}
  .code-good pre code {{ background: #0f172a; color: #86efac; }}
  pre.code-info {{ margin-bottom: 10px; }}
  pre.code-info code {{
    background: #f1f5f9; color: #475569; border-radius: 6px;
    border: 1px solid #e2e8f0;
  }}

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
    .top-action {{ padding: 14px; }}
  }}
</style>
</head>
<body>

<div class="header">
  <h1>&#128269; Lighthouse Performance Report</h1>
  <div class="url">{esc(url)}</div>
  <div class="meta">Generated {esc(fetch_date)} &middot; Lighthouse {esc(lh_version)}</div>
</div>

<div class="container">

  <!-- Summary bar -->
  <div class="summary-bar">
    <div class="summary-item {mob_cls}">
      <div class="s-score">{mob_perf}</div>
      <div class="s-label">&#128241; Mobile Performance</div>
    </div>
    <div class="summary-item {desk_cls}">
      <div class="s-score">{desk_perf}</div>
      <div class="s-label">&#128421;&#65039; Desktop Performance</div>
    </div>
    <div class="summary-item">
      <div class="s-score" style="font-size:1.3rem">{len(actions)}</div>
      <div class="s-label">Actions to fix</div>
    </div>
  </div>

  <!-- Core Web Vitals -->
  <div class="card">
    <h2>&#127919; Core Web Vitals</h2>
    <div class="cwv-row">{cwv_section}</div>
  </div>

  <!-- TOP ACTIONS — The main deliverable -->
  {top_actions_html}

  <!-- Category Scores -->
  <div class="card">
    <h2>&#128202; All Category Scores</h2>
    <div class="scores-wrapper">{scores_section}</div>
  </div>

  <!-- Detailed Metrics -->
  <div class="card">
    <h2>&#9889; Performance Metrics</h2>
    {metrics_section}
  </div>

  <!-- Full Actions table -->
  <div class="card">
    <h2>&#128640; All Issues — Prioritized</h2>
    <p class="section-desc">
      Complete list ranked by estimated impact (mobile weighted 2x desktop).
      Click "Show affected resources" to see exact files.
    </p>
    {f'<table class="actions-table"><thead><tr><th>#</th><th>What to fix</th><th>Est. savings</th></tr></thead><tbody>{action_rows}</tbody></table>' if actions else '<p class="no-actions">&#127881; No significant issues found!</p>'}
  </div>

</div>

<div class="footer">
  Data: Google PageSpeed Insights API &amp; Chrome UX Report &middot;
  Scores 0–100: Good &#8805; 90 &middot; Needs improvement &#8805; 50 &middot; Poor &lt; 50
</div>

<script>
function toggleResources(uid) {{
  var el = document.getElementById('res_' + uid);
  var btn = el.previousElementSibling;
  if (el.style.display === 'none') {{
    el.style.display = 'block';
    btn.innerHTML = btn.innerHTML.replace('&#9654;', '&#9660;').replace('Show', 'Hide');
    btn.classList.add('open');
  }} else {{
    el.style.display = 'none';
    btn.innerHTML = btn.innerHTML.replace('&#9660;', '&#9654;').replace('Hide', 'Show');
    btn.classList.remove('open');
  }}
}}
</script>

</body>
</html>'''
    return html


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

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
