"""Offline quality and monetization gate for the Honest Trove Blogger queue.

This audit is intentionally fail-closed. It never invents ASINs, links or facts.
It annotates queue metadata only; it does not delete content or edit Blogger posts.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
QUEUE_DIR = ROOT / "content" / "queue"
INDEX_PATH = QUEUE_DIR / "index.json"
REPORT_PATH = ROOT / "reports" / "content-quality-audit.json"

ALLOWED_STOCK = {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
MAX_STOCK_AGE_SECONDS = 24 * 60 * 60
MIN_WORDS = 800
TRUSTED_INDEPENDENT_DOMAINS = {
    "rtings.com", "wirecutter.com", "consumerreports.org", "tomsguide.com",
    "techradar.com", "pcmag.com", "cnet.com", "theverge.com", "soundguys.com",
    "digitaltrends.com", "trustedreviews.com", "goodhousekeeping.com",
    "outdoorgearlab.com", "gearjunkie.com", "petmd.com", "akc.org",
    "reviewed.usatoday.com", "which.co.uk", "zdnet.com", "thespruce.com", "techgearlab.com",
    "coffeegeek.com", "home-barista.com", "coffeereview.com", "dailycoffeenews.com",
    "perfectdailygrind.com", "sprudge.com", "coffeechronicler.com", "roastycoffee.com",
    "seriouseats.com", "epicurious.com", "gearpatrol.com", "popularmechanics.com",
    "protoolreviews.com", "familyhandyman.com", "bobvila.com", "thisoldhouse.com",
    "toolguyd.com", "byrdie.com", "allure.com", "healthline.com", "clevelandclinic.org",
    "verywellhealth.com", "vcahospitals.com", "avma.org", "aaha.org", "rhs.org.uk",
    "gardeningknowhow.com", "thespruceeats.com", "foodandwine.com", "tomshardware.com",
    "ifixit.com", "umn.edu", "psu.edu", "oregonstate.edu",
}
GOVERNMENT_DOMAINS = {"fda.gov", "cpsc.gov", "ftc.gov", "energy.gov", "nist.gov"}
GENERIC_PRODUCT_TOKENS = {
    "the", "with", "for", "and", "series", "model", "home", "air", "purifier",
    "coffee", "grinder", "espresso", "machine", "desk", "lamp", "water", "bottle",
    "filter", "filters", "pet", "dog", "cat", "bowl", "slow", "feeder", "plant",
    "cage", "garden", "cover", "protector", "soldering", "iron", "kit", "brush",
    "hair", "dryer", "device", "beauty", "skin", "serum", "cream", "cleanser",
    "moisturizer", "face", "body", "tool", "tools", "power", "bank", "charger",
    "wireless", "smart", "portable", "electric", "pro", "plus", "mini", "classic",
    "compact", "automatic", "new", "white", "black", "pink", "stainless", "steel",
}


def _text(value: object) -> str:
    return re.sub(r"\s+", " ", unescape(str(value or ""))).strip()


def _root_domain(host: str) -> str:
    bits = host.lower().split(".")
    return ".".join(bits[-2:]) if len(bits) >= 2 else host.lower()


def _trusted_sources(meta: dict) -> tuple[list[dict], set[str], bool, bool]:
    notes = meta.get("research_sources") or []
    accepted: list[dict] = []
    domains: set[str] = set()
    official = False
    independent = False
    items = meta.get("items") or []
    product_identity = " ".join(
        str(item.get("verified_product_title") or item.get("name") or "")
        for item in items if isinstance(item, dict)
    ).lower()
    product_tokens = {
        re.sub(r"[^a-z0-9]", "", token)
        for token in re.findall(r"[a-z][a-z0-9&'-]{2,}", product_identity)
        if token not in GENERIC_PRODUCT_TOKENS
        and len(re.sub(r"[^a-z0-9]", "", token)) >= 3
    }

    for note in notes:
        if not isinstance(note, dict):
            continue
        url = _text(note.get("source_url"))
        domain = _text(note.get("source_domain")).lower()
        title = _text(note.get("source_title"))
        if not url.startswith("https://") or not domain or not title:
            continue
        try:
            host = (urlsplit(url).hostname or "").lower()
        except ValueError:
            continue
        if host != domain:
            continue
        root = _root_domain(host)
        note_type = str(note.get("source_type") or "")
        is_gov = host.endswith(".gov") or root in GOVERNMENT_DOMAINS
        compact_host = re.sub(r"[^a-z0-9]", "", host)
        # Do not trust source_type metadata by itself: an old generator could
        # label an arbitrary blog as "independent". Trust the domain itself.
        is_official = is_gov or any(token and token in compact_host for token in product_tokens)
        is_independent = (
            any(host == d or host.endswith("." + d) for d in TRUSTED_INDEPENDENT_DOMAINS)
            or is_gov
        )
        if not (is_official or is_independent):
            continue
        accepted.append(note)
        domains.add(root)
        official = official or is_official
        independent = independent or is_independent
    return accepted, domains, official, independent


def _word_count(html: str) -> int:
    value = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1\s*>", " ", html, flags=re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"&[a-z0-9#]+;", " ", value, flags=re.I)
    return len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'’-]*", unescape(value)))


def _href(anchor: str) -> str:
    match = re.search(r""" \bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)) """.strip(), anchor, re.I | re.S)
    return unescape(next((part for part in match.groups() if part is not None), "")).strip() if match else ""


def audit_post(meta: dict, html: str, now: int | None = None) -> list[str]:
    now = int(now or time.time())
    flags: list[str] = []
    slug = str(meta.get("slug") or "unknown")

    if meta.get("draft") is True:
        flags.append("queue item is marked as draft")
    if meta.get("review_required") is True:
        flags.append("existing editorial-review hold remains in place")
    if int(meta.get("layout_version") or 0) < 4:
        flags.append("legacy layout; V4 is required")
    if _word_count(html) < MIN_WORDS:
        flags.append(f"thin content: {_word_count(html)} words; minimum is {MIN_WORDS}")
    if 'class="decision-summary"' not in html:
        flags.append("missing decision summary")
    if 'class="buyer-checklist"' not in html:
        flags.append("missing practical buyer checklist")
    if 'class="spec-table"' not in html:
        flags.append("missing visible specification table")
    if "This is a research-based guide, not a hands-on product test." not in html:
        flags.append("missing research-based / no-hands-on-testing transparency note")

    # A CC0 hero is illustrative, not proof that the actual item was tested.
    figures = re.findall(r"<figure\b([^>]*)>([\s\S]*?)</figure\s*>", html, re.I)
    permitted_hero = False
    for attrs, inner in figures:
        stockcake = 'data-image-rights="StockCake CC0"' in attrs and 'data-image-license="CC0-1.0"' in attrs
        original = 'data-image-rights="Original Honest Trove artwork"' in attrs and 'data-image-license="Original artwork"' in attrs
        if stockcake or original:
            permitted_hero = True
            if "Illustrative image; this is not a photograph of the reviewed product." not in inner and stockcake:
                flags.append("hero image is not labelled as illustrative")
    if not permitted_hero:
        flags.append("missing permitted, rights-labelled hero image")

    items = meta.get("items") or []
    if not items:
        flags.append("no exact product ASIN is assigned")

    all_anchors = re.findall(r"<a\b[^>]*>", html, re.I | re.S)
    amazon_anchors = []
    source_anchor_urls = set()
    for anchor in all_anchors:
        href = _href(anchor)
        if not href:
            flags.append("anchor without href")
            continue
        if re.search(r"""\bdata-ht-source\s*=\s*["']1["']""", anchor, re.I):
            source_anchor_urls.add(href)
            continue
        if re.search(r"""amazon\.(?:com|[a-z.]+)""", href, re.I):
            amazon_anchors.append((anchor, href))
        elif re.search(r"""data-image-attribution\s*=\s*["']1["']""", anchor, re.I):
            continue
        elif "honesttrove.com" in href.lower():
            continue
        else:
            flags.append("unapproved non-Amazon or unverified source hyperlink")

    expected_urls: dict[str, int] = {}
    seen_asins: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            flags.append("malformed product metadata")
            continue
        asin = str(item.get("asin") or "").upper().strip()
        url = str(item.get("url") or "").replace("&amp;", "&").strip()
        if not re.fullmatch(r"[A-Z0-9]{10}", asin):
            flags.append("product has no valid 10-character ASIN")
            continue
        if asin in seen_asins:
            flags.append("duplicate ASIN in the same article")
        seen_asins.add(asin)
        expected_prefix = f"https://www.amazon.com/dp/{asin}?tag=hotr0e-20"
        if url != expected_prefix:
            flags.append(f"{asin}: affiliate URL is not the exact direct tagged product page")
        expected_urls[url] = 0

        if item.get("asin_verified") is not True:
            flags.append(f"{asin}: ASIN/title verification is missing")
        status = str(item.get("availability_type") or "").upper()
        source = str(item.get("stock_source") or "").lower()
        checked = int(item.get("stock_checked_at") or 0)
        age = now - checked
        if status not in ALLOWED_STOCK:
            flags.append(f"{asin}: product is not explicitly in stock ({status or 'UNKNOWN'})")
        if source not in {"creators_api", "serpapi", "apify", "user_amazon_page"}:
            flags.append(f"{asin}: untrusted stock source ({source or 'missing'})")
        if checked <= 0 or age < 0 or age > MAX_STOCK_AGE_SECONDS:
            flags.append(f"{asin}: stock check is missing, future-dated, or older than 24 hours")

    if meta.get("product_links_verified") is not True:
        flags.append("product_links_verified is not true")
    for anchor, href in amazon_anchors:
        if re.search(r"/s(?:\?|/)", href, re.I):
            flags.append("Amazon search-result link is prohibited")
            continue
        if href not in expected_urls:
            flags.append("Amazon link does not match a metadata-verified product URL")
            continue
        if not re.search(r"""\bclass\s*=\s*["'][^"']*\bamazon-cta\b""", anchor, re.I):
            flags.append("Amazon destination is not a renderer-owned CTA button")
        if not re.search(r"""\bdata-owner\s*=\s*["']renderer["']""", anchor, re.I):
            flags.append("Amazon CTA has no renderer ownership marker")
        expected_urls[href] += 1

    for url, count in expected_urls.items():
        if count != 2:
            flags.append(f"{url}: expected exactly two clickable CTA buttons; found {count}")
    if any(re.search(pattern, html, re.I) for pattern in (
        r"Amazon availability check pending",
        r"amazon-unavailable",
        r"amazon-product-unavailable",
        r"data-pending-product-index",
        r"view on amazon\s*</span>",
    )):
        flags.append("article contains a non-clickable or pending Amazon purchase placeholder")

    trusted_notes, domains, official, independent = _trusted_sources(meta)
    if len(domains) < 2:
        flags.append("fewer than two distinct trusted research domains")
    if not official:
        flags.append("no matching manufacturer or government source")
    if not independent:
        flags.append("no independent technical or government reference")
    citations = {int(value) for value in re.findall(r"\[(\d+)\]", html)}
    if len(citations) < 2:
        flags.append("fewer than two inline research citations")
    if trusted_notes and citations and max(citations) > min(4, len(trusted_notes)):
        flags.append("inline citation points beyond the available source notes")
    if 'class="research-sources"' not in html:
        flags.append("missing visible source list")
    for source_url in source_anchor_urls:
        if not any(source_url == str(note.get("source_url") or "") for note in trusted_notes):
            flags.append("source link is not present in the trusted queue source manifest")

    return list(dict.fromkeys(flags))


def run_audit(apply: bool = True) -> dict:
    if not INDEX_PATH.exists():
        raise FileNotFoundError(f"Queue index not found: {INDEX_PATH}")
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    posts = index.get("posts") or []
    totals = Counter()
    rows = []
    now = int(time.time())

    for listed in posts:
        if not isinstance(listed, dict) or not listed.get("slug"):
            continue
        slug = str(listed["slug"])
        meta_path = QUEUE_DIR / f"{slug}.json"
        html_path = QUEUE_DIR / str(listed.get("html_file") or f"{slug}.html")
        if not meta_path.exists() or not html_path.exists():
            flags = ["queue metadata or HTML file is missing"]
            meta = dict(listed)
        else:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            html = html_path.read_text(encoding="utf-8")
            flags = audit_post(meta, html, now)

        for flag in flags:
            totals[flag.split(":")[0]] += 1

        quality_status = "REVIEW_REQUIRED" if flags else "READY"
        publishable = quality_status == "READY" and meta.get("review_required") is not True
        meta["quality_status"] = quality_status
        meta["quality_flags"] = flags
        meta["publishable"] = bool(publishable)
        if flags:
            meta["review_required"] = True
            meta["editorial_review_required"] = True
        elif meta.get("review_required") is not True:
            meta["review_required"] = False
            meta["editorial_review_required"] = False

        listed["quality_status"] = quality_status
        listed["quality_flags"] = flags
        listed["publishable"] = bool(publishable)
        if flags:
            listed["review_required"] = True
        elif listed.get("review_required") is not True:
            listed["review_required"] = False

        rows.append({
            "slug": slug,
            "title": str(meta.get("title") or ""),
            "quality_status": quality_status,
            "publishable": bool(publishable),
            "flag_count": len(flags),
            "flags": flags,
        })

        if apply and meta_path.exists():
            meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    index["posts"] = posts
    index["count"] = len(posts)
    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "articles_checked": len(rows),
        "ready": sum(1 for row in rows if row["quality_status"] == "READY" and row["publishable"]),
        "held_for_review": sum(1 for row in rows if row["quality_status"] != "READY" or not row["publishable"]),
        "flag_counts": dict(totals.most_common()),
        "articles": rows,
    }
    if apply:
        INDEX_PATH.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="read-only; do not write queue metadata or report")
    args = parser.parse_args()
    report = run_audit(apply=not args.check)
    print(json.dumps({
        "articles_checked": report["articles_checked"],
        "ready": report["ready"],
        "held_for_review": report["held_for_review"],
        "top_flags": dict(list(report["flag_counts"].items())[:10]),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
