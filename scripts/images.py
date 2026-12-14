"""Rights-checked, no-attribution article hero images.

Only CC0 and Public Domain files are accepted from Wikimedia Commons. Images
are embedded from their original Wikimedia URLs (hotlinked); nothing is
downloaded, re-uploaded, or linked to from the article. If no suitable file is
found, use original locally generated SVG artwork.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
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
    r"^(?:CC0(?:\s+.*)?|Public\s+domain(?:\s+.*)?|"
    r"Public\s+domain\s+mark(?:\s+.*)?|PDM(?:\s+.*)?|"
    r"PD-[A-Z0-9-]+(?:\s+.*)?)$",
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
    """Allow only CC0 and Public Domain files that require no attribution."""
    value = re.sub(r"\s+", " ", html.unescape(str(license_name or ""))).strip()
    if not value or re.search(r"\b(?:NC|NON.?COMMERCIAL|ND|NO.?DERIVATIVES)\b", value, re.I):
        return False
    return bool(ACCEPTED_LICENSE_RE.fullmatch(value))


def _search_commons(keyword: str) -> dict | None:
    query = re.sub(r"\s+", " ", str(keyword or "")).strip()
    if not query:
        return None
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": "6",
        "gsrlimit": "12",
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": "1200",
        "format": "json",
    }
    req = urlrequest.Request(
        f"{COMMONS_API}?{urlparse.urlencode(params)}",
        headers={
            "Accept": "application/json",
            "User-Agent": "HonestTrove/1.0 (https://www.honesttrove.com; editorial images)",
        },
    )
    try:
        with urlrequest.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urlerror.HTTPError, urlerror.URLError, TimeoutError, json.JSONDecodeError) as exc:
        log.warning("Wikimedia Commons lookup failed for '%s': %s", query, str(exc)[:160])
        return None

    pages = (data.get("query") or {}).get("pages") or {}
    if isinstance(pages, list):
        candidates = pages
    elif isinstance(pages, dict):
        candidates = list(pages.values())
    else:
        candidates = []

    for page in candidates:
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime") or "").lower()
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
        if mime not in {"image/jpeg", "image/png", "image/webp"} or min(width, height) < 400:
            continue
        metadata = info.get("extmetadata") or {}
        license_name = _meta_value(metadata, "LicenseShortName")
        license_url = _meta_value(metadata, "LicenseUrl")
        if not is_commercial_license_allowed(license_name):
            continue
        image_url = str(info.get("thumburl") or info.get("url") or "").strip()
        page_url = str(info.get("descriptionurl") or "").strip()
        if not image_url.startswith("https://upload.wikimedia.org/") or not page_url.startswith(
            "https://commons.wikimedia.org/wiki/"
        ):
            continue
        artist = _meta_value(metadata, "Artist") or _meta_value(metadata, "Credit") or "Unknown author"
        description = _meta_value(metadata, "ImageDescription") or str(page.get("title") or query)
        description = re.sub(r"\s+", " ", description).strip()[:220]
        return {
            "provider": "wikimedia_commons",
            "url": image_url,
            "alt": description or query,
            "artist": artist[:180],
            "license": license_name,
            "license_url": license_url,
            "source_url": page_url,
            "file_title": str(page.get("title") or ""),
            "mime": mime,
            "width": width,
            "height": height,
        }
    return None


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


def _hero_from_commons(record: dict, title: str, attribution: bool = False) -> str:
    """Embed a CC0/Public Domain image directly; never render a credit or image link."""
    return (
        '<figure class="hero hero-licensed" data-image-rights="Wikimedia Commons" '
        f'data-image-license="{_esc(record.get("license") or "")}">'
        f'<img src="{_esc(record["url"])}" alt="{_esc(record.get("alt") or title)}" '
        'loading="lazy" width="1200" height="800" style="max-width:100%;height:auto;border-radius:14px;"/>'
        '</figure>'
    )


# ---------------------------------------------------------------- public ----
def hero_html(keyword: str, title: str, cfg: dict, niche: str = "") -> str:
    """Return a no-attribution CC0/Public Domain hero or original SVG fallback."""
    cache = _load_cache(cfg)
    key = re.sub(r"\s+", " ", str(keyword or "").lower()).strip()
    record = cache.get(key) or {}

    # Revalidate old Unsplash/unknown cache entries instead of trusting their origin.
    if record.get("provider") != "wikimedia_commons" or not record.get("license") or not is_commercial_license_allowed(record.get("license", "")):
        record = _search_commons(keyword) or (_search_commons(niche) if niche else None) or {}

    if record.get("provider") == "wikimedia_commons" and record.get("url"):
        cache[key] = record
        _save_cache(cfg, cache)
        return _hero_from_commons(record, title, attribution=False)

    # Original artwork is a rights-safe fallback if Commons has no verifiable match.
    svg = svg_card(title)
    return (
        '<figure class="hero hero-svg" data-image-rights="Original Honest Trove artwork" '
        'data-image-license="Original artwork">'
        f'{svg}</figure>'
    )


def social_preview_url(keyword: str, title: str, cfg: dict) -> str:
    """Best-effort Open Graph image URL (Commons if cached, else empty)."""
    cache = _load_cache(cfg)
    key = re.sub(r"\s+", " ", str(keyword or "").lower()).strip()
    rec = cache.get(key, {})
    return rec.get("url", "") if rec.get("provider") == "wikimedia_commons" else ""
