"""CC0 no-attribution hero images from StockCake.

The original StockCake preview URL is embedded directly in article HTML.
No image bytes are downloaded, stored or uploaded by the pipeline.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from util import ROOT, log

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
PALETTES = [
    ("#0f2027", "#2c5364"),
    ("#232526", "#414345"),
    ("#1f4037", "#99f2c8"),
    ("#3a1c71", "#d76d77"),
    ("#141e30", "#243b55"),
    ("#0b486b", "#f56217"),
    ("#2b5876", "#4e4376"),
    ("#134e5e", "#71b280"),
]
ACCEPTED_LICENSE_RE = re.compile(
    r"^(?:CC0(?:\s+.*)?|CC0-1\.0)$",
    re.IGNORECASE,
)


def _cache_path(cfg: dict):
    rel = cfg.get("cache_file", ".cache/images.json")
    return ROOT / rel


def _load_cache(cfg: dict) -> dict:
    path = _cache_path(cfg)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _save_cache(cfg: dict, cache: dict) -> None:
    path = _cache_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _meta_value(metadata: dict, key: str) -> str:
    value = (metadata.get(key) or {}).get("value", "")
    value = re.sub(r"<[^>]+>", " ", str(value))
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def is_commercial_license_allowed(license_name: str) -> bool:
    """Accept only StockCake CC0-1.0, which permits commercial use without attribution."""
    value = re.sub(r"\s+", " ", html.unescape(str(license_name or ""))).strip()
    return bool(ACCEPTED_LICENSE_RE.fullmatch(value))


class StockCakeError(RuntimeError):
    pass


class StockCakeMCP:
    """Small read-only Streamable HTTP MCP client for StockCake browse tools."""

    endpoint = "https://stockcake.com/api/mcp"

    def __init__(self) -> None:
        self.session_id = ""
        self.protocol_version = "2025-03-26"
        self._last_request_at = 0.0
        response = self._post({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": self.protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "honest-trove-image-pipeline", "version": "1.0.0"},
            },
        }, initialized=False)
        if response.get("error"):
            raise StockCakeError(f"StockCake initialize failed: {response['error']}")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, initialized=True)

    def _post(self, payload: dict, *, initialized: bool = True) -> dict:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "User-Agent": "HonestTrove/1.0 (https://www.honesttrove.com; CC0 editorial images)",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if initialized:
            headers["Mcp-Protocol-Version"] = self.protocol_version
        # Stay below the observed 60 requests/minute server-side cap.
        # Each article uses initialize + notification + search + get_image.
        now = time.monotonic()
        if self._last_request_at:
            delay = 1.3 - (now - self._last_request_at)
            if delay > 0:
                time.sleep(delay)
        self._last_request_at = time.monotonic()

        request = urlrequest.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlrequest.urlopen(request, timeout=45) as response:
                status = int(response.getcode())
                content_type = str(response.headers.get("Content-Type", "")).lower()
                new_session = str(response.headers.get("Mcp-Session-Id", "") or "")
                body = response.read()
        except urlerror.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise StockCakeError(f"StockCake HTTP {exc.code}: {detail}") from exc
        except (urlerror.URLError, TimeoutError) as exc:
            raise StockCakeError(f"StockCake connection failed: {exc}") from exc

        if new_session:
            self.session_id = new_session
        if status not in (200, 202, 204):
            raise StockCakeError(f"StockCake HTTP {status}: {body[:500]!r}")
        if not body:
            return {}
        text = body.decode("utf-8", errors="replace")
        if "text/event-stream" in content_type or text.startswith("data:"):
            events = [
                line[5:].strip()
                for line in text.splitlines()
                if line.startswith("data:")
            ]
            for raw in reversed(events):
                if raw and raw != "[DONE]":
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        continue
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise StockCakeError(f"StockCake returned invalid JSON: {text[:400]}") from exc

    def call(self, name: str, arguments: dict) -> dict:
        response = self._post({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        if response.get("error"):
            raise StockCakeError(f"StockCake tool {name} failed: {response['error']}")
        result = response.get("result") or {}
        if result.get("isError"):
            raise StockCakeError(
                f"StockCake tool {name} failed: {json.dumps(result)[:600]}"
            )
        return result


def _tool_payload(result: dict) -> dict:
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    for block in result.get("content", []):
        raw = str(block.get("text") or "").strip()
        if not raw:
            continue
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            first, last = raw.find("{"), raw.rfind("}")
            if first >= 0 and last > first:
                try:
                    return json.loads(raw[first:last + 1])
                except json.JSONDecodeError:
                    pass
    return result


def _short_image_query(keyword: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", str(keyword or "").lower())
    stop = {
        "the", "for", "with", "and", "from", "this", "that", "what", "which",
        "your", "its", "how", "review", "reviews", "guide", "buying", "buyer",
        "best", "vs", "comparison", "worth", "honest", "trove", "product",
    }
    clean = [word for word in words if word not in stop and len(word) > 2]
    return " ".join(clean[:5]) or "home lifestyle"


def _search_stockcake(keyword: str) -> dict | None:
    query = _short_image_query(keyword)
    client = StockCakeMCP()
    search_result = client.call("search_images", {
        "query": query,
        "context": f"Find one relevant CC0 public-domain AI hero image for an Honest Trove article about {keyword}.",
        "llm_model": "GPT-6",
        "locale": "en",
        "limit": 6,
    })
    search_data = _tool_payload(search_result)
    results = search_data.get("results") or []
    if not results:
        raise StockCakeError(f"No StockCake search results for '{query}'")
    selected = results[0] or {}
    if selected.get("id") is None:
        raise StockCakeError(f"StockCake search result has no image id for '{query}'")

    details_args = {
        "id": selected["id"],
        "context": "Verify one CC0 public-domain, commercial-use, no-attribution image for an Honest Trove article.",
        "llm_model": "GPT-6",
        "locale": "en",
        "include_preview": False,
    }
    conversation_id = str(search_data.get("conversation_id") or "").strip()
    if conversation_id:
        details_args["conversation_id"] = conversation_id
    detail_result = client.call("get_image", details_args)
    detail = _tool_payload(detail_result)
    license_info = detail.get("license") or detail.get("license_info") or {}
    if isinstance(license_info, str):
        try:
            license_info = json.loads(license_info)
        except json.JSONDecodeError:
            license_info = {"license": license_info}
    if not (
        str(license_info.get("license") or license_info.get("code") or "") == "CC0-1.0"
        and license_info.get("public_domain") is True
        and license_info.get("commercial_use") is True
        and license_info.get("attribution_required") is False
    ):
        raise StockCakeError(
            "Selected image failed CC0/no-attribution checks: "
            + json.dumps(license_info, ensure_ascii=False)[:400]
        )
    image_url = str(detail.get("preview_url") or selected.get("preview_url") or "").strip()
    if not image_url.startswith("https://images.stockcake.com/"):
        raise StockCakeError(
            "StockCake did not return a direct images.stockcake.com preview URL"
        )
    dimensions = detail.get("dimensions") or selected.get("dimensions") or {}
    title = str(
        detail.get("description") or detail.get("title") or selected.get("title") or keyword
    )
    return {
        "provider": "stockcake",
        "url": image_url,
        "alt": title[:220],
        "license": "CC0-1.0",
        "stockcake_id": str(detail.get("id") or selected.get("id")),
        "width": int(dimensions.get("width") or detail.get("width") or selected.get("width") or 1024),
        "height": int(dimensions.get("height") or detail.get("height") or selected.get("height") or 1024),
        "title": title[:220],
    }


# ------------------------------------------------------------------- svg ----
def svg_card(title: str, subtitle: str = "Honest Trove Buying Guide") -> str:
    """Original SVG artwork: created locally and not copied from a third party."""
    seed = int(hashlib.md5(title.encode()).hexdigest()[:8], 16)
    c1, c2 = PALETTES[seed % len(PALETTES)]
    words = re.findall(r"[A-Za-z0-9']+", title)[:7]
    lines, cur = [], ""
    for word in words:
        if len(cur) + len(word) + 1 > 30:
            lines.append(cur.strip())
            cur = word
        else:
            cur += " " + word
    if cur.strip():
        lines.append(cur.strip())
    lines = lines[:3] or ["Review"]

    tspans = "".join(
        f'<tspan x="600" dy="{0 if i == 0 else 62}">{_esc(line.title())}</tspan>'
        for i, line in enumerate(lines)
    )
    y_start = 300 - (len(lines) - 1) * 31
    circles = "".join(
        f'<circle cx="{(seed >> (i * 3)) % 1100 + 50}" cy="{(seed >> (i * 5)) % 500 + 60}" '
        f'r="{40 + (seed >> i) % 90}" fill="#ffffff" opacity="0.05"/>'
        for i in range(5)
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" width="1200" height="630" role="img" aria-label="{_esc(title)}">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/></linearGradient></defs>
<rect width="1200" height="630" fill="url(#g)"/>{circles}
<rect x="60" y="520" width="90" height="6" rx="3" fill="#ffffff" opacity="0.85"/>
<text x="600" y="{y_start}" text-anchor="middle" font-family="Georgia, 'Times New Roman', serif"
      font-size="54" font-weight="700" fill="#ffffff">{tspans}</text>
<text x="600" y="560" text-anchor="middle" font-family="Helvetica, Arial, sans-serif"
      font-size="24" letter-spacing="4" fill="#ffffff" opacity="0.8">{_esc(subtitle.upper())}</text>
</svg>'''


def _esc(value: str) -> str:
    return html.escape(str(value or ""), quote=True)


def _hero_from_stockcake(record: dict, title: str) -> str:
    """Render a direct StockCake CC0 image, without a link or attribution."""
    image_url = str(record.get("url") or "").strip()
    if not image_url.startswith("https://images.stockcake.com/"):
        raise StockCakeError("Refusing a non-StockCake direct image URL")
    if str(record.get("license") or "") != "CC0-1.0":
        raise StockCakeError("Refusing an image without CC0-1.0 metadata")
    image_id = _esc(record.get("stockcake_id") or "")
    width = int(record.get("width") or 1024)
    height = int(record.get("height") or 1024)
    return (
        '<figure class="hero hero-stockcake" data-image-rights="StockCake CC0" '
        f'data-image-license="CC0-1.0" data-stockcake-id="{image_id}">'
        f'<img src="{_esc(image_url)}" alt="{_esc(record.get("alt") or title)}" '
        f'loading="lazy" width="{width}" height="{height}" '
        'style="display:block;max-width:100%;height:auto;border-radius:14px;"/>'
        '<figcaption>Illustrative image; this is not a photograph of the reviewed product.</figcaption>'
        '</figure>'
    )


# ---------------------------------------------------------------- public ----
def hero_html(keyword: str, title: str, cfg: dict, niche: str = "") -> str:
    """Return one StockCake CC0 hero; fail rather than insert an SVG or unverified image."""
    cache = _load_cache(cfg)
    key = re.sub(r"\s+", " ", str(keyword or "").lower()).strip()
    record = cache.get(key) or {}
    if (
        record.get("provider") != "stockcake"
        or record.get("license") != "CC0-1.0"
        or not str(record.get("url") or "").startswith("https://images.stockcake.com/")
    ):
        try:
            record = _search_stockcake(keyword or title)
        except StockCakeError:
            if not niche or str(niche).strip().lower() == str(keyword or title).strip().lower():
                raise
            record = _search_stockcake(niche)
        if not record:
            raise StockCakeError(f"No verified StockCake CC0 hero found for: {title}")
        cache[key] = record
        _save_cache(cfg, cache)
    return _hero_from_stockcake(record, title)


def social_preview_url(keyword: str, title: str, cfg: dict) -> str:
    """Best-effort Open Graph image URL (Commons if cached, else empty)."""
    cache = _load_cache(cfg)
    key = re.sub(r"\s+", " ", str(keyword or "").lower()).strip()
    rec = cache.get(key, {})
    return rec.get("url", "") if rec.get("provider") == "stockcake" and rec.get("license") == "CC0-1.0" else ""
