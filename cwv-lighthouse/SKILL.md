---
name: cwv-lighthouse
description: >
  Generates a comprehensive, self-contained HTML performance report for any URL using
  Google's PageSpeed Insights API (Lighthouse). Covers Core Web Vitals (LCP, INP, CLS),
  all Lighthouse category scores (Performance, Accessibility, Best Practices, SEO),
  a "Top Actions" section with code-level fix examples (before/after snippets showing
  exactly what to change), and a prioritized action plan where each item includes the
  specific files/resources to fix — not generic advice, but exact script names, image
  URLs, and CSS files from the actual page. Analyzes both mobile and desktop in a single run.

  Use this skill whenever the user asks to: audit a website's performance, check Core Web
  Vitals, run Lighthouse, analyze page speed, benchmark a URL, find performance issues,
  improve SEO scores, check LCP/CLS/INP, or get a list of web performance improvements.
  Even casual phrasings like "how fast is my site?", "is my website slow?", or "why is
  my page score low?" should trigger this skill.
---

# CWV / Lighthouse Report Skill

This skill fetches PageSpeed Insights data via Google's API and generates a self-contained
HTML report. The defining features:

1. **Top Actions with code examples** — before/after code snippets showing developers
   exactly what to change (e.g., how to consolidate GTM tags, fix CLS with CSS, defer
   AEM ClientLibs, configure cache headers, stagger third-party script loading).
2. **Specific resources** — every action item names the actual files/URLs from the page,
   not generic advice.

## What you'll produce

- A **single HTML file** — fully self-contained, opens in any browser
- **Mobile + Desktop** analysis side-by-side
- **Core Web Vitals** quick-check: LCP, INP, CLS pass/fail at a glance
- **All Lighthouse categories**: Performance, Accessibility, Best Practices, SEO
- **🔥 Top Actions section** — the most impactful issues with code-level fix examples
  (before/after code blocks, CSS snippets, HTML restructuring patterns)
- **Prioritized action table** — all issues with expandable "Show affected resources"
  buttons. Mobile weighted 2× desktop.

## Workflow

### Step 1 — Get the URL

Extract the URL from the user's message. If none provided, ask for one.
Normalize to a full URL (e.g. `example.com` → `https://example.com`).

### Step 2 — Fetch the data

> **API key resolution (automatic):** The script now loads `.env` files automatically.
> Priority: `--api-key` flag → `PAGESPEED_INSIGHTS_API_KEY` env var → `.env` file in
> workspace → no key (rate-limited).
>
> The user can create a `.env` file in their workspace folder containing:
> ```
> PAGESPEED_INSIGHTS_API_KEY=AIzaSy...
> ```
> The script will find and load it automatically.

```bash
# Simplest (relies on .env or env var):
python <SKILL_DIR>/scripts/fetch_psi.py "<url>" \
  --output /tmp/psi_data.json

# Or pass the key explicitly:
python <SKILL_DIR>/scripts/fetch_psi.py "<url>" \
  --api-key "<key>" \
  --output /tmp/psi_data.json
```

The script fetches both mobile and desktop (with a 1s delay between them) and saves
structured data including:
- Extracted opportunities and diagnostics with specific resource URLs
- **Raw audit details** for enriched reporting (cache-insight, render-blocking-insight,
  third-parties-insight, cls-culprits-insight, unused-javascript, mainthread-work-breakdown,
  and more) — these power the code examples in the HTML report.

If the fetch fails (rate limit, network error, invalid URL), tell the user clearly and suggest:
1. Creating a `.env` file with `PAGESPEED_INSIGHTS_API_KEY=your_key` (free from https://console.cloud.google.com/)
2. Waiting 60 seconds and trying again
3. Checking the URL is publicly accessible

### Step 3 — Generate the HTML report

```bash
python <SKILL_DIR>/scripts/generate_report.py /tmp/psi_data.json \
  --output "<OUTPUT_PATH>/lighthouse_report_<slug>.html"
```

Use a domain slug in the filename: `https://www.example.com` → `lighthouse_report_example-com.html`

The report now includes a **"🔥 Top Actions — What to Fix First"** section with:
- Numbered, prioritized actions
- Before/after code examples for each issue type:
  - **Unused JS**: GTM consolidation, lazy-loading third-party widgets
  - **CLS**: CSS fixes for layout shift culprits, reserving space, using transforms
  - **Cache**: Apache/Nginx cache header configuration, self-hosting strategy
  - **Main thread**: Script staggering with requestIdleCallback, Partytown for Web Workers
  - **Render-blocking**: AEM ClientLib restructuring (critical vs deferred categories)

### Step 4 — Give a text summary IN your response

After linking the HTML file, write a **focused text summary** in your conversational response.
This is what the user reads first — make it actionable and specific.

The summary structure (keep it concise, no headers for "Goals" or "Strengths to maintain"):

```
**[URL]** — [date]

📱 Mobile Performance: [score]/100 ([Good/Needs Work/Poor])
🖥️ Desktop Performance: [score]/100 ([Good/Needs Work/Poor])

**Core Web Vitals:**
• LCP: [value] [✅/❌] ([Good/Needs improvement/Poor])
• INP: [value] [✅/❌]
• CLS: [value] [✅/❌]

**Top actions (highest impact first):**
1. **[Action title]** — [specific what]: e.g., "3 render-blocking scripts: analytics.js (450ms savings), fonts.css (210ms savings), chat-widget.js (180ms savings)"
2. **[Action title]** — [specific what]: e.g., "5 images not in WebP: hero-banner.jpg (185 KB), product-01.png (92 KB)…"
3. ...

Full report with all details and code examples: [link]
```

The key: **be specific in the text summary too**. Pull the actual resource names from the JSON data
(`/tmp/psi_data.json`) when writing the action items.

### Where to find specific resources in the data

After running `fetch_psi.py`, the JSON data at `/tmp/psi_data.json` has this structure:

```json
{
  "mobile": {
    "opportunities": [
      {
        "id": "unused-javascript",
        "title": "Reduce unused JavaScript",
        "savings_ms": 4050,
        "savings_bytes": 1052686,
        "items": [
          {"url": "https://cdn.example.com/widget.js", "wasted_bytes": 311121, "total_bytes": 460259},
          {"url": "https://www.googletagmanager.com/gtag/js?id=G-XXX", "wasted_bytes": 102398}
        ]
      }
    ],
    "diagnostics": [...],
    "raw_audits": {
      "cache-insight": {
        "title": "Use efficient cache lifetimes",
        "items": [
          {"url": "https://cdn.example.com/widget.js", "totalBytes": 460986, "cacheLifetimeMs": 0}
        ]
      },
      "render-blocking-insight": {
        "items": [
          {"url": "https://example.com/etc.clientlibs/...", "wastedMs": 0}
        ]
      },
      "third-parties-insight": {
        "items": [
          {"entity": {"text": "Google Tag Manager"}, "transferSize": 1180000, "blockingTime": 0}
        ]
      }
    }
  }
}
```

The `raw_audits` field contains detailed audit data from the Lighthouse API, including
newer audit names (e.g. `cache-insight`, `render-blocking-insight`, `cls-culprits-insight`).
This data powers the code examples in the HTML report.

## Key things to get right

**Always run both mobile and desktop** — the script handles this automatically.

**Be specific, not generic.** Generic advice like "optimize images" is not useful on its own.
Always name the specific resources when the data has them.

**Mobile is the priority.** Frame the summary around mobile first. Google uses mobile-first
indexing. If mobile performance is significantly worse than desktop, call that out.

**Keep the text summary focused.** No need for sections like "Strengths to Maintain" or
"Goals" — the user just wants to know what's broken and what to fix first.

**If one strategy fails**, generate the report with whatever data you have and note the gap.

## Understanding the output

**Scores (0–100)**: ≥90 = Good, 50–89 = Needs Improvement, <50 = Poor

**Core Web Vitals thresholds**:
| Metric | Good | Needs Work | Poor |
|---|---|---|---|
| LCP | < 2.5s | < 4.0s | ≥ 4.0s |
| INP | < 200ms | < 500ms | ≥ 500ms |
| CLS | < 0.1 | < 0.25 | ≥ 0.25 |

**Report sections**:
- 🔥 **Top Actions** — The headline feature. Code-level before/after examples for the
  highest-impact issues. Developers can copy-paste these as starting points.
- 🔧 **Opportunity** — Measurable savings with expandable resource lists.
- 🔍 **Diagnostic** — Issues without a direct savings estimate (e.g. excessive DOM size,
  long main-thread tasks).

**Impact ranking**: Opportunities are sorted by estimated ms savings, with mobile weighted 2×
desktop (reflecting Google's mobile-first indexing signal).

## .env file support

The `fetch_psi.py` script automatically searches for `.env` files in these locations:
1. Current working directory
2. Cowork workspace mount (`/sessions/*/mnt/claude/.env`)
3. User's home directory

The `.env` file format is simple:
```
# PageSpeed Insights API key (free from Google Cloud Console)
PAGESPEED_INSIGHTS_API_KEY=AIzaSy...
```

Variables already set in the environment take precedence over `.env` values.
