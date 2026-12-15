"""Resolve verified Amazon ASINs using Amazon Creators API with guarded fallbacks.

Creators API is the preferred official source when explicitly enabled. SerpApi
and Apify remain configurable fallbacks. Unknown stock is never treated as
available, and Amazon offer data is kept within its shorter cache lifetime.
"""
from __future__ import annotations

import difflib
import html as html_lib
import json
import os
import re
import time
from pathlib import Path
from urllib import error, parse, request

from util import ROOT, log

CACHE_PATH = ROOT / ".cache" / "amazon_asins.json"
ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
TOKEN_RE = re.compile(r"[a-z0-9]+")
APIFY_ACTOR_ID = "junglee~amazon-crawler"
CREATORS_TOKEN_URLS = {
    "3.1": "https://api.amazon.com/auth/o2/token",
    "3.2": "https://api.amazon.co.uk/auth/o2/token",
    "3.3": "https://api.amazon.co.jp/auth/o2/token",
}
CREATORS_SEARCH_URL = "https://creatorsapi.amazon/catalog/v1/searchItems"
CREATORS_GET_ITEMS_URL = "https://creatorsapi.amazon/catalog/v1/getItems"
_CREATORS_ACCESS_TOKEN = ""
_CREATORS_TOKEN_EXPIRES_AT = 0.0
STOCK_ALLOWED = {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
STOCK_MAX_AGE_SECONDS = 24 * 60 * 60
MAX_RESULTS_PER_SEARCH = 3
SERPER_ENDPOINT = "https://google.serper.dev/search"
SERPER_DEFAULT_MAX_SEARCHES_PER_RUN = 6
_SERPER_SEARCHES_USED = 0
# API-level billing safeguards for every individual product search.
# The user's observed Result rate was $0.005/event. This caps a run at three
# billable results ($0.015) and $0.015 total across every Apify pricing model.
APIFY_MAX_TOTAL_CHARGE_USD = "0.015"
APIFY_ENDPOINT = (
    "https://api.apify.com/v2/acts/"
    f"{APIFY_ACTOR_ID}/run-sync-get-dataset-items"
    + "?"
    + parse.urlencode({
        "maxItems": str(MAX_RESULTS_PER_SEARCH),
        "maxTotalChargeUsd": APIFY_MAX_TOTAL_CHARGE_USD,
        "timeout": "300",
    })
)


class ProductResolutionError(RuntimeError):
    pass


def _parse_usd_price(value, currency: str = "") -> float | None:
    """Parse one unambiguous USD product price; reject ranges and foreign currencies."""
    if isinstance(value, dict):
        currency = str(
            value.get("currency") or value.get("currencyCode") or
            value.get("currency_code") or currency or ""
        ).strip().upper()
        candidate = None
        for key in ("extracted", "value", "amount", "raw", "formattedPrice", "displayValue", "text"):
            if value.get(key) not in (None, ""):
                candidate = value.get(key)
                break
        if candidate is None:
            return None
        return _parse_usd_price(candidate, currency)
    if currency and currency not in {"USD", "US$", "US DOLLAR", "US DOLLARS"}:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        amount = float(value)
        return amount if amount > 0 else None
    text = str(value or "").strip()
    if not text or re.search(r"[€£¥]|\b(?:EUR|GBP|CAD|AUD|JPY)\b", text, re.I):
        return None
    # A price range is not a dependable single price for the selected variant.
    matches = re.findall(r"(?<![\w.])(?:\$\s*)?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)(?!\w)", text)
    if len(matches) != 1:
        return None
    try:
        amount = float(matches[0].replace(",", ""))
    except ValueError:
        return None
    return amount if amount > 0 else None


def _extract_usd_price(row: dict) -> float | None:
    """Read the currently displayed Amazon.com price from a provider result."""
    if not isinstance(row, dict):
        return None
    for key in ("price_usd", "price", "priceValue", "price_value", "priceAmount", "price_amount", "priceWithCurrency"):
        if row.get(key) not in (None, ""):
            currency = str(row.get("currency") or row.get("currencyCode") or "")
            parsed = _parse_usd_price(row.get(key), currency)
            if parsed is not None:
                return parsed
    return None


def _normal_tokens(value: str) -> set[str]:
    stop = {"a", "an", "and", "the", "for", "with", "of", "to", "from", "best", "buying", "guide"}
    out = set()
    # Apify sometimes concatenates a brand and the next word (e.g. "MarbrassePen").
    normalized = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(value or ""))
    for token in TOKEN_RE.findall(normalized.lower()):
        if token in stop:
            continue
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        out.add(token)
    return out


def title_matches(product_name: str, result_title: str) -> bool:
    """Require every meaningful product-name token in the returned Amazon title."""
    wanted = _normal_tokens(product_name)
    found = _normal_tokens(result_title)
    return bool(wanted) and wanted.issubset(found)


def _load_cache() -> dict:
    """Load resolver cache and expire Creators API content within Amazon's 24h cap."""
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        now = time.time()
        changed = False
        for key, row in list(data.items()):
            if not isinstance(row, dict):
                continue
            source = str(row.get("stock_source") or row.get("price_source") or "").lower()
            if source != "creators_api":
                continue
            try:
                checked_at = float(row.get("stock_checked_at") or row.get("verified_at_epoch") or 0)
            except (TypeError, ValueError):
                checked_at = 0
            if checked_at <= 0 or now - checked_at > 24 * 60 * 60:
                # ASINs can be stored indefinitely, but cached product content cannot.
                data.pop(key, None)
                changed = True
        if changed:
            _save_cache(data)
        return data
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _normal_name(value: str) -> str:
    return " ".join(str(value or "").lower().split())


def _amazon_search_url(term: str) -> str:
    return "https://www.amazon.com/s?" + parse.urlencode({"k": term})


def _extract_asin(row: dict) -> str:
    asin = str(row.get("asin") or row.get("originalAsin") or "").strip().upper()
    if ASIN_RE.fullmatch(asin):
        return asin
    product_url = str(row.get("url") or row.get("unNormalizedProductUrl") or "")
    match = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?]|$)", product_url, re.I)
    return match.group(1).upper() if match else ""


def _selected_provider() -> str:
    """Select the primary non-Creators product source."""
    provider = os.environ.get("PRODUCT_DISCOVERY_PROVIDER", "").strip().lower()
    if not provider:
        try:
            cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
            provider = str((cfg.get("product_discovery") or {}).get("provider") or "serpapi").strip().lower()
        except (OSError, json.JSONDecodeError):
            provider = "serpapi"
    if provider not in {"serpapi", "apify", "creators_api"}:
        raise ProductResolutionError(
            "PRODUCT_DISCOVERY_PROVIDER must be 'creators_api', 'serpapi', or 'apify'."
        )
    return provider


def _fallback_provider_names(primary: str) -> list[str]:
    """Return configured fallbacks; each provider retains its own enable/spend guard."""
    if primary not in {"serpapi", "creators_api"}:
        return []
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        configured = (cfg.get("product_discovery") or {}).get("fallback_providers") or []
    except (OSError, json.JSONDecodeError):
        configured = []
    allowed = {"serper", "apify"}
    fallbacks = [name for name in configured if name in allowed and name != primary]
    if primary == "creators_api":
        # SerpApi is a discovery-only fallback; its own paid spend guard still applies.
        fallbacks.insert(0, "serpapi")
    return fallbacks


def _is_global_provider_error(exc: Exception) -> bool:
    """Detect account/quota/auth errors where repeating the same provider is wasteful."""
    message = str(exc)
    return bool(re.search(
        r"\bHTTP\s+(?:400|401|402|403|429)\b|"
        r"(?:Apify Actor|SerpApi|Serper|Creators API) error:|"
        r"\b(?:quota exhausted|rate.?limit|monthly usage limit|unauthorized|forbidden)\b",
        message,
        re.I,
    ))


def _serpapi_api_keys(preferred: str = "") -> list[str]:
    """Return configured SerpApi team keys in priority order, without exposing them."""
    names = (
        "SERPAPI_API_KEY",
        "SERPAPI_API_KEY_2",
        "SERPAPI_API_KEY_3",
        "SERPAPI_API_KEY_4",
    )
    values = [preferred, *(os.environ.get(name, "") for name in names)]
    keys: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = str(value or "").strip()
        if key and key not in seen:
            seen.add(key)
            keys.append(key)
    return keys


def _provider_api_key(provider: str) -> str:
    if provider == "serpapi":
        keys = _serpapi_api_keys()
        return keys[0] if keys else ""
    if provider == "serper":
        return os.environ.get("SERPER_API_KEY", "").strip()
    if provider == "apify":
        return (
            os.environ.get("TEST_API")
            or os.environ.get("APIFY_API_TOKEN", "")
        ).strip()
    if provider == "creators_api":
        client_id = os.environ.get("AMAZON_CREATORS_CLIENT_ID", "").strip()
        client_secret = os.environ.get("AMAZON_CREATORS_CLIENT_SECRET", "").strip()
        return "configured" if client_id and client_secret else ""
    return ""


def _provider_secret_name(provider: str) -> str:
    if provider == "serpapi":
        return "SERPAPI_API_KEY"
    if provider == "serper":
        return "SERPER_API_KEY"
    if provider == "creators_api":
        return "AMAZON_CREATORS_CLIENT_ID and AMAZON_CREATORS_CLIENT_SECRET"
    return "TEST_API or APIFY_API_TOKEN"


def _provider_spending_enabled(provider: str) -> bool:
    # Serper is a capped, prepaid search helper only. It does not prove stock;
    # Apify must be available to verify every ASIN that Serper discovers.
    if provider == "creators_api":
        enabled = os.environ.get("CREATORS_API_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
        client_id = os.environ.get("AMAZON_CREATORS_CLIENT_ID", "").strip()
        client_secret = os.environ.get("AMAZON_CREATORS_CLIENT_SECRET", "").strip()
        return enabled and bool(client_id and client_secret)
    if provider == "serper":
        apify_token = (
            os.environ.get("TEST_API") or os.environ.get("APIFY_API_TOKEN", "")
        ).strip()
        apify_enabled = os.environ.get("APIFY_SPEND_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
        return bool(os.environ.get("SERPER_API_KEY", "").strip() and apify_token and apify_enabled)
    variable = "SERPAPI_SPEND_ENABLED" if provider == "serpapi" else "APIFY_SPEND_ENABLED"
    return os.environ.get(variable, "false").strip().lower() in {"1", "true", "yes"}


def _apify_availability(row: dict) -> str:
    """Read only explicit stock evidence from the scraped Amazon product page."""
    value = row.get("inStock")
    if isinstance(value, bool):
        return "IN_STOCK" if value else "OUT_OF_STOCK"
    text = str(
        row.get("inStockText") or row.get("availability") or row.get("stock") or ""
    ).strip().lower()
    if not text:
        return "UNKNOWN"
    if re.search(r"out of stock|currently unavailable|temporarily unavailable|not available", text):
        return "OUT_OF_STOCK"
    if re.search(r"\bin stock\b|only\s+\d+\s+left|available now", text):
        return "IN_STOCK"
    return "UNKNOWN"


def _apify_product_rows(items: list[dict], include_unavailable: bool = False) -> list[dict]:
    """Normalize Apify product-detail records; missing stock remains UNKNOWN."""
    rows = []
    checked_at = int(time.time())
    for item in items or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        asin = _extract_asin(item)
        if not title or not ASIN_RE.fullmatch(asin):
            continue
        condition = str(item.get("condition") or "").strip().lower()
        if condition and any(word in condition for word in ("used", "renewed", "refurbished", "open box")):
            continue
        availability = _apify_availability(item)
        if not include_unavailable and availability not in STOCK_ALLOWED:
            continue
        parent = str(item.get("parentAsin") or item.get("parent_asin") or item.get("parentASIN") or asin).strip().upper()
        if not ASIN_RE.fullmatch(parent):
            parent = asin
        row = {
            "title": title,
            "asin": asin,
            "parent_asin": parent,
            "availability_type": availability,
            "stock_checked_at": checked_at,
            "stock_source": "apify",
            "url": str(item.get("url") or ""),
        }
        price_usd = _extract_usd_price(item)
        if price_usd is not None:
            row.update({
                "price_usd": price_usd,
                "price_checked_at": checked_at,
                "price_source": "apify",
            })
        rows.append(row)
    return rows


def _run_apify_urls(urls: list[str], api_token: str, max_items_per_start_url: int = 3) -> list[dict]:
    """Run the capped Amazon crawler on search URLs or explicit product URLs."""
    if not api_token:
        raise ProductResolutionError("TEST_API is missing")
    clean_urls = [str(url).strip() for url in urls if str(url).strip()]
    if not clean_urls:
        return []
    payload = {
        "categoryOrProductUrls": [{"url": url} for url in clean_urls],
        "maxItemsPerStartUrl": max(1, min(int(max_items_per_start_url), MAX_RESULTS_PER_SEARCH)),
        "maxSearchPagesPerStartUrl": 1,
        "language": "en",
        # Product details are required for explicit inStock/inStockText evidence.
        "scrapeProductDetails": True,
        "maxProductVariantsAsSeparateResults": 0,
        "maxOffers": 0,
    }
    req = request.Request(
        APIFY_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "HonestTroveProductResolver/1.0",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=310) as response:
            data = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise ProductResolutionError(f"Apify Actor HTTP {exc.code}: {detail}") from exc
    except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ProductResolutionError(f"Apify Actor request failed: {exc}") from exc
    if isinstance(data, dict):
        error_data = data.get("error")
        message = error_data.get("message") if isinstance(error_data, dict) else error_data
        message = message or data.get("message") or data.get("errorMessage")
        raise ProductResolutionError(
            f"Apify Actor returned an unexpected response: {str(message or data)[:400]}"
        )
    if not isinstance(data, list):
        raise ProductResolutionError("Apify Actor response was not a dataset item list")
    return data


def _search_amazon_apify(product_name: str, api_token: str) -> list[dict]:
    """Search Amazon and keep only exact products with explicit in-stock status."""
    rows = _run_apify_urls([_amazon_search_url(product_name)], api_token, MAX_RESULTS_PER_SEARCH)
    return _apify_product_rows(rows)


def _apify_get_items_by_asin(asins: list[str], api_token: str) -> dict[str, dict]:
    """Recheck up to three existing product pages per capped Apify run."""
    unique = []
    seen = set()
    for value in asins or []:
        asin = str(value or "").strip().upper()
        if ASIN_RE.fullmatch(asin) and asin not in seen:
            seen.add(asin)
            unique.append(asin)
    found = {}
    for offset in range(0, len(unique), MAX_RESULTS_PER_SEARCH):
        batch = unique[offset:offset + MAX_RESULTS_PER_SEARCH]
        items = _run_apify_urls(
            [f"https://www.amazon.com/dp/{asin}" for asin in batch],
            api_token,
            1,
        )
        for row in _apify_product_rows(items, include_unavailable=True):
            if row["asin"] in batch:
                found[row["asin"]] = row
    return found


def _serpapi_availability(value: object) -> str:
    """Normalize only explicit Amazon stock text returned by SerpApi."""
    text = str(value or "").strip().lower()
    if not text:
        return "UNKNOWN"
    if re.search(r"out of stock|currently unavailable|temporarily unavailable|not available", text):
        return "OUT_OF_STOCK"
    if re.search(r"\bin stock\b|only\s+\d+\s+left(?: in stock)?|available now", text):
        return "IN_STOCK"
    return "UNKNOWN"


def _search_amazon_serpapi(product_name: str, api_key: str) -> list[dict]:
    """Search Amazon through SerpApi; accept only exact rows with explicit stock."""
    if not api_key:
        raise ProductResolutionError("SERPAPI_API_KEY is missing")
    params = {
        "engine": "amazon",
        "k": product_name,
        "amazon_domain": "amazon.com",
        "language": "en_US",
        "api_key": api_key,
        "no_cache": "false",
    }
    url = "https://serpapi.com/search.json?" + parse.urlencode(params)
    req = request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "HonestTroveProductResolver/1.0",
        },
        method="GET",
    )

    try:
        with request.urlopen(req, timeout=60) as response:
            data = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise ProductResolutionError(f"SerpApi HTTP {exc.code}: {detail}") from exc
    except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ProductResolutionError(f"SerpApi request failed: {exc}") from exc

    if not isinstance(data, dict):
        raise ProductResolutionError("SerpApi response was not a JSON object")
    if data.get("error"):
        raise ProductResolutionError(f"SerpApi error: {str(data['error'])[:400]}")
    metadata = data.get("search_metadata") or {}
    if isinstance(metadata, dict) and metadata.get("status") == "Error":
        raise ProductResolutionError("SerpApi reported an unsuccessful search")
    results = data.get("organic_results") or []
    if not isinstance(results, list):
        raise ProductResolutionError("SerpApi organic_results was not a list")

    checked_at = int(time.time())
    rows = []
    for item in results:
        if not isinstance(item, dict) or item.get("sponsored") is True:
            continue
        title = str(item.get("title") or "").strip()
        asin = str(item.get("asin") or "").strip().upper()
        availability = _serpapi_availability(item.get("stock"))
        if title and ASIN_RE.fullmatch(asin) and availability in STOCK_ALLOWED:
            row = {
                "title": title,
                "asin": asin,
                "parent_asin": asin,
                "availability_type": availability,
                "stock_checked_at": checked_at,
                "stock_source": "serpapi",
                "url": str(item.get("link_clean") or item.get("link") or ""),
            }
            price_usd = _extract_usd_price(item)
            if price_usd is not None:
                row.update({
                    "price_usd": price_usd,
                    "price_checked_at": checked_at,
                    "price_source": "serpapi",
                })
            rows.append(row)
    return rows




def _search_amazon_serper_candidates(product_name: str, api_key: str) -> list[dict]:
    """Discover likely Amazon product pages with Google results; this is NOT stock evidence."""
    global _SERPER_SEARCHES_USED
    if not api_key:
        raise ProductResolutionError("SERPER_API_KEY is missing")
    try:
        cap = int(os.environ.get("SERPER_MAX_SEARCHES_PER_RUN", SERPER_DEFAULT_MAX_SEARCHES_PER_RUN))
    except (TypeError, ValueError):
        cap = SERPER_DEFAULT_MAX_SEARCHES_PER_RUN
    cap = max(1, min(cap, 12))
    if _SERPER_SEARCHES_USED >= cap:
        raise ProductResolutionError(
            f"Serper run cap reached ({cap} searches); refusing additional discovery calls"
        )

    query = f'site:amazon.com "{product_name}"'
    payload = {"q": query, "num": 10, "gl": "us", "hl": "en"}
    req = request.Request(
        SERPER_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "HonestTroveProductResolver/1.0",
        },
        method="POST",
    )
    _SERPER_SEARCHES_USED += 1
    try:
        with request.urlopen(req, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise ProductResolutionError(f"Serper HTTP {exc.code}: {detail}") from exc
    except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ProductResolutionError(f"Serper request failed: {exc}") from exc

    if not isinstance(data, dict):
        raise ProductResolutionError("Serper response was not a JSON object")
    if data.get("error") or data.get("message"):
        raise ProductResolutionError(f"Serper error: {str(data.get('error') or data.get('message'))[:300]}")
    organic = data.get("organic") or []
    if not isinstance(organic, list):
        raise ProductResolutionError("Serper organic results were not a list")

    rows = []
    seen = set()
    for item in organic:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("link") or "").strip()
        if not title or not url:
            continue
        parsed = parse.urlparse(url)
        hostname = (parsed.hostname or "").lower()
        if hostname != "amazon.com" and not hostname.endswith(".amazon.com"):
            continue
        asin = _extract_asin({"url": url})
        if not asin or asin in seen:
            continue
        seen.add(asin)
        rows.append({
            "title": title,
            "asin": asin,
            "parent_asin": asin,
            "availability_type": "UNKNOWN",
            "stock_checked_at": 0,
            "stock_source": "serper_candidate",
            "url": url,
        })
        if len(rows) >= MAX_RESULTS_PER_SEARCH:
            break
    return rows


def _search_amazon_serper(product_name: str, api_key: str) -> list[dict]:
    """Use Serper for discovery, then require Apify's Amazon-page stock details."""
    candidates = _search_amazon_serper_candidates(product_name, api_key)
    if not candidates:
        return []

    apify_token = _provider_api_key("apify")
    if not apify_token:
        raise ProductResolutionError(
            "Serper found candidate Amazon pages, but TEST_API/APIFY_API_TOKEN is missing; "
            "stock cannot be verified"
        )
    if not _provider_spending_enabled("apify"):
        raise ProductResolutionError(
            "Serper is discovery-only. Enable the existing Apify stock-verification guard "
            "for this run before accepting any discovered ASIN"
        )

    details = _apify_get_items_by_asin([row["asin"] for row in candidates], apify_token)
    verified = []
    for candidate in candidates:
        official = details.get(candidate["asin"])
        if not official:
            continue
        row = dict(official)
        row["discovery_source"] = "serper"
        row["discovery_url"] = candidate["url"]
        # stock_source remains "apify": only Apify's Amazon product-page detail
        # response can satisfy the existing in-stock publication gate.
        verified.append(row)
    return verified


def _creators_partner_settings() -> tuple[str, str]:
    """Read the marketplace and Associate tag without exposing either in logs."""
    # config.json is authoritative because Affiliate builds published URLs from
    # that same value. Environment variables are only fallbacks for local tests.
    env_tag = os.environ.get("AFFILIATE_TAG", "").strip() or os.environ.get("AMAZON_PARTNER_TAG", "").strip()
    tag = ""
    marketplace = os.environ.get("AMAZON_MARKETPLACE", "").strip()
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        affiliate = cfg.get("affiliate") or {}
        tag = str(affiliate.get("tag") or "").strip() or env_tag
        market_code = str(affiliate.get("marketplace") or "com").strip().lower()
        market_map = {
            "com": "www.amazon.com", "co.uk": "www.amazon.co.uk", "de": "www.amazon.de",
            "fr": "www.amazon.fr", "ca": "www.amazon.ca", "eg": "www.amazon.eg",
            "sa": "www.amazon.sa", "ae": "www.amazon.ae", "in": "www.amazon.in",
        }
        marketplace = marketplace or market_map.get(market_code, "www.amazon.com")
    except (OSError, json.JSONDecodeError):
        tag = env_tag
        marketplace = marketplace or "www.amazon.com"
    if not tag or tag.startswith("YOURTAG"):
        raise ProductResolutionError("Creators API needs a valid Associate tag in config.json or AFFILIATE_TAG")
    return tag, marketplace


def _creators_token_endpoint(version: str | None = None) -> str:
    """Map the credential's regional version to Amazon's Login with Amazon endpoint."""
    version = str(version or os.environ.get("AMAZON_CREATORS_CREDENTIAL_VERSION") or "3.1").strip()
    if version not in CREATORS_TOKEN_URLS:
        raise ProductResolutionError(
            "AMAZON_CREATORS_CREDENTIAL_VERSION must be 3.1 (NA), 3.2 (EU), or 3.3 (FE)"
        )
    return CREATORS_TOKEN_URLS[version]


def _creators_access_token() -> str:
    """Obtain and cache the Creators API OAuth token for this workflow process."""
    global _CREATORS_ACCESS_TOKEN, _CREATORS_TOKEN_EXPIRES_AT
    if _CREATORS_ACCESS_TOKEN and time.time() < (_CREATORS_TOKEN_EXPIRES_AT - 60):
        return _CREATORS_ACCESS_TOKEN
    client_id = os.environ.get("AMAZON_CREATORS_CLIENT_ID", "").strip()
    client_secret = os.environ.get("AMAZON_CREATORS_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise ProductResolutionError("Set AMAZON_CREATORS_CLIENT_ID and AMAZON_CREATORS_CLIENT_SECRET")
    token_url = os.environ.get("AMAZON_CREATORS_TOKEN_URL", "").strip() or _creators_token_endpoint()
    payload = {
        "grant_type": "client_credentials", "client_id": client_id,
        "client_secret": client_secret, "scope": "creatorsapi::default",
    }
    req = request.Request(
        token_url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST",
    )
    try:
        with request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise ProductResolutionError(f"Creators API OAuth HTTP {exc.code}: {detail}") from exc
    except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ProductResolutionError(f"Creators API OAuth request failed: {exc}") from exc
    token = str(data.get("access_token") or "").strip() if isinstance(data, dict) else ""
    if not token:
        message = (data.get("error_description") or data.get("error") or data) if isinstance(data, dict) else data
        raise ProductResolutionError(f"Creators API OAuth returned no access token: {str(message)[:400]}")
    try:
        expires_in = max(120, int(data.get("expires_in", 3600)))
    except (TypeError, ValueError):
        expires_in = 3600
    _CREATORS_ACCESS_TOKEN = token
    _CREATORS_TOKEN_EXPIRES_AT = time.time() + expires_in
    return token


def _availability_from_listings(listings: list[dict]) -> str:
    """Return explicit availability from New offers; unknown is never treated as stock."""
    statuses = []
    for listing in listings or []:
        if not isinstance(listing, dict):
            continue
        condition = listing.get("condition") or {}
        condition_value = str(condition.get("value") or "").upper()
        if condition_value and condition_value != "NEW":
            continue
        availability = listing.get("availability") or {}
        status = str(availability.get("type") or "").strip().upper()
        if status:
            statuses.append(status)
    for preferred in ("IN_STOCK", "INSTOCK", "INSTOCKSCARCE"):
        if preferred in statuses:
            return preferred
    return statuses[0] if statuses else "UNKNOWN"


def _creators_usd_price_from_listings(listings: list[dict]) -> float | None:
    """Extract a New offer's USD price without persisting image or display assets."""
    for listing in listings or []:
        if not isinstance(listing, dict):
            continue
        condition = listing.get("condition") or {}
        condition_value = str(condition.get("value") or "").upper()
        if condition_value and condition_value != "NEW":
            continue
        money = ((listing.get("price") or {}).get("money") or {})
        amount = money.get("amount")
        currency = str(money.get("currency") or "").upper()
        value = _parse_usd_price(amount, currency)
        if value is not None:
            return value
    return None


def _creators_rows_from_items(items: list[dict], include_unavailable: bool = False) -> list[dict]:
    """Extract title, ASIN, parent ASIN and explicit stock status only."""
    rows = []
    checked_at = int(time.time())
    for item in items or []:
        if not isinstance(item, dict):
            continue
        asin = str(item.get("asin") or "").strip().upper()
        title_node = ((item.get("itemInfo") or {}).get("title") or {})
        title = str(title_node.get("displayValue") or "").strip()
        listings = ((item.get("offersV2") or {}).get("listings") or [])
        availability_type = _availability_from_listings(listings)
        if not (title and ASIN_RE.fullmatch(asin)):
            continue
        if not include_unavailable and availability_type not in STOCK_ALLOWED:
            continue
        parent_asin = str(item.get("parentASIN") or asin).strip().upper()
        if not ASIN_RE.fullmatch(parent_asin):
            parent_asin = asin
        row = {
            "title": title,
            "asin": asin,
            "parent_asin": parent_asin,
            "availability_type": availability_type,
            "stock_checked_at": checked_at,
            "stock_source": "creators_api",
            "url": str(item.get("detailPageURL") or ""),
        }
        price_usd = _creators_usd_price_from_listings(listings)
        if price_usd is not None:
            row.update({
                "price_usd": price_usd,
                "price_checked_at": checked_at,
                "price_source": "creators_api",
            })
        rows.append(row)
    return rows


def _creators_rows_from_response(data: dict, include_unavailable: bool = False) -> list[dict]:
    """Keep only product identity and stock fields from the official API response."""
    items = (data.get("searchResult") or {}).get("items") or []
    return _creators_rows_from_items(items, include_unavailable=include_unavailable)


_CREATORS_LAST_CATALOG_REQUEST_AT = 0.0
CREATORS_MIN_REQUEST_INTERVAL_SECONDS = 1.25
CREATORS_MAX_429_RETRIES = 3


def _creators_catalog_json(req: request.Request, operation: str) -> dict:
    """Call Creators catalog APIs at <=1 TPS and retry temporary HTTP 429s."""
    global _CREATORS_LAST_CATALOG_REQUEST_AT
    retries = 0
    while True:
        elapsed = time.monotonic() - _CREATORS_LAST_CATALOG_REQUEST_AT
        wait_for = CREATORS_MIN_REQUEST_INTERVAL_SECONDS - elapsed
        if wait_for > 0:
            time.sleep(wait_for)
        _CREATORS_LAST_CATALOG_REQUEST_AT = time.monotonic()
        try:
            with request.urlopen(req, timeout=60) as response:
                data = json.loads(response.read().decode("utf-8"))
            if not isinstance(data, dict):
                raise ProductResolutionError(f"{operation} returned a non-object response")
            return data
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:600]
            if exc.code == 429 and retries < CREATORS_MAX_429_RETRIES:
                retry_after = 0.0
                try:
                    retry_after = float(exc.headers.get("Retry-After", 0) or 0)
                except (TypeError, ValueError):
                    retry_after = 0.0
                delay = max(retry_after, float(2 ** retries))
                retries += 1
                log.warning(
                    "%s throttled by Amazon (HTTP 429); retry %d/%d after %.1fs",
                    operation, retries, CREATORS_MAX_429_RETRIES, delay,
                )
                time.sleep(delay)
                continue
            raise ProductResolutionError(f"{operation} HTTP {exc.code}: {detail}") from exc
        except (error.URLError, TimeoutError) as exc:
            raise ProductResolutionError(f"{operation} request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ProductResolutionError(f"{operation} returned invalid JSON: {exc}") from exc


def _creators_get_items_by_asin(asins: list[str]) -> dict[str, dict]:
    """Check ASINs and retain explicit unavailable/not-found outcomes.

    A missing item without an explicit Amazon error remains UNKNOWN. This is
    important: transport, quota, and partial-response failures must never be
    mistaken for proof that a product was deleted.
    """
    unique = []
    seen = set()
    for value in asins or []:
        asin = str(value or "").strip().upper()
        if ASIN_RE.fullmatch(asin) and asin not in seen:
            seen.add(asin)
            unique.append(asin)
    if not unique:
        return {}

    token = _creators_access_token()
    partner_tag, marketplace = _creators_partner_settings()
    found: dict[str, dict] = {}
    checked_at = int(time.time())

    def mark_not_found(asin: str, code: str, message: str) -> None:
        found[asin] = {
            "asin": asin,
            "title": "",
            "parent_asin": asin,
            "availability_type": "ITEM_NOT_FOUND",
            "stock_checked_at": checked_at,
            "stock_source": "creators_api",
            "stock_error_code": code,
            "stock_error_message": str(message or "")[:240],
        }

    for offset in range(0, len(unique), 10):
        batch = unique[offset:offset + 10]
        payload = {
            "itemIds": batch,
            "itemIdType": "ASIN",
            "partnerTag": partner_tag,
            "marketplace": marketplace,
            "condition": "New",
            "resources": [
                "itemInfo.title",
                "offersV2.listings.availability",
                "offersV2.listings.condition",
                "offersV2.listings.price",
                "parentASIN",
            ],
        }
        req = request.Request(
            CREATORS_GET_ITEMS_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-marketplace": marketplace,
                "User-Agent": "HonestTroveProductResolver/5.0",
            },
            method="POST",
        )
        try:
            data = _creators_catalog_json(req, "Creators API GetItems")
        except ProductResolutionError as exc:
            # Amazon documents HTTP 404 ResourceNotFoundException when every
            # requested GetItems identifier is invalid. Other 404s/errors are
            # not interpreted as deleted products.
            message = str(exc)
            marker = "HTTP 404:"
            if marker not in message:
                raise
            raw = message.split(marker, 1)[1].strip()
            try:
                error_data = json.loads(raw)
            except json.JSONDecodeError:
                raise
            error_type = str(error_data.get("__type") or "")
            # This request targets GetItems with ASIN identifiers; Amazon's
            # documented all-invalid response is ResourceNotFoundException.
            is_item_not_found = "ResourceNotFoundException" in error_type
            if not is_item_not_found:
                raise
            # A GetItems ResourceNotFoundException is Amazon's documented
            # response when every ASIN in this request is invalid.
            for asin in batch:
                mark_not_found(asin, "ResourceNotFoundException", error_data.get("message", "Item not found"))
            log.warning("Creators API GetItems confirmed no matching item for %d ASIN(s) in batch.", len(batch))
            continue

        # Amazon's response examples use itemsResult; current API references
        # may also expose itemResults. Accept both spellings.
        result_key = ""
        result = data.get("itemResults")
        if isinstance(result, dict):
            result_key = "itemResults"
        else:
            result = data.get("itemsResult")
            if isinstance(result, dict):
                result_key = "itemsResult"
            else:
                result = {}

        rows = _creators_rows_from_items(result.get("items") or [], include_unavailable=True)
        for row in rows:
            found[row["asin"]] = row

        for error_row in data.get("errors") or []:
            if not isinstance(error_row, dict):
                continue
            code = str(error_row.get("code") or "")
            message = str(error_row.get("message") or "")
            # The documented partial response names an invalid ASIN in the
            # error message. Only map errors that explicitly identify the ID.
            if code not in {"ItemNotFound", "InvalidParameterValue"}:
                continue
            error_text = json.dumps(error_row, ensure_ascii=False)
            for asin in batch:
                if asin in error_text.upper():
                    mark_not_found(asin, code, message)

        if data.get("errors"):
            log.warning(
                "Creators API GetItems partial response: returned=%d requested=%d "
                "container=%s errors=%d",
                len(rows), len(batch), result_key or "missing", len(data.get("errors") or []),
            )
        elif not result_key:
            log.warning(
                "Creators API GetItems response has no recognized result container; keys=%s",
                sorted(data.keys()),
            )
    return found


def _search_amazon_creators_api(product_name: str) -> list[dict]:
    """Search for new-condition Amazon offers and retain only explicitly in-stock items."""
    token = _creators_access_token()
    partner_tag, marketplace = _creators_partner_settings()
    payload = {
        "keywords": product_name,
        "partnerTag": partner_tag,
        "marketplace": marketplace,
        "availability": "Available",
        "condition": "New",
        "itemCount": 10,
        "resources": [
            "itemInfo.title",
            "offersV2.listings.availability",
            "offersV2.listings.condition",
            "offersV2.listings.price",
            "parentASIN",
        ],
    }
    req = request.Request(
        CREATORS_SEARCH_URL, data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "Accept": "application/json", "x-marketplace": marketplace,
            "User-Agent": "HonestTroveProductResolver/5.0",
        }, method="POST",
    )
    data = _creators_catalog_json(req, "Creators API SearchItems")
    rows = _creators_rows_from_response(data)
    if not rows and data.get("errors"):
        raise ProductResolutionError(f"Creators API returned no valid in-stock items: {str(data.get('errors'))[:400]}")
    return rows


def _search_amazon_with_provider(product_name: str, provider: str, api_token: str = "") -> list[dict]:
    """Search via SerpApi, Apify, or Serper discovery with mandatory Apify stock verification."""
    if provider == "serpapi":
        keys = _serpapi_api_keys(api_token)
        if not keys:
            raise ProductResolutionError("SERPAPI_API_KEY (or SERPAPI_API_KEY_2/_3/_4) is missing")
        last_error = None
        for index, key in enumerate(keys):
            try:
                return _search_amazon_serpapi(product_name, key)
            except ProductResolutionError as exc:
                last_error = exc
                # Do not rotate keys for exhausted quota, rate limits, invalid credentials,
                # forbidden access, or any SerpApi account-level response. Extra keys are
                # for authorized team-key resilience, not for extending plan allowances.
                transient = bool(
                    re.search(r"SerpApi HTTP 5\d\d\b|SerpApi request failed:", str(exc), re.I)
                )
                if not transient or index == len(keys) - 1:
                    raise
                log.warning(
                    "SerpApi transient service/network failure; trying next configured team key (%d/%d)",
                    index + 1, len(keys),
                )
        if last_error:
            raise last_error
        raise ProductResolutionError("SerpApi search failed without a response")
    if provider == "apify":
        return _search_amazon_apify(product_name, api_token)
    if provider == "serper":
        return _search_amazon_serper(product_name, api_token)
    if provider == "creators_api":
        return _search_amazon_creators_api(product_name)
    raise ProductResolutionError("Provider must be Creators API, SerpApi, Apify, or Serper discovery.")


def _search_amazon(product_name: str, api_token: str) -> list[dict]:
    """Dispatch to the configured primary discovery provider."""
    return _search_amazon_with_provider(product_name, _selected_provider(), api_token)

def _stock_check_fresh(item: dict) -> bool:
    try:
        checked_at = float(item.get("stock_checked_at") or 0)
    except (TypeError, ValueError):
        return False
    source = str(item.get("stock_source") or item.get("price_source") or "").lower()
    max_age = 60 * 60 if source == "creators_api" else STOCK_MAX_AGE_SECONDS
    return checked_at > 0 and 0 <= (time.time() - checked_at) <= max_age


def _trusted_item(item: dict) -> bool:
    """True only when the exact ASIN/title has a fresh automated in-stock check."""
    asin = str(item.get("asin") or "").strip().upper()
    verified_title = str(item.get("verified_product_title") or "")
    name = str(item.get("display_name") or item.get("name") or "").strip()
    availability = str(item.get("availability_type") or "").strip().upper()
    return (
        item.get("asin_verified") is True
        and bool(ASIN_RE.fullmatch(asin))
        and title_matches(name, verified_title)
        and availability in STOCK_ALLOWED
        and str(item.get("stock_source") or "").lower() in {"serpapi", "apify", "creators_api"}
        and _stock_check_fresh(item)
    )


def _linkable_asin_item(item: dict) -> bool:
    """A known ASIN can be linked in a queued draft before its daily stock audit."""
    asin = str(item.get("asin") or "").strip().upper()
    return item.get("asin_verified") is True and bool(ASIN_RE.fullmatch(asin))


def _editorial_review_required(meta: dict) -> bool:
    """Keep editorial review independent from temporary product-stock failures."""
    if "editorial_review_required" in meta:
        return bool(meta.get("editorial_review_required"))
    source = str(meta.get("source") or "").strip().lower()
    return not (
        source.startswith("ai:")
        or source == "seed"
        or meta.get("editorial_approved") is True
    )


def _json_string_set(env_name: str) -> set[str]:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return set()
    try:
        value = json.loads(raw)
        if isinstance(value, list):
            return {str(v).strip().upper() for v in value if ASIN_RE.fullmatch(str(v).strip().upper())}
    except json.JSONDecodeError:
        pass
    return {
        part.strip().upper()
        for part in raw.split(",")
        if ASIN_RE.fullmatch(part.strip().upper())
    }


def _load_product_registry(
    exclude_slug: str | None = None,
    reserved_asins: set[str] | None = None,
    reserved_parent_asins: set[str] | None = None,
) -> tuple[set[str], set[str]]:
    """Collect product identities already used by other queued/live articles."""
    used_asins = {str(v).strip().upper() for v in (reserved_asins or set())}
    used_parents = {str(v).strip().upper() for v in (reserved_parent_asins or set())}
    if reserved_asins is not None or reserved_parent_asins is not None:
        return used_asins, used_parents

    used_asins.update(_json_string_set("EXTERNAL_ASINS_JSON"))
    used_parents.update(_json_string_set("EXTERNAL_PARENT_ASINS_JSON"))
    try:
        from util import QUEUE_DIR
        # External products are ASINs used by Blogger LIVE/SCHEDULED posts
        # that do not have queue metadata. Reserve them for every later run.
        audit_path = QUEUE_DIR / "product-audit.json"
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            for asin, details in (audit.get("external_products") or {}).items():
                asin = str(asin).strip().upper()
                parent = str((details or {}).get("parent_asin") or asin).strip().upper()
                if ASIN_RE.fullmatch(asin):
                    used_asins.add(asin)
                if ASIN_RE.fullmatch(parent):
                    used_parents.add(parent)
        except (OSError, json.JSONDecodeError):
            pass
        for meta_path in QUEUE_DIR.glob("*.json"):
            if meta_path.name in {"index.json", "product-audit.json"}:
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if exclude_slug and str(meta.get("slug") or "") == exclude_slug:
                continue
            for item in meta.get("items") or []:
                if not isinstance(item, dict):
                    continue
                asin = str(item.get("asin") or "").strip().upper()
                parent = str(item.get("parent_asin") or item.get("parentASIN") or asin).strip().upper()
                if ASIN_RE.fullmatch(asin):
                    used_asins.add(asin)
                if ASIN_RE.fullmatch(parent):
                    used_parents.add(parent)
    except OSError:
        pass
    return used_asins, used_parents


def _apply_candidate(
    item: dict,
    rows: list[dict],
    allow_missing_leading_brand: bool = False,
    used_asins: set[str] | None = None,
    used_parent_asins: set[str] | None = None,
) -> dict | None:
    """Accept only an exact title match, explicit in-stock offer and unused ASIN family."""
    name = str(item.get("display_name") or item.get("name") or "").strip()
    wanted = _normal_tokens(name)
    raw_name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    raw_tokens = [
        token.lower()
        for token in TOKEN_RE.findall(raw_name.lower())
        if token.lower() not in {"a", "an", "and", "the", "for", "with", "of", "to", "from", "best", "buying", "guide"}
    ]
    leading_token = raw_tokens[0] if raw_tokens else ""
    used_asins = used_asins if used_asins is not None else set()
    used_parent_asins = used_parent_asins if used_parent_asins is not None else set()

    requested_asin = str(item.get("asin") or "").strip().upper()
    strict_asin = item.get("strict_asin") is True
    for row in rows:
        title = str(row.get("title") or "").strip()
        asin = _extract_asin(row)
        parent_asin = str(row.get("parent_asin") or asin).strip().upper()
        availability = str(row.get("availability_type") or "").strip().upper()
        if strict_asin and (not requested_asin or asin != requested_asin):
            continue
        if not (
            asin and title and availability in STOCK_ALLOWED
            and str(row.get("stock_source") or "").lower() in {"serpapi", "apify", "creators_api"}
            and _stock_check_fresh(row)
            and asin not in used_asins
            and parent_asin not in used_parent_asins
        ):
            continue

        matches = title_matches(name, title)
        if not matches and allow_missing_leading_brand and leading_token:
            found = _normal_tokens(title)
            missing = wanted - found
            remaining = wanted - {leading_token}
            matches = (
                leading_token in wanted
                and missing == {leading_token}
                and len(remaining) >= 4
                and remaining.issubset(found)
            )

        if matches:
            result = dict(item)
            result["asin"] = asin
            result["parent_asin"] = parent_asin
            result["asin_verified"] = True
            result["verified_product_title"] = title
            result["availability_type"] = availability
            result["stock_checked_at"] = int(row.get("stock_checked_at") or time.time())
            result["stock_source"] = str(row.get("stock_source") or "apify").lower()
            result["url"] = str(row.get("url") or "")
            price_usd = _extract_usd_price(row)
            if price_usd is not None:
                result["price_usd"] = price_usd
                result["price_checked_at"] = int(row.get("price_checked_at") or row.get("stock_checked_at") or time.time())
                result["price_source"] = str(row.get("price_source") or row.get("stock_source") or "").lower()
            else:
                result.pop("price_usd", None)
                result.pop("price_checked_at", None)
                result.pop("price_source", None)
            return result
    return None


def resolve_items(
    items: list[dict],
    api_token: str | None = None,
    cache: dict | None = None,
    allow_unresolved: bool = False,
    exclude_slug: str | None = None,
    reserved_asins: set[str] | None = None,
    reserved_parent_asins: set[str] | None = None,
    force_refresh: bool = False,
) -> list[dict]:
    """Resolve products to fresh in-stock Amazon offers without reusing ASIN families."""
    provider = _selected_provider()
    api_token = (api_token if api_token is not None else _provider_api_key(provider)).strip()
    cache = cache if cache is not None else _load_cache()
    used_asins, used_parents = _load_product_registry(
        exclude_slug=exclude_slug,
        reserved_asins=reserved_asins,
        reserved_parent_asins=reserved_parent_asins,
    )
    resolved = [dict(item) for item in items]
    errors = []
    pending: dict[str, list[int]] = {}

    for index, item in enumerate(resolved):
        name = str(item.get("display_name") or item.get("name") or "").strip()
        if not name:
            errors.append("product item has no name")
            continue

        asin = str(item.get("asin") or "").strip().upper()
        parent = str(item.get("parent_asin") or asin).strip().upper()
        duplicate = bool(asin and (asin in used_asins or parent in used_parents))

        if _trusted_item(item) and not duplicate:
            used_asins.add(asin)
            used_parents.add(parent)
            continue

        if item.get("manual_verified") is True:
            if not ASIN_RE.fullmatch(asin):
                errors.append(f"{name}: curated catalogue item has an invalid ASIN")
                continue
            if duplicate:
                errors.append(f"{name}: curated ASIN {asin} is already reserved by another article")
                continue
            # Manual means the ASIN identity came from the user's catalogue;
            # it no longer means stock is trusted forever. The daily Amazon
            # audit must confirm availability before Blogger can publish it.
            item.update({
                "asin": asin,
                "parent_asin": parent if ASIN_RE.fullmatch(parent) else asin,
                "asin_verified": True,
                "verified_product_title": str(item.get("verified_product_title") or name),
                "availability_type": "UNKNOWN",
                "stock_checked_at": 0,
                "stock_source": "pending_audit",
                "manual_verified": True,
            })
            used_asins.add(asin)
            used_parents.add(item["parent_asin"])
            log.info("  CATALOG ASIN QUEUED FOR DAILY STOCK AUDIT: %s | ASIN=%s", name, asin)
            continue

        cache_key = _normal_name(name)
        cached = cache.get(cache_key)
        cached_asin = str(cached.get("asin") or "").strip().upper() if isinstance(cached, dict) else ""
        cached_parent = str(cached.get("parent_asin") or cached_asin).strip().upper() if isinstance(cached, dict) else ""
        cache_fresh = (
            isinstance(cached, dict)
            and bool(ASIN_RE.fullmatch(cached_asin))
            and title_matches(name, str(cached.get("title") or ""))
            and (not item.get("strict_asin") or cached_asin == asin)
            and str(cached.get("availability_type") or "").upper() in STOCK_ALLOWED
            and str(cached.get("stock_source") or "").lower() in {"serpapi", "apify", "creators_api"}
            and _stock_check_fresh(cached)
            and (
                item.get("selection_override") is True
                or (
                    _parse_usd_price(cached.get("price_usd")) is not None
                    and _stock_check_fresh({
                        "stock_checked_at": cached.get("price_checked_at"),
                        "stock_source": cached.get("price_source") or cached.get("stock_source"),
                    })
                    and str(cached.get("price_source") or cached.get("stock_source") or "").lower() in {"serpapi", "apify", "creators_api"}
                )
            )
            and cached_asin not in used_asins
            and cached_parent not in used_parents
        )
        if cache_fresh and not force_refresh:
            resolved[index].update({
                "asin": cached_asin,
                "parent_asin": cached_parent,
                "asin_verified": True,
                "verified_product_title": str(cached["title"]),
                "availability_type": str(cached["availability_type"]).upper(),
                "stock_checked_at": int(cached["stock_checked_at"]),
                "stock_source": str(cached.get("stock_source") or "").lower(),
            })
            if _parse_usd_price(cached.get("price_usd")) is not None:
                resolved[index]["price_usd"] = float(cached["price_usd"])
                resolved[index]["price_checked_at"] = int(cached.get("price_checked_at") or 0)
                resolved[index]["price_source"] = str(cached.get("price_source") or cached.get("stock_source") or "").lower()
            used_asins.add(cached_asin)
            used_parents.add(cached_parent)
            continue
        pending.setdefault(_normal_name(str(item.get("search_term") or name)), []).append(index)

    fallback_providers = [
        name for name in _fallback_provider_names(provider)
        if _provider_spending_enabled(name) and bool(_provider_api_key(name))
    ]

    primary_enabled = bool(api_token) and _provider_spending_enabled(provider)
    if pending and not primary_enabled and not fallback_providers and not allow_unresolved:
        if not api_token:
            reason = f"{_provider_secret_name(provider)} is missing"
        else:
            spend_variable = (
                "CREATORS_API_ENABLED" if provider == "creators_api"
                else ("SERPAPI_SPEND_ENABLED" if provider == "serpapi" else "APIFY_SPEND_ENABLED")
            )
            reason = (
                f"{provider} is disabled; set CREATORS_API_ENABLED=true after reviewing the provider settings"
                if provider == "creators_api"
                else f"{provider} spending is disabled; set {spend_variable}=true after reviewing the allowance"
            )
        raise ProductResolutionError(reason + "; refusing to publish an unverified product URL")

    def apply_rows(rows: list[dict], source: str, indexes: list[int]) -> list[int]:
        remaining = []
        for index in indexes:
            candidate = _apply_candidate(
                resolved[index],
                rows,
                allow_missing_leading_brand=(source == "serpapi"),
                used_asins=used_asins,
                used_parent_asins=used_parents,
            )
            if candidate is None:
                remaining.append(index)
                continue
            resolved[index] = candidate
            used_asins.add(candidate["asin"])
            used_parents.add(candidate.get("parent_asin") or candidate["asin"])
            cache[_normal_name(str(candidate.get("display_name") or candidate.get("name") or ""))] = {
                "asin": candidate["asin"],
                "parent_asin": candidate.get("parent_asin") or candidate["asin"],
                "title": candidate["verified_product_title"],
                "availability_type": candidate["availability_type"],
                "stock_checked_at": candidate["stock_checked_at"],
                "stock_source": str(candidate.get("stock_source") or provider).lower(),
                "price_usd": candidate.get("price_usd"),
                "price_checked_at": candidate.get("price_checked_at"),
                "price_source": candidate.get("price_source"),
                "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        return remaining

    primary_globally_failed = False
    for search_term, indexes in pending.items():
        primary_error = None
        unresolved = list(indexes)
        if primary_enabled and not primary_globally_failed:
            try:
                primary_rows = _search_amazon(search_term, api_token)
                unresolved = apply_rows(primary_rows, provider, unresolved)
            except ProductResolutionError as exc:
                primary_error = exc
                log.warning("Amazon primary search failed | %s | %s", search_term, exc)
                if allow_unresolved and _is_global_provider_error(exc):
                    primary_globally_failed = True
        else:
            primary_error = ProductResolutionError(
                f"{provider} is unavailable for this run; using pending queue entries where allowed"
            )

        if unresolved and primary_error and _is_global_provider_error(primary_error) and not fallback_providers and not allow_unresolved:
            raise primary_error

        fallback_errors = []
        for fallback_provider in list(fallback_providers):
            if not unresolved:
                break
            fallback_key = _provider_api_key(fallback_provider)
            try:
                fallback_rows = _search_amazon_with_provider(search_term, fallback_provider, fallback_key)
            except ProductResolutionError as exc:
                fallback_errors.append(str(exc))
                log.warning("Amazon fallback search failed | provider=%s | %s", fallback_provider, exc)
                if _is_global_provider_error(exc):
                    if fallback_provider == "serper":
                        # A missing/limited Serper balance should not block the
                        # independent Apify search fallback. Disable Serper for
                        # the remaining products in this run after a global error.
                        fallback_providers = [name for name in fallback_providers if name != "serper"]
                        continue
                    if allow_unresolved:
                        fallback_providers = [
                            name for name in fallback_providers if name != fallback_provider
                        ]
                        break
                    raise
                continue
            unresolved = apply_rows(fallback_rows, fallback_provider, unresolved)

        if unresolved:
            for index in unresolved:
                item = resolved[index]
                name = item.get("display_name") or item.get("name")
                if primary_error:
                    message = f"{primary_error}; no verified in-stock fallback match for: {name}"
                elif fallback_errors:
                    message = f"{'; '.join(fallback_errors[:2])}; no unique in-stock match for: {name}"
                else:
                    message = f"no unique verified in-stock Amazon match for: {name}"
                errors.append(message)
                log.warning("product resolution failed | %s", message)
                # Preserve a previously known ASIN as a pending audit candidate.
                # A quota/auth outage is not evidence that the product is unavailable.
                existing_asin = str(item.get("asin") or "").strip().upper()
                if allow_unresolved and item.get("asin_verified") is True and ASIN_RE.fullmatch(existing_asin):
                    item["availability_type"] = "UNKNOWN"
                    item["stock_checked_at"] = 0
                    item["stock_source"] = "pending_audit"
                    item["parent_asin"] = str(item.get("parent_asin") or existing_asin)
                else:
                    item["asin_verified"] = False
                    item["url"] = ""
                    item.pop("availability_type", None)
                    item.pop("stock_checked_at", None)
                    item.pop("stock_source", None)
        _save_cache(cache)

    if errors and not allow_unresolved:
        raise ProductResolutionError("; ".join(errors[:4]))
    return resolved

def resolve_item(item: dict, api_token: str | None = None, cache: dict | None = None) -> dict:
    """Compatibility helper for callers that resolve one product at a time."""
    return resolve_items([item], api_token=api_token, cache=cache)[0]


def resolve_topic_items(topic: dict, allow_unresolved: bool = False) -> dict:
    """Resolve products; unresolved items may stay queued for the daily ASIN audit."""
    items = topic.get("items") or []
    if not items:
        raise ProductResolutionError(f"{topic.get('slug', 'topic')}: no products to resolve")
    topic["items"] = resolve_items(
        items,
        exclude_slug=str(topic.get("slug") or ""),
        allow_unresolved=allow_unresolved,
    )
    return topic


def product_cards_html(items: list[dict], affiliate) -> str:
    cards = []
    for item in items:
        if not _trusted_item(item):
            raise ProductResolutionError(f"unverified ASIN for {item.get('name', 'product')}")
        cards.append(affiliate.product_box(item, label="View Product on Amazon"))
    return (
        '<section class="product-links">'
        '<h2 style="background-color:#f1f3f4;padding:10px 15px;border-left:5px solid #2e7d32;'
        'font-size:20px;color:#202124;margin-top:30px;margin-bottom:15px;">Products in This Guide</h2>'
        + "".join(cards) + "</section>"
    )


def _disable_amazon_link(body: str, url: str) -> str:
    """Turn every CTA for an unverified product into non-clickable text."""
    if not url:
        return body
    variants = {url, html_lib.escape(url, quote=True)}
    for candidate in variants:
        pattern = re.compile(
            r"<a\b(?=[^>]*\bhref\s*=\s*(['\"])" + re.escape(candidate) +
            r"\1)[^>]*>([\s\S]*?)</a\s*>",
            re.I,
        )
        body = pattern.sub(
            lambda match: '<span class="amazon-unavailable">' + match.group(2) + "</span>",
            body,
        )
    return body


def _published_priority() -> list[str]:
    raw = os.environ.get("PUBLISHED_SLUGS_JSON", "").strip()
    if not raw:
        return []
    try:
        values = json.loads(raw)
        return [str(v) for v in values if isinstance(v, str)]
    except json.JSONDecodeError:
        log.warning("PUBLISHED_SLUGS_JSON is invalid; using generation order for article priority")
        return []


def _blogger_titles_from_env() -> list[str]:
    raw = os.environ.get("BLOGGER_TITLES_JSON", "").strip()
    if not raw:
        return []
    try:
        values = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("BLOGGER_TITLES_JSON is invalid; ignoring remote article-title reservations")
        return []
    return [str(value).strip() for value in values if isinstance(value, str) and str(value).strip()]


def _article_title_key(value: str) -> str:
    return " ".join(TOKEN_RE.findall(str(value or "").lower()))


def _article_text_for_dedupe(value: str) -> str:
    text = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1\s*>", " ", str(value or ""), flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text).lower()
    return " ".join(TOKEN_RE.findall(text))


def _queue_articles_duplicate(meta_a: dict, meta_b: dict) -> bool:
    """Conservative duplicate check: exact body, or same title + near-identical body."""
    from util import QUEUE_DIR
    slug_a = str(meta_a.get("slug") or "")
    slug_b = str(meta_b.get("slug") or "")
    html_a = QUEUE_DIR / str(meta_a.get("html_file") or f"{slug_a}.html")
    html_b = QUEUE_DIR / str(meta_b.get("html_file") or f"{slug_b}.html")
    try:
        text_a = _article_text_for_dedupe(html_a.read_text(encoding="utf-8"))
        text_b = _article_text_for_dedupe(html_b.read_text(encoding="utf-8"))
    except OSError:
        return False
    if min(len(text_a), len(text_b)) < 1200:
        return False
    if text_a == text_b:
        return True
    same_title = _article_title_key(meta_a.get("title", "")) == _article_title_key(meta_b.get("title", ""))
    if not same_title:
        return False
    return difflib.SequenceMatcher(None, text_a.split(), text_b.split(), autojunk=False).ratio() >= 0.88


def _remove_duplicate_pending_queue_articles(
    files: list[Path], metadata_by_path: dict[Path, dict], protected_slugs: set[str]
) -> list[str]:
    """Remove only highly-confident pending duplicates; never delete Blogger-managed slugs."""
    ordered = sorted(files, key=lambda path: (
        0 if str(metadata_by_path[path].get("slug") or path.stem) in protected_slugs else 1,
        str(metadata_by_path[path].get("slug") or path.stem),
    ))
    keepers: list[dict] = []
    removed: list[str] = []
    from util import QUEUE_DIR
    for path in ordered:
        meta = metadata_by_path[path]
        slug = str(meta.get("slug") or path.stem)
        if any(_queue_articles_duplicate(meta, kept) for kept in keepers):
            if slug in protected_slugs:
                # Two Blogger posts are both protected here; Blogger cleanup
                # handles those explicitly, so preserve both queue manifests.
                keepers.append(meta)
                continue
            for candidate in (
                path,
                QUEUE_DIR / str(meta.get("html_file") or f"{slug}.html"),
                QUEUE_DIR / f"{slug}.md",
            ):
                try:
                    candidate.unlink(missing_ok=True)
                except OSError as exc:
                    log.warning("Could not remove duplicate queue file %s: %s", candidate.name, exc)
            removed.append(slug)
            log.warning("Removed duplicate pending queue article: %s", slug)
        else:
            keepers.append(meta)
    return removed


def audit_queue_products() -> dict:
    """Recheck stock, remove duplicate ASIN families, and rewrite every queued article's CTAs."""
    from affiliate import Affiliate
    from util import QUEUE_DIR, load_config, load_state
    from render import rebuild_index, refresh_product_ctas

    cfg = load_config()
    aff = Affiliate(cfg)
    files = []
    metadata_by_path = {}
    published_slugs = set(_published_priority())
    for meta_path in QUEUE_DIR.glob("*.json"):
        if meta_path.name in {"index.json", "product-audit.json"}:
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(meta, dict) or not (meta.get("items") or []):
            continue
        if str(meta.get("slug") or meta_path.stem) in published_slugs:
            continue
        files.append(meta_path)
        metadata_by_path[meta_path] = meta

    provider = _selected_provider()
    api_token = _provider_api_key(provider)
    primary_search_enabled = bool(api_token) and _provider_spending_enabled(provider)
    # Bulk stock audits are intentionally handled by Apify product-page details;
    # this uses a separate token and spending gate from the SerpApi discovery path.
    audit_api_token = _provider_api_key("apify")

    # Audit Blogger-managed posts first; live, scheduled and draft slugs are protected.
    state = load_state()
    blogger_titles = _blogger_titles_from_env()
    if blogger_titles:
        known_titles = set(str(title).strip() for title in (state.get("blogger_titles") or []) if str(title).strip())
        known_titles.update(blogger_titles)
        state["blogger_titles"] = sorted(known_titles)
    generated = {
        str(row.get("slug") or ""): str(row.get("ts") or "")
        for row in (state.get("generated") or [])
        if isinstance(row, dict)
    }
    published_order = list(published_slugs)
    protected_slugs = set(published_order)
    duplicate_queue_slugs = _remove_duplicate_pending_queue_articles(files, metadata_by_path, protected_slugs)
    if duplicate_queue_slugs:
        removed_set = set(duplicate_queue_slugs)
        files = [path for path in files if str(metadata_by_path[path].get("slug") or path.stem) not in removed_set]
        for path in list(metadata_by_path):
            if str(metadata_by_path[path].get("slug") or path.stem) in removed_set:
                metadata_by_path.pop(path, None)
        state["queued_slugs"] = [
            slug for slug in (state.get("queued_slugs") or []) if slug not in removed_set
        ]
    published_rank = {slug: index for index, slug in enumerate(published_order)}
    files.sort(key=lambda path: (
        0 if str(metadata_by_path[path].get("slug") or "") in published_rank else 1,
        published_rank.get(str(metadata_by_path[path].get("slug") or ""), 10**9),
        generated.get(str(metadata_by_path[path].get("slug") or ""), "9999"),
        str(metadata_by_path[path].get("slug") or path.stem),
    ))

    external_asins = sorted(_json_string_set("EXTERNAL_ASINS_JSON"))
    # Live Blogger ASINs are included in the same official GetItems audit.
    # Their title evidence enables only exact-title replacement searches.
    blogger_asins = _json_string_set("BLOGGER_ASINS_JSON")
    try:
        raw_blogger_names = json.loads(os.environ.get("BLOGGER_PRODUCT_NAMES_JSON", "{}") or "{}")
    except json.JSONDecodeError:
        raw_blogger_names = {}
    blogger_product_names = {
        str(asin).strip().upper(): str(name or "").strip()
        for asin, name in (raw_blogger_names.items() if isinstance(raw_blogger_names, dict) else [])
        if ASIN_RE.fullmatch(str(asin).strip().upper()) and str(name or "").strip()
    }
    all_existing_asins: set[str] = set(blogger_asins)
    product_names_by_asin: dict[str, str] = dict(blogger_product_names)
    for meta in metadata_by_path.values():
        for item in meta.get("items") or []:
            asin = str(item.get("asin") or "").strip().upper()
            if ASIN_RE.fullmatch(asin):
                all_existing_asins.add(asin)
                product_names_by_asin.setdefault(
                    asin, str(item.get("search_term") or item.get("display_name") or item.get("name") or "")
                )

    # Prefer official Creators API GetItems for existing ASINs. Apify and
    # SerpApi remain guarded fallbacks when the official offer is missing/stale.
    stock_by_asin: dict[str, dict] = {}
    creators_enabled = _provider_spending_enabled("creators_api")
    if all_existing_asins and creators_enabled:
        try:
            stock_by_asin = _creators_get_items_by_asin(sorted(all_existing_asins))
            log.info(
                "Creators API daily stock check returned %d of %d ASINs.",
                len(stock_by_asin), len(all_existing_asins),
            )
        except ProductResolutionError as exc:
            log.warning("Creators API daily stock check unavailable; trying guarded fallbacks: %s", exc)

    unresolved_asins = {
        asin for asin in all_existing_asins
        if asin not in stock_by_asin
        or stock_by_asin[asin].get("availability_type") not in STOCK_ALLOWED
    }
    apify_enabled = bool(audit_api_token) and _provider_spending_enabled("apify")
    if unresolved_asins and apify_enabled:
        try:
            apify_rows = _apify_get_items_by_asin(sorted(unresolved_asins), audit_api_token)
            # Do not let an inconclusive Apify result erase an explicit negative
            # status already returned by Amazon Creators API.
            for asin, row in apify_rows.items():
                availability = str(row.get("availability_type") or "UNKNOWN").upper()
                previous = stock_by_asin.get(asin) or {}
                previous_status = str(previous.get("availability_type") or "").upper()
                if availability != "UNKNOWN" or previous_status not in {
                    "OUT_OF_STOCK", "OUTOFSTOCK", "UNAVAILABLE", "AVAILABLEDATE",
                    "AVAILABLE_DATE", "LEADTIME", "PREORDER", "ITEM_NOT_FOUND",
                }:
                    stock_by_asin[asin] = row
            log.info(
                "Apify fallback stock check returned %d of %d unresolved ASINs.",
                len(apify_rows), len(unresolved_asins),
            )
        except ProductResolutionError as exc:
            log.warning("Apify fallback stock check unavailable; trying SerpApi fallback: %s", exc)

    serpapi_keys = _serpapi_api_keys()
    serpapi_enabled = bool(serpapi_keys) and _provider_spending_enabled("serpapi")
    unresolved_asins = {
        asin for asin in all_existing_asins
        if asin not in stock_by_asin
        or stock_by_asin[asin].get("availability_type") not in STOCK_ALLOWED
    }
    if unresolved_asins and serpapi_enabled:
        for asin in sorted(unresolved_asins):
            query = f'{product_names_by_asin.get(asin, "")} {asin}'.strip()
            for api_key in serpapi_keys:
                try:
                    rows = _search_amazon_serpapi(query, api_key)
                except ProductResolutionError as exc:
                    log.warning("SerpApi daily stock check failed for %s: %s", asin, str(exc)[:180])
                    if _is_global_provider_error(exc):
                        break
                    continue
                exact = next(
                    (row for row in rows if str(row.get("asin") or "").upper() == asin),
                    None,
                )
                if exact and title_matches(
                    product_names_by_asin.get(asin, ""), str(exact.get("title") or "")
                ):
                    stock_by_asin[asin] = exact
                    break
    if all_existing_asins and not stock_by_asin:
        log.warning(
            "No automated stock provider returned results. Articles will remain queued; "
            "generation and the daily audit schedule can continue."
        )

    # For a live Blogger ASIN that Amazon explicitly marks unavailable or
    # cannot find, try a tightly matched replacement. Unknown/missing responses
    # are not treated as deleted products and never trigger replacement.
    blogger_replacements = 0
    replacement_search_limit = 8
    replacement_searches = 0
    used_for_replacements = set(all_existing_asins)
    parent_for_replacements = {
        str(row.get("parent_asin") or row.get("asin") or "").upper()
        for row in stock_by_asin.values()
        if str(row.get("parent_asin") or row.get("asin") or "").upper()
    }
    explicit_unavailable = {
        "OUT_OF_STOCK", "OUTOFSTOCK", "UNAVAILABLE", "AVAILABLEDATE",
        "AVAILABLE_DATE", "LEADTIME", "PREORDER", "ITEM_NOT_FOUND",
    }
    if creators_enabled:
        for old_asin in sorted(blogger_asins):
            old_row = stock_by_asin.get(old_asin) or {}
            status = str(old_row.get("availability_type") or "UNKNOWN").upper()
            if status not in explicit_unavailable:
                continue
            query = product_names_by_asin.get(old_asin) or str(old_row.get("title") or "").strip()
            if not query or replacement_searches >= replacement_search_limit:
                continue
            replacement_searches += 1
            try:
                rows = _search_amazon_creators_api(query)
            except ProductResolutionError as exc:
                log.warning("Creators API replacement search failed for live ASIN %s: %s", old_asin, str(exc)[:180])
                continue
            rows = [row for row in rows if str(row.get("asin") or "").upper() != old_asin]
            candidate = _apply_candidate(
                {"display_name": query},
                rows,
                used_asins=(used_for_replacements - {old_asin}),
                used_parent_asins=(parent_for_replacements - {
                    str(old_row.get("parent_asin") or old_asin).upper()
                }),
            )
            if not candidate:
                continue
            replacement_asin = str(candidate.get("asin") or "").upper()
            replacement_parent = str(candidate.get("parent_asin") or replacement_asin).upper()
            old_row["replacement_asin"] = replacement_asin
            old_row["replacement_title"] = str(candidate.get("verified_product_title") or candidate.get("title") or "")
            stock_by_asin[old_asin] = old_row
            stock_by_asin[replacement_asin] = {
                "asin": replacement_asin,
                "title": str(candidate.get("verified_product_title") or ""),
                "parent_asin": replacement_parent,
                "availability_type": str(candidate.get("availability_type") or "UNKNOWN").upper(),
                "stock_checked_at": int(candidate.get("stock_checked_at") or time.time()),
                "stock_source": str(candidate.get("stock_source") or "creators_api").lower(),
            }
            used_for_replacements.add(replacement_asin)
            parent_for_replacements.add(replacement_parent)
            blogger_replacements += 1
            log.info("Verified replacement found for live Blogger ASIN %s -> %s", old_asin, replacement_asin)

    blogger_unavailable_unreplaced = sum(
        1 for asin in blogger_asins
        if str((stock_by_asin.get(asin) or {}).get("availability_type") or "").upper() in explicit_unavailable
        and not str((stock_by_asin.get(asin) or {}).get("replacement_asin") or "").strip()
    )

    used_asins = set(external_asins)
    used_parents = set()
    external_products = {
        asin: {
            "parent_asin": asin,
            "availability_type": "RESERVED_EXTERNAL",
            "stock_checked_at": 0,
            "stock_source": "published_blog",
        }
        for asin in external_asins
    }

    cache = _load_cache()
    updated_articles = 0
    replacements = 0
    unresolved_items = 0
    kept_existing = 0
    duplicate_or_oos = 0
    now = int(time.time())

    for meta_path in files:
        meta = metadata_by_path[meta_path]
        slug = str(meta.get("slug") or meta_path.stem)
        old_items = [dict(item) for item in (meta.get("items") or []) if isinstance(item, dict)]
        new_items = []
        old_urls = []

        for old_item in old_items:
            old_url = str(old_item.get("url") or aff.url_for(old_item) or "")
            old_urls.append(old_url)
            old_asin = str(old_item.get("asin") or "").strip().upper()
            official = stock_by_asin.get(old_asin) if old_asin else None
            name = str(old_item.get("display_name") or old_item.get("name") or "").strip()
            parent = str((official or {}).get("parent_asin") or old_item.get("parent_asin") or old_asin).strip().upper()

            candidate = None
            can_keep = (
                bool(official)
                and official.get("availability_type") in STOCK_ALLOWED
                and str(official.get("stock_source") or "").lower() in {"apify", "serpapi", "creators_api"}
                and title_matches(name, str(official.get("title") or ""))
                and old_asin not in used_asins
                and parent not in used_parents
            )
            if can_keep:
                candidate = dict(old_item)
                candidate.update({
                    "asin": old_asin,
                    "parent_asin": parent or old_asin,
                    "asin_verified": True,
                    "verified_product_title": official["title"],
                    "availability_type": official["availability_type"],
                    "stock_checked_at": official["stock_checked_at"],
                    "stock_source": str(official.get("stock_source") or "creators_api").lower(),
                })
                kept_existing += 1
            else:
                if old_asin:
                    duplicate_or_oos += 1
                query = str(old_item.get("search_term") or name).strip()
                rows = []
                if primary_search_enabled:
                    try:
                        rows = _search_amazon_with_provider(query, provider, api_token)
                    except ProductResolutionError as exc:
                        log.warning("%s replacement search failed | %s | %s", provider, query, exc)
                candidate = _apply_candidate(
                    old_item,
                    rows,
                    allow_missing_leading_brand=(provider == "serpapi"),
                    used_asins=used_asins,
                    used_parent_asins=used_parents,
                )
                if candidate is None and _provider_spending_enabled("serper") and _provider_api_key("serper"):
                    try:
                        serper_rows = _search_amazon_with_provider(query, "serper", _provider_api_key("serper"))
                        candidate = _apply_candidate(
                            old_item,
                            serper_rows,
                            used_asins=used_asins,
                            used_parent_asins=used_parents,
                        )
                    except ProductResolutionError as serper_exc:
                        log.warning("Serper discovery / Apify verification failed | %s | %s", query, serper_exc)
                if candidate is None and _provider_spending_enabled("apify") and _provider_api_key("apify"):
                    try:
                        fallback_rows = _search_amazon_with_provider(query, "apify", _provider_api_key("apify"))
                        candidate = _apply_candidate(
                            old_item,
                            fallback_rows,
                            used_asins=used_asins,
                            used_parent_asins=used_parents,
                        )
                    except ProductResolutionError as fallback_exc:
                        log.warning("Apify replacement fallback failed | %s | %s", query, fallback_exc)
                if candidate:
                    replacements += 1

            if candidate:
                asin = str(candidate["asin"]).upper()
                parent_asin = str(candidate.get("parent_asin") or asin).upper()
                candidate["url"] = aff.url_for(candidate)
                used_asins.add(asin)
                used_parents.add(parent_asin)
                cache[_normal_name(name)] = {
                    "asin": asin,
                    "parent_asin": parent_asin,
                    "title": candidate["verified_product_title"],
                    "availability_type": candidate["availability_type"],
                    "stock_checked_at": candidate["stock_checked_at"],
                    "stock_source": str(candidate.get("stock_source") or "apify").lower(),
                    "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
            else:
                unresolved_items += 1
                candidate = dict(old_item)
                if ASIN_RE.fullmatch(old_asin):
                    # No response is not evidence of an out-of-stock offer.
                    # Preserve the known ASIN but keep it blocked until a later
                    # scheduled run confirms live Amazon availability.
                    candidate["asin_verified"] = (
                        old_item.get("asin_verified") is True
                        or old_item.get("manual_verified") is True
                    )
                    candidate["verified_product_title"] = str(
                        old_item.get("verified_product_title") or name
                    )
                    candidate["availability_type"] = str(
                        (official or {}).get("availability_type") or "UNKNOWN"
                    ).upper()
                    candidate["stock_checked_at"] = int((official or {}).get("stock_checked_at") or 0)
                    candidate["stock_source"] = str(
                        (official or {}).get("stock_source") or "pending_audit"
                    ).lower()
                    candidate["parent_asin"] = parent or old_asin
                    candidate["url"] = aff.url_for(candidate) if candidate["asin_verified"] else ""
                    used_asins.add(old_asin)
                    if parent and ASIN_RE.fullmatch(parent):
                        used_parents.add(parent)
                else:
                    candidate["asin_verified"] = False
                    candidate["availability_type"] = "UNKNOWN"
                    candidate["stock_checked_at"] = 0
                    candidate["stock_source"] = "pending_audit"
                    candidate["url"] = ""
            new_items.append(candidate)

        all_valid = bool(new_items) and all(_trusted_item(item) for item in new_items)
        html_path = QUEUE_DIR / str(meta.get("html_file") or f"{slug}.html")
        if html_path.exists():
            body = html_path.read_text(encoding="utf-8")
            for index, (old_item, new_item, old_url) in enumerate(zip(old_items, new_items, old_urls)):
                body = refresh_product_ctas(
                    body, old_item, new_item, index, aff, multiple=(len(new_items) > 1)
                )
            html_path.write_text(body, encoding="utf-8")
            md_path = html_path.with_suffix(".md")
            if md_path.exists():
                markdown = md_path.read_text(encoding="utf-8")
                for old_url, new_item in zip(old_urls, new_items):
                    new_url = aff.url_for(new_item) if _trusted_item(new_item) else ""
                    if old_url and new_url:
                        markdown = markdown.replace(old_url, new_url)
                    elif old_url:
                        markdown = markdown.replace(f"]({old_url})", "]")
                md_path.write_text(markdown, encoding="utf-8")

        meta["items"] = new_items
        meta["product_links_verified"] = all_valid
        editorial_review = _editorial_review_required(meta)
        meta["editorial_review_required"] = editorial_review
        meta["product_review_required"] = not all_valid
        meta["review_required"] = editorial_review or not all_valid
        meta["products_audited_at"] = now
        meta["stock_check_max_age_seconds"] = STOCK_MAX_AGE_SECONDS
        meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        updated_articles += 1

    audit_report = {
        "checked_at": now,
        "stock_check_max_age_seconds": STOCK_MAX_AGE_SECONDS,
        "articles_checked": updated_articles,
        "unique_queue_asins_requested": len(all_existing_asins),
        "asin_checks_returned": len(stock_by_asin),
        "stock_sources_used": sorted({
            str(row.get("stock_source") or "")
            for row in stock_by_asin.values()
            if row.get("stock_source")
        }),
        "queue_duplicate_articles_removed": len(duplicate_queue_slugs),
        "removed_duplicate_slugs": duplicate_queue_slugs,
        "blogger_titles_reserved": len(blogger_titles),
        "blogger_links_audited": len(blogger_asins),
        "blogger_replacements_found": blogger_replacements,
        "blogger_unavailable_without_replacement": blogger_unavailable_unreplaced,
        "external_products": external_products,
        "external_asins": sorted(external_asins),
        "stock_by_asin": {
            asin: {
                "title": row.get("title", ""),
                "parent_asin": row.get("parent_asin") or asin,
                "availability_type": row.get("availability_type", "UNKNOWN"),
                "stock_checked_at": int(row.get("stock_checked_at") or now),
                "stock_source": str(row.get("stock_source") or "apify"),
                "stock_error_code": str(row.get("stock_error_code") or ""),
                "replacement_asin": str(row.get("replacement_asin") or ""),
                "replacement_title": str(row.get("replacement_title") or ""),
            }
            for asin, row in stock_by_asin.items()
        },
        "unique_queue_asins": len(used_asins - set(external_asins)),
        "unresolved_items": unresolved_items,
        "replacements": replacements,
        "kept_existing_in_stock": kept_existing,
        "duplicate_or_out_of_stock_encountered": duplicate_or_oos,
    }
    (QUEUE_DIR / "product-audit.json").write_text(
        json.dumps(audit_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    rebuild_index(cfg)
    _save_cache(cache)
    from util import save_state
    save_state(state)
    log.info(
        "Amazon product audit complete: articles=%d kept=%d replaced=%d unresolved=%d queue_duplicates_removed=%d",
        updated_articles, kept_existing, replacements, unresolved_items, len(duplicate_queue_slugs),
    )
    return audit_report


def backfill_queue() -> dict:
    """Compatibility entry point for the existing backfill workflow."""
    return audit_queue_products()
