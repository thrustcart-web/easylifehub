#!/usr/bin/env python3
"""Add a rights-checked hero image to every unpublished queued article."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT / "scripts"))

from daily_product_link_review import load_published_feed  # noqa: E402
from images import hero_html  # noqa: E402
from render import rebuild_index  # noqa: E402
from util import QUEUE_DIR, load_config, log, setup_logging  # noqa: E402


def _published_slugs() -> set[str]:
    posts = load_published_feed()
    slugs = set()
    for post in posts:
        path = urlsplit(str(post.get("url") or "")).path
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".html"):
            slugs.add(name[:-5])
    return slugs


def _has_permitted_hero(fragment: str) -> bool:
    value = str(fragment or "")
    for match in re.finditer(r"<figure\b([^>]*)>([\s\S]*?)</figure\s*>", value, re.I):
        attrs, inner = match.group(1) or "", match.group(2) or ""
        rights = re.search(r'data-image-rights=["\']([^"\']+)["\']', attrs, re.I)
        license_match = re.search(r'data-image-license=["\']([^"\']+)["\']', attrs, re.I)
        rights_value = rights.group(1).strip() if rights else ""
        license_value = license_match.group(1).strip() if license_match else ""
        has_links_or_credit = bool(re.search(r"<a\b|data-image-attribution|img-credit", inner, re.I))
        if rights_value == "Wikimedia Commons" and re.fullmatch(
            r"(?:CC0(?:\s+.*)?|Public\s+domain(?:\s+.*)?|Public\s+domain\s+mark(?:\s+.*)?|PDM(?:\s+.*)?|PD-[A-Z0-9-]+(?:\s+.*)?)",
            license_value, re.I,
        ):
            images = re.findall(r"<img\b[^>]*>", inner, re.I)
            if images and not has_links_or_credit and all(
                re.search(r'src=["\']https://upload\.wikimedia\.org/', tag, re.I)
                for tag in images
            ):
                return True
        if (rights_value == "Original Honest Trove artwork"
                and license_value == "Original artwork"
                and "<svg" in inner.lower()
                and not has_links_or_credit):
            return True
    return False


def _remove_legacy_hero_figures(fragment: str) -> str:
    """Remove old hero figures (including CC BY/attributed/Unsplash) before replacement."""
    def remove(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        class_match = re.search(r"""\bclass\s*=\s*["']([^"']*)["']""", attrs, re.I)
        classes = set((class_match.group(1) if class_match else "").split())
        if "hero" in classes or re.search(r"\bdata-image-rights\s*=|\bdata-image-license\s*=", attrs, re.I):
            return ""
        return match.group(0)
    return re.sub(r"<figure\b([^>]*)>[\s\S]*?</figure\s*>", remove, str(fragment or ""), flags=re.I)


def _anchor_records(fragment: str, exclude_image_credits: bool = False) -> list[str]:
    result = []
    for match in re.finditer(r"<a\b([^>]*)>", fragment or "", re.I | re.S):
        attrs = match.group(1) or ""
        if exclude_image_credits and re.search(
            r'data-image-attribution=["\']1["\']', attrs, re.I
        ):
            continue
        href = re.search(
            r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
            attrs, re.I | re.S,
        )
        if href:
            result.append(next((part for part in href.groups() if part is not None), ""))
    return result


def _insert_after_intro(fragment: str, hero: str) -> str:
    value = str(fragment or "")
    ends = list(re.finditer(r"</p\s*>", value, re.I))
    if len(ends) >= 3:
        pos = ends[2].end()
    elif ends:
        pos = ends[-1].end()
    else:
        heading = re.search(r"<h[1-6]\b", value, re.I)
        pos = heading.start() if heading else len(value)
    return value[:pos] + "\n" + hero + "\n" + value[pos:]


def _metadata_from_hero(hero: str) -> dict:
    rights = re.search(r'data-image-rights=["\']([^"\']+)["\']', hero, re.I)
    license_match = re.search(r'data-image-license=["\']([^"\']+)["\']', hero, re.I)
    return {
        "rights": rights.group(1) if rights else "Original Honest Trove artwork",
        "license": license_match.group(1) if license_match else "Original artwork",
    }


def run() -> dict:
    setup_logging()
    cfg = load_config()
    published = _published_slugs()
    changed = 0
    skipped_published = 0
    already_has_image = 0
    failed = 0

    meta_paths = [
        path for path in sorted(QUEUE_DIR.glob("*.json"))
        if path.name not in {"index.json", "product-audit.json"}
    ]
    for index, meta_path in enumerate(meta_paths, start=1):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                continue
            slug = str(meta.get("slug") or meta_path.stem)
            if slug in published:
                skipped_published += 1
                continue
            html_path = QUEUE_DIR / str(meta.get("html_file") or f"{slug}.html")
            if not html_path.is_file():
                failed += 1
                log.warning("IMAGE BACKFILL FAILED: HTML missing for %s", slug)
                continue
            original = html_path.read_text(encoding="utf-8")
            if _has_permitted_hero(original):
                already_has_image += 1
                continue

            title = str(meta.get("title") or slug.replace("-", " "))
            keyword = str(meta.get("keyword") or title)
            niche = str(meta.get("niche") or "")
            cleaned = _remove_legacy_hero_figures(original)
            hero = hero_html(keyword, title, cfg.get("images", {}), niche)
            updated = _insert_after_intro(cleaned, hero)

            original_links = _anchor_records(original, exclude_image_credits=True)
            updated_links = _anchor_records(updated, exclude_image_credits=True)
            if original_links != updated_links:
                raise ValueError("existing article anchors changed during image insertion")
            if updated == original:
                already_has_image += 1
                continue

            image_meta = _metadata_from_hero(hero)
            meta["hero_image"] = {
                **image_meta,
                "added_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            html_path.write_text(updated, encoding="utf-8")
            meta_path.write_text(
                json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            changed += 1
            log.info(
                "LICENSED QUEUE IMAGE ADDED: %s | rights=%s | license=%s",
                title, image_meta["rights"], image_meta["license"],
            )
            time.sleep(0.2)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            log.warning(
                "[%d/%d] queue image backfill failed for %s: %s",
                index, len(meta_paths), meta_path.name,
                f"{type(exc).__name__}: {str(exc)[:220]}",
            )

    rebuild_index(cfg)
    summary = {
        "queue_articles": len(meta_paths),
        "images_added": changed,
        "already_had_permitted_image": already_has_image,
        "published_skipped": skipped_published,
        "failed": failed,
    }
    log.info("QUEUE IMAGE BACKFILL COMPLETE: %s", json.dumps(summary))
    return summary


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
