#!/usr/bin/env python3
"""
fetch_psi.py — Fetches PageSpeed Insights data for a URL (mobile + desktop).

Usage:
    python fetch_psi.py <url> [--api-key <key>] [--output <path>]

API Key (optional but recommended to avoid rate limits):
    Priority order:
      1. --api-key <key>              command-line flag
      2. PAGESPEED_INSIGHTS_API_KEY   environment variable
      3. .env file in workspace       (auto-loaded from common locations)
    Get a free key at https://console.cloud.google.com/

Output:
    Writes a JSON file with both mobile and desktop results to <output> path.
    Defaults to ./psi_data.json
"""

import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.parse
import urllib.error

PSI_API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

CATEGORIES = ["performance", "accessibility", "best-practices", "seo"]

CORE_WEB_VITALS = {
    "largest-contentful-paint": {
        "name": "LCP (Largest Contentful Paint)",
        "description": "Measures loading performance. Time until the largest visible element renders.",
        "thresholds": {"good": 2500, "needs_improvement": 4000},
        "unit": "ms",
        "is_cwv": True,
    },
    "interaction-to-next-paint": {
        "name": "INP (Interaction to Next Paint)",
        "description": "Measures responsiveness to user interactions.",
        "thresholds": {"good": 200, "needs_improvement": 500},
        "unit": "ms",
        "is_cwv": True,
    },
    "cumulative-layout-shift": {
        "name": "CLS (Cumulative Layout Shift)",
        "description": "Measures visual stability — how much content unexpectedly shifts during loading.",
        "thresholds": {"good": 0.1, "needs_improvement": 0.25},
        "unit": "score",
        "is_cwv": True,
    },
    "first-contentful-paint": {
        "name": "FCP (First Contentful Paint)",
        "description": "Time until first text or image is visible to the user.",
        "thresholds": {"good": 1800, "needs_improvement": 3000},
        "unit": "ms",
        "is_cwv": False,
    },
    "speed-index": {
        "name": "Speed Index",
        "description": "How quickly content is visually displayed during page load.",
        "thresholds": {"good": 3400, "needs_improvement": 5800},
        "unit": "ms",
        "is_cwv": False,
    },
    "total-blocking-time": {
        "name": "TBT (Total Blocking Time)",
        "description": "Total time the main thread was blocked, preventing user input.",
        "thresholds": {"good": 200, "needs_improvement": 600},
        "unit": "ms",
        "is_cwv": False,
    },
    "server-response-time": {
        "name": "TTFB (Time to First Byte)",
        "description": "How quickly the server responds with the first byte of data.",
        "thresholds": {"good": 800, "needs_improvement": 1800},
        "unit": "ms",
        "is_cwv": False,
    },
}


def load_dotenv():
    """
    Load environment variables from .env files in common workspace locations.
    Searches (in order):
      1. .env in the current working directory
      2. .env in the workspace mount (Cowork mode)
      3. .env in the user's home directory
    Only sets variables that are NOT already set in the environment.
    """
    candidates = [
        os.path.join(os.getcwd(), ".env"),
    ]

    # Cowork workspace paths — try common mount points
    for base in [
        "/sessions",  # Cowork sandbox sessions
        os.path.expanduser("~"),
    ]:
        if os.path.isdir(base):
            # Walk one level to find session dirs
            if base == "/sessions":
                try:
                    for entry in os.listdir(base):
                        session_dir = os.path.join(base, entry)
                        candidates.append(os.path.join(session_dir, "mnt", "claude", ".env"))
                        candidates.append(os.path.join(session_dir, "mnt", ".env"))
                        candidates.append(os.path.join(session_dir, ".env"))
                except OSError:
                    pass
            else:
                candidates.append(os.path.join(base, ".env"))
                candidates.append(os.path.join(base, "claude", ".env"))

    loaded_from = None
    for path in candidates:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        # Handle KEY=VALUE and KEY="VALUE" formats
                        if "=" in line:
                            key, _, value = line.partition("=")
                            key = key.strip()
                            value = value.strip()
                            # Remove surrounding quotes
                            if (value.startswith('"') and value.endswith('"')) or \
                               (value.startswith("'") and value.endswith("'")):
                                value = value[1:-1]
                            # Only set if not already in environment
                            if key and key not in os.environ:
                                os.environ[key] = value
                if not loaded_from:
                    loaded_from = path
            except (IOError, OSError):
                continue

    return loaded_from


def fetch_psi(url, strategy, api_key=None):
    params = {
        "url": url,
        "strategy": strategy,
        "category": CATEGORIES,
    }
    if api_key:
        params["key"] = api_key

    parts = []
    for k, v in params.items():
        if isinstance(v, list):
            for item in v:
                parts.append(f"{k}={urllib.parse.quote(str(item))}")
        else:
            parts.append(f"{k}={urllib.parse.quote(str(v))}")

    query = "&".join(parts)
    full_url = f"{PSI_API}?{query}"

    print(f"  Fetching {strategy} data for {url}...", file=sys.stderr)

    try:
        req = urllib.request.Request(full_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode())
            return data
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"  HTTP Error {e.code}: {body[:500]}", file=sys.stderr)
        raise
    except Exception as e:
        print(f"  Error: {e}", file=sys.stderr)
        raise


def extract_resource_items(audit):
    """
    Extract specific resource items from an audit's details.
    Returns a list of dicts with url, size, savings info.
    This is what makes the report actionable — actual file names from the page.
    """
    details = audit.get("details", {})
    items = details.get("items", [])
    if not items:
        return []

    extracted = []
    for item in items[:15]:  # cap at 15 resources per audit
        resource = {}

        # URL — try common field names with correct precedence
        # FIX: Previous version had operator-precedence bug that skipped item["url"]
        url = item.get("url", "")
        if not url:
            source = item.get("source")
            if isinstance(source, dict):
                url = source.get("url", "")
            elif isinstance(source, str):
                url = source
        if not url and "node" in item:
            node = item["node"]
            if isinstance(node, dict):
                url = node.get("snippet", "") or node.get("nodeLabel", "")
        resource["url"] = str(url) if url else ""

        # Bytes and savings
        total_bytes = item.get("totalBytes", 0) or item.get("wastedBytes", 0) or 0
        wasted_bytes = item.get("wastedBytes", 0) or 0
        wasted_ms = item.get("wastedMs", 0) or 0

        resource["total_bytes"] = total_bytes
        resource["wasted_bytes"] = wasted_bytes
        resource["wasted_ms"] = wasted_ms

        # For table-type audits, pull extra context fields
        for key in ["label", "description", "subItems", "name", "groupLabel",
                     "cacheLifetimeMs", "cacheHitProbability", "entity",
                     "blockingTime", "transferSize", "mainThreadTime"]:
            if key in item and item[key]:
                resource[key] = item[key]

        # Only include if there's something meaningful
        if resource["url"] or total_bytes > 0 or wasted_ms > 0:
            extracted.append(resource)

    return extracted


def extract_raw_audit_details(audits, audit_ids):
    """
    Extract raw details from specific audits for enriched reporting.
    This captures data from newer Lighthouse API audit names (e.g. cache-insight,
    render-blocking-insight, third-parties-insight) alongside classic names.
    """
    raw_details = {}
    for aid in audit_ids:
        if aid in audits:
            audit = audits[aid]
            items = audit.get("details", {}).get("items", [])
            raw_details[aid] = {
                "title": audit.get("title", ""),
                "displayValue": audit.get("displayValue", ""),
                "score": audit.get("score"),
                "description": audit.get("description", ""),
                "items": items[:20],  # Keep more items for raw data
            }
    return raw_details


# Audit IDs we want raw details for (both classic and new Lighthouse names)
ENRICHED_AUDIT_IDS = [
    # JS and CSS
    "unused-javascript", "unused-css-rules",
    "render-blocking-resources", "render-blocking-insight",
    # Cache
    "uses-long-cache-ttl", "cache-insight",
    # Layout
    "layout-shifts", "layout-shift-elements", "cls-culprits-insight",
    "unsized-images",
    # Third parties
    "third-party-summary", "third-parties-insight",
    # Main thread
    "mainthread-work-breakdown", "long-tasks",
    # Network
    "total-byte-weight", "network-dependency-tree-insight",
    # LCP
    "largest-contentful-paint-element", "lcp-breakdown-insight",
    # Fonts
    "font-display", "font-display-insight",
    # Deprecated / errors
    "deprecations", "errors-in-console",
    # DOM
    "dom-size", "dom-size-insight",
    # Legacy JS
    "legacy-javascript", "legacy-javascript-insight",
    # Accessibility hints
    "tabindex",
]


def extract_metrics(psi_response, strategy):
    """Extract structured metrics from a PSI API response."""
    lhr = psi_response.get("lighthouseResult", {})
    categories = lhr.get("categories", {})
    audits = lhr.get("audits", {})
    loading_experience = psi_response.get("loadingExperience", {})

    # Category scores
    scores = {}
    for cat_id, cat_data in categories.items():
        scores[cat_id] = round((cat_data.get("score") or 0) * 100)

    # Core metrics
    metrics = {}
    for audit_id, meta in CORE_WEB_VITALS.items():
        if audit_id in audits:
            audit = audits[audit_id]
            numeric_value = audit.get("numericValue")
            display_value = audit.get("displayValue", "N/A")

            if numeric_value is not None:
                val = numeric_value
                good_threshold = meta["thresholds"]["good"]
                needs_threshold = meta["thresholds"]["needs_improvement"]
                status = (
                    "good" if val <= good_threshold
                    else ("needs_improvement" if val <= needs_threshold else "poor")
                )
            else:
                status = "unknown"

            metrics[audit_id] = {
                "id": audit_id,
                "name": meta["name"],
                "description": meta["description"],
                "value": numeric_value,
                "display_value": display_value,
                "unit": meta["unit"],
                "status": status,
                "is_cwv": meta["is_cwv"],
                "thresholds": meta["thresholds"],
            }

    # Field data (real user data from Chrome UX Report)
    field_data = {}
    for metric_id, metric_data in loading_experience.get("metrics", {}).items():
        field_data[metric_id] = {
            "percentile": metric_data.get("percentile"),
            "category": metric_data.get("category"),
        }

    # Improvement opportunities — audits with savings
    opportunities = []
    for audit_id, audit in audits.items():
        if audit.get("details", {}).get("type") == "opportunity":
            savings_ms = audit.get("details", {}).get("overallSavingsMs", 0) or 0
            savings_bytes = audit.get("details", {}).get("overallSavingsBytes", 0) or 0
            score = audit.get("score")
            if score is not None and score < 1.0:
                opportunities.append({
                    "id": audit_id,
                    "title": audit.get("title", audit_id),
                    "description": audit.get("description", ""),
                    "score": score,
                    "display_value": audit.get("displayValue", ""),
                    "savings_ms": savings_ms,
                    "savings_bytes": savings_bytes,
                    "items": extract_resource_items(audit),
                })

    # Diagnostics — other failing audits
    diagnostics = []
    diagnostic_types = {"table", "list", "criticalrequestchain"}
    for audit_id, audit in audits.items():
        detail_type = audit.get("details", {}).get("type", "")
        score = audit.get("score")
        if detail_type in diagnostic_types and score is not None and score < 1.0:
            if not any(o["id"] == audit_id for o in opportunities):
                impact_score = (1.0 - (score or 0)) * 100
                diagnostics.append({
                    "id": audit_id,
                    "title": audit.get("title", audit_id),
                    "description": audit.get("description", ""),
                    "score": score,
                    "display_value": audit.get("displayValue", ""),
                    "impact_score": impact_score,
                    "items": extract_resource_items(audit),
                })

    # Sort opportunities by savings (mobile-weighted)
    opportunities.sort(key=lambda x: (-x["savings_ms"], -x["savings_bytes"]))
    diagnostics.sort(key=lambda x: -x["impact_score"])

    # Extract raw audit details for enriched reporting
    raw_audits = extract_raw_audit_details(audits, ENRICHED_AUDIT_IDS)

    return {
        "strategy": strategy,
        "url": lhr.get("finalUrl") or lhr.get("requestedUrl", ""),
        "fetch_time": lhr.get("fetchTime", ""),
        "scores": scores,
        "metrics": metrics,
        "field_data": field_data,
        "opportunities": opportunities,
        "diagnostics": diagnostics,
        "raw_audits": raw_audits,
        "lighthouse_version": lhr.get("lighthouseVersion", ""),
        "user_agent": lhr.get("userAgent", ""),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Fetch PageSpeed Insights data",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "API key priority:\n"
            "  1. --api-key flag\n"
            "  2. PAGESPEED_INSIGHTS_API_KEY environment variable\n"
            "  3. .env file in workspace folder\n"
            "Get a free key at https://console.cloud.google.com/"
        ),
    )
    parser.add_argument("url", help="URL to analyze")
    parser.add_argument(
        "--api-key",
        default=None,
        help="Google API key (optional). Falls back to PAGESPEED_INSIGHTS_API_KEY env var or .env file.",
    )
    parser.add_argument("--output", default="psi_data.json", help="Output JSON file path")
    args = parser.parse_args()

    # Step 1: Try to load .env file BEFORE checking env vars
    dotenv_path = load_dotenv()
    if dotenv_path:
        print(f"  Loaded .env from: {dotenv_path}", file=sys.stderr)

    # Step 2: Resolve API key: CLI flag → env var (possibly loaded from .env) → none
    api_key = args.api_key or os.environ.get("PAGESPEED_INSIGHTS_API_KEY")
    if api_key:
        source = (
            "--api-key flag" if args.api_key
            else f"PAGESPEED_INSIGHTS_API_KEY {'(from .env)' if dotenv_path else 'env var'}"
        )
        print(f"  Using API key from {source}", file=sys.stderr)
    else:
        print("  No API key provided — running without one (rate limits may apply)", file=sys.stderr)
        print("  Tip: Create a .env file with PAGESPEED_INSIGHTS_API_KEY=your_key_here", file=sys.stderr)

    results = {}

    for strategy in ["mobile", "desktop"]:
        try:
            raw = fetch_psi(args.url, strategy, api_key)
            results[strategy] = extract_metrics(raw, strategy)
        except Exception as e:
            print(f"Failed to fetch {strategy} data: {e}", file=sys.stderr)
            results[strategy] = {"error": str(e), "strategy": strategy}

        if strategy == "mobile":
            time.sleep(1)

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print(f"Data saved to {args.output}", file=sys.stderr)
    print(json.dumps({"output": args.output, "url": args.url}))


if __name__ == "__main__":
    main()
