#!/usr/bin/env python3
"""Refresh short-lived Amazon image and product-detail data for Honest Trove."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from amazon_product_content import fetch_product_content_by_asins  # noqa: E402
from daily_product_link_review import _anchor_asins, load_published_feed  # noqa: E402
from product_resolver import ASIN_RE  # noqa: E402

MAX_CONTENT_AGE_SECONDS = 18 * 60 * 60


def collect_asins() -> tuple[list[str], int]:
    """Collect only ASINs already associated with queue or published Amazon links."""
    records: set[str] = set()
    posts_scanned = 0

    index_path = ROOT / "content" / "queue" / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read queue index: {exc}") from exc

    for meta in index.get("posts") or []:
        if not isinstance(meta, dict):
            continue
        posts_scanned += 1
        for item in meta.get("items") or []:
            if not isinstance(item, dict):
                continue
            asin = str(item.get("asin") or "").strip().upper()
            if ASIN_RE.fullmatch(asin):
                records.add(asin)

    blog_url = os.environ.get("BLOG_URL", "https://www.honesttrove.com").rstrip("/")
    posts = load_published_feed(blog_url)
    for post in posts:
        posts_scanned += 1
        records.update(_anchor_asins(str(post.get("content") or "")).keys())

    return sorted(records), posts_scanned


def validate_image_url(value: str) -> bool:
    parsed = urlparse(str(value or ""))
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host == "m.media-amazon.com"
        or host.endswith(".media-amazon.com")
        or host in {"images-na.ssl-images-amazon.com", "images-eu.ssl-images-amazon.com"}
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch temporary Amazon product images and factual product details."
    )
    parser.add_argument(
        "--output",
        default="data/amazon-product-content.json",
        help="Temporary manifest path (refreshed every 12 hours and never used as a permanent cache).",
    )
    parser.add_argument(
        "--max-asins",
        type=int,
        default=300,
        help="Upper bound on the number of distinct existing ASINs to query.",
    )
    args = parser.parse_args()

    for name in ("AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET"):
        if not os.environ.get(name, "").strip():
            raise RuntimeError(f"Missing required GitHub Actions secret: {name}")

    asins, posts_scanned = collect_asins()
    if not asins:
        raise RuntimeError("No existing Amazon product ASINs were found; refusing to write an empty manifest.")
    asins = asins[: max(1, min(int(args.max_asins), 500))]

    products = fetch_product_content_by_asins(asins)
    products = {
        asin: item
        for asin, item in products.items()
        if validate_image_url(str(item.get("image_url") or ""))
    }
    if not products:
        raise RuntimeError(
            f"Creators API returned no usable Amazon primary images for {len(asins)} known ASINs."
        )

    now = int(time.time())
    manifest = {
        "schema_version": 1,
        "generated_at": now,
        "generated_at_iso": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "max_age_seconds": MAX_CONTENT_AGE_SECONDS,
        "posts_scanned": posts_scanned,
        "asins_requested": len(asins),
        "products_returned": len(products),
        "products": products,
    }

    output = (ROOT / args.output).resolve()
    if ROOT not in output.parents:
        raise RuntimeError("Output path must stay inside the repository.")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        "AMAZON_PRODUCT_CONTENT_REFRESH: PASS | "
        f"posts_scanned={posts_scanned} | asins_requested={len(asins)} | "
        f"amazon_images={len(products)} | manifest_max_age_hours=18"
    )
    print("No prices, availability text, ratings, review counts, or customer data were requested or saved.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"AMAZON_PRODUCT_CONTENT_REFRESH: FAIL | {str(exc)[:600]}")
        raise SystemExit(1)
