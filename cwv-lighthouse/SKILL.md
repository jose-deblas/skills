---
name: cwv-lighthouse
description: >
  Generates a comprehensive, self-contained HTML performance report for any URL using
  Google's PageSpeed Insights API (Lighthouse). Covers Core Web Vitals (LCP, INP, CLS),
  all Lighthouse category scores (Performance, Accessibility, Best Practices, SEO),
  and a prioritized action plan where each item includes the specific files/resources
  to fix — not generic advice, but exact script names, image URLs, and CSS files from
  the actual page. Analyzes both mobile and desktop in a single run.

  Use this skill whenever the user asks to: audit a website's performance, check Core Web
  Vitals, run Lighthouse, analyze page speed, benchmark a URL, find performance issues,
  improve SEO scores, check LCP/CLS/INP, or get a list of web performance improvements.
  Even casual phrasings like "how fast is my site?", "is my website slow?", or "why is
  my page score low?" should trigger this skill.
---

# CWV / Lighthouse Report Skill

This skill fetches PageSpeed Insights data via Google's API and generates a self-contained
HTML report. The defining feature: every action item in the report includes the specific
resources (file names, URLs, sizes) from the actual page — not just "optimize images" but
*which* images, with their URLs and sizes.

## What you'll produce

- A **single HTML file** — fully self-contained, opens in any browser
- **Mobile + Desktop** analysis side-by-side
- **Core Web Vitals** quick-check: LCP, INP, CLS pass/fail at a glance
- **All Lighthouse categories**: Performance, Accessibility, Best Practices, SEO
- **Prioritized action table** — each item shows the specific files/scripts/images to fix,
  expandable with a "Show affected resources" button. Mobile weighted 2× desktop.

## Workflow

### Step 1 — Get the URL

Extract the URL from the user's message. If none provided, ask for one.
Normalize to a full URL (e.g. `example.com` → `https://example.com`).

### Step 2 — Fetch the data

> **API key (recommended):** The script automatically reads the `PAGESPEED_INSIGHTS_API_KEY`
> environment variable — no extra flags needed if it's set. A key avoids rate limits and is
> free to obtain at https://console.cloud.google.com/
> Priority: `--api-key` flag → `PAGESPEED_INSIGHTS_API_KEY` env var → no key (rate-limited)

```bash
# With env var set (preferred — no flag needed):
python <SKILL_DIR>/scripts/fetch_psi.py "<url>" \
  --output /tmp/psi_data.json

# Or pass the key explicitly:
python <SKILL_DIR>/scripts/fetch_psi.py "<url>" \
  --api-key "<key>" \
  --output /tmp/psi_data.json
```

The script fetches both mobile and desktop (with a 1s delay between them) and saves
structured data including the specific resources affected by each audit finding.

If the fetch fails (rate limit, network error, invalid URL), tell the user clearly and suggest:
1. Setting the `PAGESPEED_INSIGHTS_API_KEY` environment variable (free key from https://console.cloud.google.com/)
2. Waiting 60 seconds and trying again
3. Checking the URL is publicly accessible

### Step 3 — Generate the HTML report

```bash
python <SKILL_DIR>/scripts/generate_report.py /tmp/psi_data.json \
  --output "<OUTPUT_PATH>/lighthouse_report_<slug>.html"
```

Use a domain slug in the filename: `https://www.example.com` → `lighthouse_report_example-com.html`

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

Full report with all details: [link]
```

The key: **be specific in the text summary too**. Pull the actual resource names from the JSON data
(`/tmp/psi_data.json`) when writing the action items. Don't just say "optimize images" — say
*which* images. Don't just say "eliminate render-blocking" — name the scripts.

### Where to find specific resources in the data

After running `fetch_psi.py`, the JSON data at `/tmp/psi_data.json` has this structure:

```json
{
  "mobile": {
    "opportunities": [
      {
        "id": "render-blocking-resources",
        "title": "Eliminate render-blocking resources",
        "savings_ms": 840,
        "items": [
          {"url": "https://example.com/style.css", "wasted_ms": 450, "total_bytes": 15000},
          {"url": "https://example.com/analytics.js", "wasted_ms": 390, "total_bytes": 8200}
        ]
      }
    ],
    "diagnostics": [
      {
        "id": "uses-webp-images",
        "title": "Serve images in next-gen formats",
        "items": [
          {"url": "https://example.com/hero.jpg", "wasted_bytes": 185000},
          {"url": "https://example.com/product.png", "wasted_bytes": 92000}
        ]
      }
    ]
  }
}
```

Read the JSON data directly (e.g. with Python or jq) to pull specific resource names into
your text summary. This is what makes the report genuinely useful to a developer.

## Key things to get right

**Always run both mobile and desktop** — the script handles this automatically.

**Be specific, not generic.** Generic advice like "optimize images" is not useful on its own.
Always name the specific resources when the data has them. Treat this like you're a senior
developer who has actually looked at the page — because the API data lets you do exactly that.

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

**Action types in the HTML report**:
- 🔧 **Opportunity** — Measurable savings. The expandable "Show affected resources" reveals
  the specific files. The savings come from the Lighthouse audit data.
- 🔍 **Diagnostic** — Issues without a direct savings estimate (e.g. excessive DOM size,
  long main-thread tasks). Still important for reliability and responsiveness.

**Impact ranking**: Opportunities are sorted by estimated ms savings, with mobile weighted 2×
desktop (reflecting Google's mobile-first indexing signal).
