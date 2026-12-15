#!/usr/bin/env python3
"""Daily Amazon ASIN/availability audit for unpublished Honest Trove queue articles."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from daily_product_link_review import _anchor_asins, load_published_feed  # noqa: E402
from product_resolver import (  # noqa: E402
    _provider_api_key,
    _provider_spending_enabled,
    _serpapi_api_keys,
    backfill_queue,
)


def load_blogger_reservations() -> None:
    """Protect live Blogger titles, slugs and ASINs before queue products are audited."""
    posts = load_published_feed(os.environ.get("BLOG_URL", "https://www.honesttrove.com"))
    titles: set[str] = set()
    slugs: set[str] = set()
    asins: set[str] = set()
    for post in posts:
        title = str(post.get("title") or "").strip()
        if title:
            titles.add(title)
        path = urlsplit(str(post.get("url") or "")).path
        slug = path.rsplit("/", 1)[-1]
        if slug.endswith(".html"):
            slugs.add(slug[:-5])
        asins.update(_anchor_asins(str(post.get("content") or "")))

    # Apps Script and the GitHub generator both use these reservations to avoid
    # publishing or assigning products already used by live Blogger articles.
    os.environ["BLOGGER_TITLES_JSON"] = json.dumps(sorted(titles))
    os.environ["PUBLISHED_SLUGS_JSON"] = json.dumps(sorted(slugs))
    os.environ["EXTERNAL_ASINS_JSON"] = json.dumps(sorted(asins))
    print(
        "Blogger reservations loaded: "
        f"{len(titles)} titles, {len(slugs)} published slugs, {len(asins)} ASINs."
    )


if __name__ == "__main__":
    creators_ready = bool(_provider_api_key("creators_api")) and _provider_spending_enabled("creators_api")
    apify_ready = bool(_provider_api_key("apify")) and _provider_spending_enabled("apify")
    serpapi_ready = bool(_serpapi_api_keys()) and _provider_spending_enabled("serpapi")
    if not creators_ready and not apify_ready and not serpapi_ready:
        print("SKIPPED: Creators API, Apify, and SerpApi are not enabled for today's stock audit.")
        print("The queue is unchanged. Article generation remains independent of these subscriptions.")
        raise SystemExit(0)

    load_blogger_reservations()
    summary = backfill_queue()
    print(json.dumps(summary, indent=2))
