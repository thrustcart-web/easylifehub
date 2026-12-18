"""Renders an article dict into final Blogger-ready HTML (+ markdown archive).

Blogger strips external stylesheets and most classes survive but CSS files do
not, so every post carries a compact scoped <style> block. Schema.org JSON-LD
is injected inside the post body - Google reads it fine from there.

Outputs per article (all written to content/queue/):
  <slug>.json   structured data  (consumed by the Apps Script publisher)
  <slug>.html   final post body  (fetched over raw.githubusercontent.com)
  <slug>.md     human-readable archive
"""
from __future__ import annotations

import json
import re
import time
from html import unescape, escape as html_escape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from affiliate import Affiliate, inline_affiliate_links
from review_framework import FRAMEWORK_VERSION, research_source_manifest
from util import QUEUE_DIR, log, slugify, word_count


POST_CSS = """
<style>
.post-body{--ink:#1c1f23;--mut:#5b6472;--line:#e6e8ec;--acc:#146c43;--warn:#b42318;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);line-height:1.72;font-size:17px}
.post-body h2{font-size:1.5rem;line-height:1.28;margin:2.1rem 0 .7rem;font-weight:800;letter-spacing:-.015em}
.post-body h3{font-size:1.15rem;margin:1.6rem 0 .5rem;font-weight:700}
.post-body p{margin:0 0 1.05rem}
.post-body ul{margin:0 0 1.15rem;padding-left:1.25rem}
.post-body li{margin-bottom:.5rem}
.post-body a{color:#0b5cad}
.post-body strong{font-weight:700}
.hero{margin:0 0 1.4rem}
.hero img{display:block;width:100%;height:auto;border-radius:14px}
.hero-svg svg{display:block;width:100%;height:auto;border-radius:14px}
.hero figcaption{font-size:.78rem;color:var(--mut);margin-top:.5rem}
.img-credit{font-size:.72rem;color:var(--mut);margin-top:.4rem;text-align:right}
.decision-summary{border:1px solid #cfe5d8;border-left:5px solid #2e8b27;border-radius:12px;background:#f5fbf7;padding:1rem 1.15rem;margin:1.2rem 0 1.5rem}
.ds-label{font-size:.75rem;letter-spacing:.08em;text-transform:uppercase;color:#236b39;font-weight:800;margin-bottom:.4rem}
.decision-summary p{font-size:1.05rem;font-weight:600;margin:0}
.buyer-checklist{border:1px solid var(--line);border-radius:12px;padding:1rem 1.1rem;margin:1.3rem 0;background:#fbfcfd}
.buyer-checklist h2{font-size:1.1rem;margin:0 0 .6rem}
.buyer-checklist ul{margin:0;padding-left:1.2rem}
.research-sources{border-top:1px solid var(--line);margin:1.8rem 0 1.2rem;padding-top:1rem;font-size:.92rem}
.research-sources h2{font-size:1.15rem;margin:0 0 .5rem}
.research-sources ol{padding-left:1.25rem}
.research-sources li{margin:.5rem 0}
.source-number{font-weight:800;color:#236b39}
.source-domain{color:var(--mut);font-size:.84rem}
.toc{background:#f6f8fa;border:1px solid var(--line);border-radius:12px;padding:.9rem 1.1rem;margin:0 0 1.6rem}
.toc-title{font-size:.74rem;letter-spacing:.09em;text-transform:uppercase;color:var(--mut);font-weight:700;margin-bottom:.45rem}
.toc ol{margin:0;padding-left:1.15rem}
.toc li{margin-bottom:.25rem;font-size:.95rem}
.keybox{border-left:4px solid var(--acc);background:#f2fbf6;padding:.85rem 1rem;border-radius:0 10px 10px 0;margin:0 0 1.5rem}
.keybox .kb-title{font-weight:800;font-size:.8rem;letter-spacing:.06em;text-transform:uppercase;color:var(--acc);margin-bottom:.3rem}
.spec-table{width:100%;border-collapse:collapse;font-size:.94rem;margin:0 0 1.5rem}
.spec-table caption{text-align:left;font-weight:700;padding-bottom:.45rem;color:var(--mut);font-size:.8rem;letter-spacing:.06em;text-transform:uppercase}
.spec-table th,.spec-table td{border:1px solid var(--line);padding:.55rem .7rem;text-align:left;vertical-align:top}
.spec-table thead th{background:#f6f8fa;font-weight:700}
.spec-table tbody th{background:#fafbfc;font-weight:600;width:32%}
.table-wrap{overflow-x:auto;margin-bottom:1.5rem}
.pc-grid{display:flex;flex-wrap:wrap;gap:.9rem;margin:0 0 1.6rem}
.pc-col{flex:1 1 240px;border:1px solid var(--line);border-radius:12px;padding:.85rem 1rem}
.pc-col.pros{background:#f2fbf6;border-color:#c8ecd8}
.pc-col.cons{background:#fff6f5;border-color:#f6d7d3}
.pc-title{font-weight:800;font-size:.82rem;letter-spacing:.07em;text-transform:uppercase;margin-bottom:.5rem}
.pc-col.pros .pc-title{color:var(--acc)}
.pc-col.cons .pc-title{color:var(--warn)}
.pc-col ul{margin:0;padding-left:1.05rem;font-size:.95rem}
.product-box{border:1px solid var(--line);border-left:4px solid #ff9900;border-radius:12px;padding:.9rem 1.05rem;margin:0 0 1.5rem;background:#fffdf8}
.pb-head{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-bottom:.6rem}
.pb-name{font-weight:800;font-size:1.02rem}
.pb-badge{font-size:.74rem;background:#fff3e0;color:#8a5200;border-radius:999px;padding:.15rem .6rem;font-weight:700}
.cta-wrap{margin:1.1rem 0 1.6rem}
.cta-btn{display:inline-flex;align-items:center;gap:.5rem;background:#ff9900;color:#111!important;text-decoration:none;font-weight:800;padding:.72rem 1.25rem;border-radius:10px;font-size:1rem}
.cta-btn:hover{background:#e88b00}
.cta-arrow{font-size:1.05rem}
.cta-note{display:block;color:var(--mut);font-size:.78rem;margin-top:.4rem}
.faq{margin:0 0 1.6rem}
.faq details{border:1px solid var(--line);border-radius:10px;padding:.6rem .9rem;margin-bottom:.55rem;background:#fcfcfd}
.faq summary{font-weight:700;cursor:pointer;font-size:1rem}
.faq details p{margin:.6rem 0 0;font-size:.96rem;color:#333}
.verdict{background:#101418;color:#eef1f4;border-radius:14px;padding:1.1rem 1.2rem;margin:0 0 1.6rem}
.verdict h2{color:#fff;margin-top:0}
.verdict p{color:#dfe4e9}
.disclosure{background:#f6f8fa;border:1px dashed #c9ced6;border-radius:10px;padding:.7rem .9rem;font-size:.85rem;color:#4a525e;margin:0 0 1.6rem}
.foot-note{font-size:.78rem;color:var(--mut);border-top:1px solid var(--line);padding-top:.8rem;margin-top:1.6rem}
@media(max-width:600px){.post-body{font-size:16px}.post-body h2{font-size:1.3rem}}
</style>
"""



def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _anchor(heading: str, idx: int) -> str:
    return f"sec-{idx}-{slugify(heading, 40)}"


def _keep_amazon_links_only(html: str, expected_tag: str = "", allowed_source_urls: set[str] | None = None) -> str:
    """Allow renderer-owned Amazon CTAs, exact cited sources and licensed image credits."""
    anchor_re = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.IGNORECASE | re.DOTALL)
    href_re = re.compile(
        r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
        re.IGNORECASE | re.DOTALL,
    )

    def replace_anchor(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        inner = match.group(2) or ""
        href_match = href_re.search(attrs)
        if re.search(r"""\bdata-image-attribution\s*=\s*["']1["']""", attrs, re.I) and href_match:
            attribution_href = unescape(next((part for part in href_match.groups() if part is not None), "")).strip()
            try:
                attribution_host = (urlsplit(attribution_href).hostname or "").lower()
            except ValueError:
                attribution_host = ""
            if attribution_host in {"commons.wikimedia.org", "creativecommons.org"}:
                return match.group(0)
            return inner

        is_source = re.search(r"""\bdata-ht-source\s*=\s*["']1["']""", attrs, re.I)
        if is_source and href_match:
            source_href = unescape(next((part for part in href_match.groups() if part is not None), "")).strip()
            if source_href in (allowed_source_urls or set()):
                return match.group(0)
            return inner

        class_match = re.search(r"""\bclass\s*=\s*["']([^"']*)["']""", attrs, re.I)
        owner_match = re.search(r"""\bdata-owner\s*=\s*["']renderer["']""", attrs, re.I)
        classes = set((class_match.group(1) if class_match else "").split())
        if "amazon-cta" not in classes or not owner_match or not href_match:
            return inner
        href = unescape(next((part for part in href_match.groups() if part is not None), "")).strip()
        try:
            parsed = urlsplit(href)
            host = (parsed.hostname or "").lower()
        except ValueError:
            return inner
        valid_host = host == "amazon.com" or host.endswith(".amazon.com")
        valid_path = bool(re.fullmatch(r"/dp/[A-Z0-9]{10}/?", parsed.path, re.I))
        tags = parse_qs(parsed.query).get("tag", [])
        if not (valid_host and valid_path and expected_tag and expected_tag in tags):
            return inner
        return match.group(0)

    return anchor_re.sub(replace_anchor, str(html or ""))

def _amazon_anchor(url: str, label: str, expected_tag: str, asin: str = "") -> str:
    """Build the renderer-owned green Amazon CTA anchor after stock is confirmed."""
    try:
        parsed = urlsplit(unescape(str(url or "")))
        host = (parsed.hostname or "").lower()
    except ValueError:
        return ""
    valid_host = host == "amazon.com" or host.endswith(".amazon.com")
    valid_path = bool(re.fullmatch(r"/dp/[A-Z0-9]{10}/?", parsed.path, re.I))
    tags = parse_qs(parsed.query).get("tag", [])
    if not (valid_host and valid_path and expected_tag and expected_tag in tags):
        return ""
    product_asin = str(asin or parsed.path.split("/")[-1]).upper()
    safe_url = html_escape(str(url), quote=True)
    safe_label = html_escape(str(label), quote=True)
    return (
        f'<a class="amazon-cta" data-owner="renderer" data-product-asin="{html_escape(product_asin, quote=True)}" '
        f'href="{safe_url}" target="_blank" rel="nofollow sponsored noopener" '
        'style="display:inline-block;background-color:#2e8b27;color:#ffffff;'
        'padding:14px 32px;font-size:16px;font-weight:bold;text-decoration:none;'
        'border-radius:6px;">'
        f'{safe_label}</a>'
    )


def _amazon_button(url: str, label: str = "View on Amazon", expected_tag: str = "", asin: str = "") -> str:
    """Build a green, renderer-owned CTA wrapper for one Amazon product."""
    anchor = _amazon_anchor(url, label, expected_tag, asin)
    if not anchor:
        return ""
    return '<div class="amazon-cta-wrap" style="text-align:center;margin:28px 0;">' + anchor + "</div>"


def _pending_amazon_button(index: int, name: str) -> str:
    """Non-clickable placeholder retained in queue until a daily lookup finds an ASIN."""
    safe_name = html_escape(str(name or "product"), quote=True)
    return (
        f'<div class="amazon-cta-wrap amazon-cta-pending-wrap" data-pending-product-index="{int(index)}" '
        'style="text-align:center;margin:28px 0;">'
        f'<span class="amazon-cta-pending" data-owner="renderer" '
        'style="display:inline-block;background-color:#eef2f6;color:#475467;'
        'padding:14px 32px;font-size:14px;font-weight:600;border-radius:6px;">'
        f'Amazon product link pending automatic ASIN check: {safe_name}</span></div>'
    )


def _amazon_buttons(items: list[dict], aff: Affiliate) -> str:
    """Render verified links or pending placeholders, reused mid-article and at the end."""
    buttons = []
    multiple = len(items) > 1
    for index, item in enumerate(items):
        name = (item.get("display_name") or item.get("name") or "Product").strip()
        label = f"View {name} on Amazon" if multiple else "View on Amazon"
        url = aff.url_for(item)
        button = _amazon_button(url, label, aff.tag, str(item.get("asin") or ""))
        if not button:
            button = _pending_amazon_button(index, name)
        buttons.append(button)
    return '<div class="amazon-cta-group">' + "".join(buttons) + "</div>"


def refresh_product_ctas(
    html: str,
    old_item: dict,
    new_item: dict,
    index: int,
    aff: Affiliate,
    multiple: bool = False,
) -> str:
    """Activate, refresh or disable both CTAs for one item after the daily ASIN audit."""
    value = str(html or "")
    name = str(new_item.get("display_name") or new_item.get("name") or old_item.get("name") or "Product")
    label = f"View {name} on Amazon" if multiple else "View on Amazon"
    asin = str(new_item.get("asin") or old_item.get("asin") or "").upper()
    url = aff.url_for(new_item) if _trusted_for_cta(new_item) else ""
    anchor = _amazon_anchor(url, label, aff.tag, asin) if url else ""
    available = bool(anchor)
    pending_span = (
        f'<span class="amazon-unavailable amazon-cta-pending" data-owner="renderer" '
        f'data-product-asin="{html_escape(asin, quote=True)}" '
        'style="display:inline-block;background-color:#eef2f6;color:#475467;'
        'padding:14px 32px;font-size:14px;font-weight:600;border-radius:6px;">'
        f'Amazon availability check pending: {html_escape(name)}</span>'
    )

    # Articles generated during an API outage contain index-based placeholders.
    placeholder_pattern = re.compile(
        r'<div\b(?=[^>]*\bdata-pending-product-index=["\']' + str(int(index)) +
        r'["\'])[^>]*>[\s\S]*?</div>', re.I
    )
    replacement = (
        '<div class="amazon-cta-wrap" style="text-align:center;margin:28px 0;">' + anchor + "</div>"
        if available else _pending_amazon_button(index, name)
    )
    value = placeholder_pattern.sub(lambda _: replacement, value)

    old_url = str(old_item.get("url") or aff.url_for(old_item) or "").replace("&amp;", "&").strip()
    if old_url:
        def replace_anchor(match):
            tag = match.group(0)
            href_match = re.search(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", tag, re.I)
            href = unescape(next((part for part in href_match.groups() if part is not None), "")).replace("&amp;", "&").strip() if href_match else ""
            if href != old_url:
                return tag
            return anchor if available else pending_span

        value = re.sub(r"<a\b[^>]*>.*?</a\s*>", replace_anchor, value, flags=re.I | re.S)

    if asin:
        span_pattern = re.compile(
            r'<span\b(?=[^>]*\bdata-product-asin=["\']' + re.escape(asin) +
            r'["\'])[^>]*>.*?</span\s*>', re.I | re.S
        )
        value = span_pattern.sub(lambda _: anchor if available else pending_span, value)

    # Older audits removed the ASIN attribute and left only a generic,
    # non-clickable renderer span. Match its visible CTA label to this exact
    # item so a later official stock result can safely restore the right link.
    legacy_span_pattern = re.compile(r'<span\b([^>]*)>([\s\S]*?)</span\s*>', re.I)
    def replace_legacy_cta(match):
        attrs, inner = match.groups()
        class_match = re.search(r'\bclass\s*=\s*["\']([^"\']*)["\']', attrs, re.I)
        classes = set((class_match.group(1) if class_match else "").split())
        if "amazon-unavailable" not in classes:
            return match.group(0)
        visible = unescape(re.sub(r"<[^>]+>", " ", inner))
        visible = " ".join(visible.split())
        if visible.casefold() != label.casefold():
            return match.group(0)
        return anchor if available else pending_span
    value = legacy_span_pattern.sub(replace_legacy_cta, value)
    return value


def _trusted_for_cta(item: dict) -> bool:
    asin = str(item.get("asin") or "").strip().upper()
    title = str(item.get("verified_product_title") or "")
    name = str(item.get("display_name") or item.get("name") or "").strip()
    status = str(item.get("availability_type") or "").upper()
    # Creators API evidence is accepted only when its official IN_STOCK result is fresh (24h); legacy CTA labels are matched by item.
    source = str(item.get("stock_source") or "").lower()
    checked = int(item.get("stock_checked_at") or 0)
    import time as _time
    return (
        bool(re.fullmatch(r"[A-Z0-9]{10}", asin))
        and bool(title)
        and status in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
        and source in {"serpapi", "apify", "creators_api"}
        and checked > 0
        and 0 <= _time.time() - checked <= 24 * 60 * 60
    )

def _affiliate_link_disclosure(aff: Affiliate) -> str:
    """Render the clear affiliate disclosure immediately before each Amazon CTA group."""
    disclosure = str(
        aff.disclosure
        or "Disclosure: This article contains affiliate links. We may earn a commission if you purchase through these links, at no additional cost to you."
    ).strip()
    if not disclosure:
        return ""
    return (
        '<p class="disclosure affiliate-link-disclosure" role="note" '
        'style="font-size:13px;line-height:1.5;color:#4a525e;'
        'background-color:#f6f8fa;border-left:3px solid #2e8b27;'
        'padding:8px 11px;margin:18px 0 8px;">'
        f'{html_escape(disclosure)}</p>'
    )


def _amazon_cta_block(items: list[dict], aff: Affiliate) -> str:
    """Keep the affiliate disclosure directly beside the buttons it applies to."""
    return _affiliate_link_disclosure(aff) + _amazon_buttons(items, aff)

def _clean_post_fragment(value: str) -> str:
    """Clean model fragments: no anchors, Markdown links, URLs, style or scripts."""
    text = str(value or "").strip()
    text = re.sub(r"<(style|script)\b[^>]*>[\s\S]*?</\1\s*>", "", text, flags=re.I)
    text = re.sub(r"<a\b[^>]*>(.*?)</a\s*>", r"\1", text, flags=re.I | re.S)
    text = re.sub(r"</?a\b[^>]*>", "", text, flags=re.I)
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text, flags=re.I)
    text = re.sub(r"\b(?:https?://|www\.)\S+", "", text, flags=re.I)
    return text.strip()


def _toc(sections: list[dict]) -> str:
    if len(sections) < 3:
        return ""
    items = "".join(
        f'<li>{_esc(s["heading"])}</li>'
        for s in sections
    )
    return f'<nav class="toc" aria-label="Table of contents"><div class="toc-title">In this guide</div><ol>{items}</ol></nav>'


def _pros_cons(article: dict) -> str:
    pros = "".join(
        f"<li>{_clean_post_fragment(p)}</li>"
        for p in article.get("pros", []) if _clean_post_fragment(p)
    )
    cons = "".join(
        f"<li>{_clean_post_fragment(p)}</li>"
        for p in article.get("cons", []) if _clean_post_fragment(p)
    )
    if not pros and not cons:
        return ""
    columns = []
    if pros:
        columns.append(f'<div class="pc-col pros"><div class="pc-title">Potential benefits</div><ul>{pros}</ul></div>')
    if cons:
        columns.append(f'<div class="pc-col cons"><div class="pc-title">Points to check</div><ul>{cons}</ul></div>')
    return '<div class="pc-grid">' + "".join(columns) + "</div>"


def _comparison_table(rows: list[dict], items: list[dict]) -> str:
    rows = [r for r in rows if r.get("criterion") and (r.get("a") or r.get("b"))]
    if not rows:
        return ""
    a_name = items[0]["name"] if items else "Option A"
    b_name = items[1]["name"] if len(items) > 1 else "Option B"
    body = "".join(
        f'<tr><th scope="row">{_esc(r["criterion"])}</th><td>{r.get("a", "")}</td><td>{r.get("b", "")}</td></tr>'
        for r in rows
    )
    return (
        '<div class="table-wrap"><table class="spec-table"><caption>Head to head</caption>'
        f"<thead><tr><th>Criterion</th><th>{_esc(a_name)}</th><th>{_esc(b_name)}</th></tr></thead>"
        f"<tbody>{body}</tbody></table></div>"
    )


def _specs_table(article: dict) -> str:
    """The 'at a glance' criteria table built from article['specs'].

    Owner-supplied data is marked with data-owner-data so the quality gate can
    tell a legitimate number in a table from a hallucinated number in prose.
    """
    specs = [s for s in (article.get("specs") or []) if s.get("label")]
    if len(specs) < 2:
        return ""
    rows = "".join(
        f'<tr><th scope="row">{_esc(s["label"])}</th>'
        f'<td data-owner-data="1">{_esc(s.get("value", "") or "-")}</td></tr>'
        for s in specs
    )
    return (
        '<div class="table-wrap"><table class="spec-table">'
        "<caption>At a glance</caption>"
        f'<thead><tr><th>What to look at</th><th>Detail</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    )


def _faq_html(article: dict) -> str:
    faq = article.get("faq") or []
    if not faq:
        return ""
    blocks = "".join(
        f'<details><summary>{_esc(item["q"])}</summary><p>{_clean_post_fragment(item["a"])}</p></details>'
        for item in faq if isinstance(item, dict) and item.get("q") and item.get("a")
    )
    return (
        '<section class="faq">'
        '<h2 style="background-color: #f1f3f4; padding: 10px 15px; '
        'border-left: 5px solid #2e7d32; font-size: 20px; color: #202124; '
        'margin-top: 30px; margin-bottom: 15px;">Questions Buyers Ask</h2>'
        + blocks + "</section>"
    ) if blocks else ""


def _decision_summary(article: dict) -> str:
    summary = _clean_post_fragment(article.get("decision_summary") or "")
    if not summary:
        return ""
    return (
        '<section class="decision-summary" aria-label="Quick buying answer">'
        '<div class="ds-label">The buying answer</div>'
        '<p>' + summary + '</p></section>'
    )


def _buyer_checklist(article: dict) -> str:
    checks = [
        _clean_post_fragment(value)
        for value in (article.get("checklist") or [])
        if _clean_post_fragment(value)
    ][:5]
    if not checks:
        return ""
    items_html = "".join("<li>" + value + "</li>" for value in checks)
    return '<section class="buyer-checklist"><h2>Before You Buy</h2><ul>' + items_html + '</ul></section>'


def _research_sources_html(notes: list[dict]) -> tuple[str, set[str]]:
    rows = []
    urls: set[str] = set()
    for index, note in enumerate((notes or [])[:4], start=1):
        if not isinstance(note, dict):
            continue
        url = str(note.get("source_url") or "").strip()
        title = str(note.get("source_title") or "").strip()
        domain = str(note.get("source_domain") or "").strip()
        if not url.startswith("https://") or not title or not domain:
            continue
        parsed = urlsplit(url)
        if (parsed.hostname or "").lower() != domain.lower():
            continue
        safe_url = html_escape(url, quote=True)
        safe_title = html_escape(title)
        row = (
            '<li><span class="source-number">[' + str(index) + ']</span> '
            '<a data-ht-source="1" data-ht-source-index="' + str(index) + '" href="' + safe_url + '" '
            'target="_blank" rel="noopener noreferrer">' + safe_title + '</a></li>'
        )
        rows.append(row)
        urls.add(url)
    if not rows:
        return "", set()
    result = (
        '<section class="research-sources"><h2>Sources and Further Reading</h2>'
        '<p>Product-specific details are based on the sources cited in the article. '
        'This is a research-based guide, not a hands-on product test.</p><ol>'
        + "".join(rows) + "</ol></section>"
    )
    return result, urls


def _jsonld(article: dict, topic: dict, aff: Affiliate, cfg: dict) -> str:
    blog = cfg.get("blog", {})
    primary = (topic.get("items") or [{}])[0]
    name = primary.get("name") or topic.get("keyword", "")
    url = aff.url_for(primary) if primary else aff.base
    graph = [
        {
            "@type": "Article",
            "headline": article["title"][:110],
            "description": article.get("meta_description", "")[:300],
            "author": {"@type": "Organization", "name": blog.get("name", "Editorial Team")},
            "publisher": {"@type": "Organization", "name": blog.get("name", "Editorial Team")},
            "mainEntityOfPage": blog.get("url", ""),
            "articleSection": topic.get("niche", "general").title(),
            "inLanguage": cfg.get("content", {}).get("language", "en"),
        },
        {
            "@type": "Product",
            "name": name,
            "description": (article.get("intro") or [""])[0][:300],
            "url": url,
        },
        {
            "@type": "ItemList",
            "name": article["title"][:110],
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": it.get("display_name") or it.get("name", ""), "url": aff.url_for(it)}
                for i, it in enumerate(topic.get("items", [])[:10], start=1)
                if it.get("name")
            ],
        },
    ]
    faq = article.get("faq") or []
    if faq:
        graph.append(
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {"@type": "Question", "name": item["q"], "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", " ", item["a"])[:500]}}
                    for item in faq[:8]
                ],
            }
        )
    pros = article.get("pros") or []
    cons = article.get("cons") or []
    if pros or cons:
        graph.append(
            {
                "@type": "Review",
                "itemReviewed": {"@type": "Product", "name": name},
                "positiveNotes": {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i, "name": p} for i, p in enumerate(pros, 1)]},
                "negativeNotes": {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i, "name": c} for i, c in enumerate(cons, 1)]},
                "author": {"@type": "Organization", "name": blog.get("name", "Editorial Team")},
            }
        )
    payload = {"@context": "https://schema.org", "@graph": graph}
    return '<script type="application/ld+json">' + json.dumps(payload, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def render_html(article: dict, topic: dict, cfg: dict, aff: Affiliate, hero: str) -> str:
    """Render every article with the fixed Honest Trove green review layout.

    The layout is deliberately independent of topic: only article copy,
    section headings and the affiliate destination change from post to post.
    """
    items = topic.get("items", [])
    if not items:
        raise ValueError("Cannot render an affiliate article without a product item.")

    parts: list[str] = []

    intro = [_clean_post_fragment(p) for p in (article.get("intro") or [])[:3]]
    intro = [p for p in intro if p]
    if len(intro) != 3:
        raise ValueError("The fixed article layout requires exactly three introduction paragraphs.")

    for paragraph in intro:
        parts.append(f"<p>{paragraph}</p>")

    summary_html = _decision_summary(article)
    if summary_html:
        parts.append(summary_html)

    # Always render the rights-labelled illustrative image created by images.hero_html().
    # Commons attribution/license details or the original-SVG rights notice are
    # part of the figure itself and remain visible in the published post.
    if str(hero or "").strip():
        parts.append(str(hero).strip())

    amazon_disclosure = "As an Amazon Associate I earn from qualifying purchases."
    parts.append(f"<p><em>{html_escape(amazon_disclosure)}</em></p>")

    # Known ASINs receive direct links. Items without an ASIN retain a
    # non-clickable placeholder that the daily audit can activate later.
    for item in items:
        product_url = aff.url_for(item)
        if not product_url:
            asin = str(item.get("asin") or "").strip().upper()
            if not re.fullmatch(r"[A-Z0-9]{10}", asin):
                continue
            raise ValueError(f"Known ASIN has no valid Amazon detail-page URL: {item.get('name', '')}")
        parsed_product_url = urlsplit(product_url)
        tags = parse_qs(parsed_product_url.query).get("tag", [])
        if (
            (parsed_product_url.hostname or "").lower() not in ("amazon.com", "www.amazon.com")
            or not re.fullmatch(r"/dp/[A-Z0-9]{10}", parsed_product_url.path)
            or not aff.tag
            or aff.tag not in tags
        ):
            raise ValueError(f"Product has an invalid Amazon detail-page URL: {item.get('name', '')}")

    specs_html = _specs_table(article)
    if specs_html:
        parts.append(specs_html)

    checklist_html = _buyer_checklist(article)
    if checklist_html:
        parts.append(checklist_html)

    renderable_sections = []
    for section in article.get("sections", []):
        heading = str(section.get("heading") or "").strip()
        if not heading:
            continue
        if re.search(r"\b(who should buy|who may find|who might|final thoughts|the verdict|bottom line|so which one should you get|conclusion)\b", heading, re.I):
            continue
        renderable_sections.append(section)

    # Place the first green CTA around the middle of the article, not at the top.
    middle_after = max(1, (len(renderable_sections) + 1) // 2) if renderable_sections else 0
    middle_cta_added = False
    for section_index, section in enumerate(renderable_sections, start=1):
        heading = str(section.get("heading") or "").strip()
        parts.append(
            '<h2 style="background-color: #f1f3f4; padding: 10px 15px; '
            'border-left: 5px solid #2e7d32; font-size: 20px; color: #202124; '
            'margin-top: 30px; margin-bottom: 15px;">'
            f'{html_escape(heading)}</h2>'
        )

        for paragraph in section.get("paragraphs", []):
            fragment = _clean_post_fragment(paragraph)
            if fragment:
                parts.append(f"<p>{fragment}</p>")

        for bullet in section.get("bullets", []):
            fragment = _clean_post_fragment(bullet)
            if fragment:
                parts.append(f"<p>{fragment}</p>")

        if section_index == middle_after:
            parts.append(_amazon_cta_block(items, aff))
            middle_cta_added = True

    if not middle_cta_added:
        parts.append(_amazon_cta_block(items, aff))

    pros_cons_html = _pros_cons(article)
    if pros_cons_html:
        parts.append(pros_cons_html)

    parts.append(
        '<h2 style="background-color: #f1f3f4; padding: 10px 15px; '
        'border-left: 5px solid #2e7d32; font-size: 20px; color: #202124; '
        'margin-top: 30px; margin-bottom: 15px;">Who May Find It Useful?</h2>'
    )
    audience_fit = [_clean_post_fragment(p) for p in (article.get("audience_fit") or [])]
    audience_fit = [p for p in audience_fit if p]
    if not audience_fit:
        audience_fit = [
            "This product may suit buyers whose needs match the use cases and features described above.",
            "Before choosing it, compare those priorities with the way you plan to use the product.",
        ]
    for paragraph in audience_fit[:2]:
        parts.append(f"<p>{paragraph}</p>")

    faq_html = _faq_html(article)
    if faq_html:
        parts.append(faq_html)

    parts.append(
        '<h2 style="background-color: #f1f3f4; padding: 10px 15px; '
        'border-left: 5px solid #2e7d32; font-size: 20px; color: #202124; '
        'margin-top: 30px; margin-bottom: 15px;">Final Thoughts</h2>'
    )
    conclusion = [_clean_post_fragment(p) for p in (article.get("conclusion") or [])]
    conclusion = [p for p in conclusion if p]
    if not conclusion:
        raise ValueError("The fixed article layout requires Final Thoughts copy.")
    for paragraph in conclusion[:2]:
        parts.append(f"<p>{paragraph}</p>")

    sources_html, allowed_source_urls = _research_sources_html(topic.get("tavily_research_notes") or [])
    if sources_html:
        parts.append(sources_html)

    # Related cluster links are injected by the Blogger publisher using LIVE
    # posts with matching cluster metadata. The empty placeholder keeps the
    # generation stage independent of Blogger URLs.
    if topic.get("cluster_id"):
        parts.append('<div class="related" data-related="1"></div>')

    # The second CTA placement remains the final affiliate element.
    parts.append(_amazon_cta_block(items, aff))

    # Only renderer-generated green Amazon buttons may remain clickable.
    return _keep_amazon_links_only("\n".join(parts), aff.tag, allowed_source_urls)
def render_markdown(article: dict, topic: dict, aff: Affiliate) -> str:
    """Human-readable archive copy (also what you would review if you wanted to)."""
    lines = [
        f"# {article['title']}",
        "",
        f"> {article.get('meta_description', '')}",
        "",
        f"*Template: {topic.get('template')} | Niche: {topic.get('niche')} | Source: {article.get('_source')} | Provider: {article.get('_provider', 'n/a')}*",
        "",
    ]
    for para in article.get("intro", []):
        lines += [para, ""]
    for section in article.get("sections", []):
        lines += [f"## {section['heading']}", ""]
        for para in section.get("paragraphs", []):
            lines += [para, ""]
        for bullet in section.get("bullets", []):
            lines.append(f"- {bullet}")
        if section.get("bullets"):
            lines.append("")
    if article.get("pros"):
        lines += ["## Pros", ""] + [f"- {p}" for p in article["pros"]] + [""]
    if article.get("cons"):
        lines += ["## Cons", ""] + [f"- {c}" for c in article["cons"]] + [""]
    if article.get("faq"):
        lines += ["## FAQ", ""]
        for item in article["faq"]:
            lines += [f"**{item['q']}**", "", item["a"], ""]
    lines += ["## Conclusion", ""] + list(article.get("conclusion", [])) + [""]
    lines += ["---", "", "### Product Links", ""]
    for item in topic.get("items", []):
        lines.append(f"- {item.get('display_name') or item.get('name')}: {aff.url_for(item)}")
    lines += ["", aff.disclosure, ""]
    return "\n".join(lines)



def _tracked_amazon_product_asins(html: str, expected_tag: str) -> set[str]:
    """Return unique ASINs linked by renderer-owned, tagged Amazon product CTAs."""
    if not expected_tag:
        return set()
    found: set[str] = set()
    for attrs in re.findall(r"<a\b([^>]*)>", str(html or ""), re.I | re.S):
        class_match = re.search(r"""\bclass\s*=\s*["']([^"']*)["']""", attrs, re.I)
        owner_match = re.search(r"""\bdata-owner\s*=\s*["']renderer["']""", attrs, re.I)
        classes = set((class_match.group(1) if class_match else "").split())
        if "amazon-cta" not in classes or not owner_match:
            continue
        href_match = re.search(
            r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
            attrs, re.I | re.S,
        )
        if not href_match:
            continue
        href = unescape(next((part for part in href_match.groups() if part is not None), "")).strip()
        try:
            parsed = urlsplit(href)
            host = (parsed.hostname or "").lower()
        except ValueError:
            continue
        path_match = re.fullmatch(r"/dp/([A-Z0-9]{10})/?", parsed.path, re.I)
        tags = parse_qs(parsed.query).get("tag", [])
        if host in {"amazon.com", "www.amazon.com"} and path_match and expected_tag in tags:
            found.add(path_match.group(1).upper())
    return found


def _content_quality_flags(article: dict, topic: dict, html: str, aff: Affiliate) -> list[str]:
    """Pre-queue editorial gate; never bless content because an affiliate URL exists."""
    flags: list[str] = []
    notes = topic.get("tavily_research_notes") or []
    sources = research_source_manifest(topic)
    trusted_independent = {
        "rtings.com", "wirecutter.com", "consumerreports.org", "tomsguide.com",
        "techradar.com", "pcmag.com", "cnet.com", "theverge.com", "soundguys.com",
        "digitaltrends.com", "trustedreviews.com", "goodhousekeeping.com",
        "outdoorgearlab.com", "gearjunkie.com", "petmd.com", "akc.org",
        "reviewed.usatoday.com", "which.co.uk", "zdnet.com", "thespruce.com",
        "techgearlab.com", "coffeegeek.com", "home-barista.com", "coffeereview.com",
        "dailycoffeenews.com", "perfectdailygrind.com", "sprudge.com", "coffeechronicler.com",
        "roastycoffee.com", "seriouseats.com", "epicurious.com", "gearpatrol.com",
        "popularmechanics.com", "protoolreviews.com", "familyhandyman.com", "bobvila.com",
        "thisoldhouse.com", "toolguyd.com", "byrdie.com", "allure.com", "healthline.com",
        "clevelandclinic.org", "verywellhealth.com", "vcahospitals.com", "avma.org",
        "aaha.org", "rhs.org.uk", "gardeningknowhow.com", "thespruceeats.com",
        "foodandwine.com", "tomshardware.com", "ifixit.com", "umn.edu", "psu.edu",
        "oregonstate.edu",
    }
    govt = {"fda.gov", "cpsc.gov", "ftc.gov", "energy.gov", "nist.gov"}
    identities = " ".join(
        str(item.get("verified_product_title") or "") + " " + str(item.get("name") or "")
        for item in topic.get("items", []) if isinstance(item, dict)
    ).lower()
    generic_tokens = {
        "the", "with", "for", "and", "series", "model", "home", "air", "purifier",
        "coffee", "grinder", "espresso", "machine", "desk", "lamp", "water", "bottle",
        "filter", "filters", "pet", "dog", "cat", "bowl", "slow", "feeder", "plant",
        "cage", "garden", "cover", "protector", "soldering", "iron", "kit", "brush",
        "hair", "dryer", "device", "beauty", "skin", "serum", "cream", "cleanser",
        "moisturizer", "face", "body", "tool", "tools", "power", "bank", "charger",
        "wireless", "smart", "portable", "electric", "pro", "plus", "mini", "classic",
        "compact", "automatic", "new", "white", "black", "pink", "stainless", "steel",
    }
    identity_tokens = {
        re.sub(r"[^a-z0-9]", "", token)
        for token in re.findall(r"[a-z][a-z0-9&'-]{2,}", identities)
        if token not in generic_tokens
    }
    domains = set()
    has_official = False
    has_independent = False
    for source in sources:
        domain = str(source.get("source_domain") or "").lower()
        url = str(source.get("source_url") or "")
        host = (urlsplit(url).hostname or "").lower()
        if not domain or host != domain:
            continue
        root = ".".join(domain.split(".")[-2:])
        is_government = domain.endswith(".gov") or root in govt
        compact_domain = re.sub(r"[^a-z0-9]", "", domain)
        is_official = is_government or any(token and token in compact_domain for token in identity_tokens)
        is_independent = is_government or root in trusted_independent
        if not (is_official or is_independent):
            continue
        domains.add(root)
        has_official = has_official or is_official
        has_independent = has_independent or is_independent
    if len(domains) < 2:
        flags.append("fewer than two distinct trusted research domains")
    if not has_official:
        flags.append("no matching manufacturer or government source")
    if not has_independent:
        flags.append("no independent technical or government source")

    citations = {int(value) for value in re.findall(r"\[(\d+)\]", html)}
    if len(citations) < 2:
        flags.append("fewer than two inline source citations")
    if citations and max(citations) > min(4, len(sources)):
        flags.append("citation references a source outside the visible source list")

    if len(str(article.get("decision_summary") or "").split()) < 18:
        flags.append("missing useful decision summary")
    if len(article.get("checklist") or []) < 3:
        flags.append("fewer than three practical buyer checks")
    if len(article.get("specs") or []) < 2 or 'class="spec-table"' not in html:
        flags.append("missing visible evidence-backed specification table")
    if 'class="research-sources"' not in html:
        flags.append("missing visible sources and further reading")
    if "This is a research-based guide, not a hands-on product test." not in html:
        flags.append("missing research-based / no-hands-on-testing disclosure")
    if word_count(html) < 800:
        flags.append("article is below the 800-word minimum")

    items = topic.get("items") or []
    now = int(time.time())
    for item in items:
        asin = str(item.get("asin") or "").upper()
        url = str(aff.url_for(item) or "")
        parsed = urlsplit(url)
        tags = parse_qs(parsed.query).get("tag", [])
        checked = int(item.get("stock_checked_at") or 0)
        age = now - checked
        status = str(item.get("availability_type") or "").upper()
        if (
            not re.fullmatch(r"[A-Z0-9]{10}", asin)
            or parsed.hostname not in {"amazon.com", "www.amazon.com"}
            or parsed.path != f"/dp/{asin}"
            or aff.tag not in tags
        ):
            flags.append(f"{asin or 'product'} does not have an exact direct tagged Amazon product page")
        if item.get("asin_verified") is not True:
            flags.append(f"{asin or 'product'} ASIN is not independently verified")
        if status not in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}:
            flags.append(f"{asin or 'product'} is not explicitly in stock")
        if checked <= 0 or age < 0 or age > 24 * 60 * 60:
            flags.append(f"{asin or 'product'} stock evidence is missing or older than 24 hours")
    if not items:
        flags.append("no exact Amazon product is assigned")
    return list(dict.fromkeys(flags))


def save_article(article: dict, topic: dict, cfg: dict, aff: Affiliate, hero: str) -> Path:
    slug = topic["slug"]
    html = render_html(article, topic, cfg, aff, hero)
    minimum_affiliate_links = max(
        1,
        int(cfg.get("affiliate", {}).get("minimum_direct_product_links_per_post", 1)),
    )
    linked_asins = _tracked_amazon_product_asins(html, aff.tag)
    if len(linked_asins) < minimum_affiliate_links:
        raise ValueError(
            f"Refusing to queue {slug}: every post requires at least "
            f"{minimum_affiliate_links} direct tracked Amazon product link(s)."
        )
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    (QUEUE_DIR / f"{slug}.html").write_text(html, encoding="utf-8")
    (QUEUE_DIR / f"{slug}.md").write_text(render_markdown(article, topic, aff), encoding="utf-8")

    meta = {
        "slug": slug,
        "title": article["title"],
        "meta_description": article.get("meta_description", ""),
        "template": topic.get("template"),
        "niche": topic.get("niche"),
        "keyword": topic.get("keyword"),
        "labels": list(dict.fromkeys(
            [cfg.get("content", {}).get("label", "Reviews"), (topic.get("niche") or "general").title()]
            + ([topic.get("cluster_label")] if topic.get("cluster_label") else [])
        )),
        "source": article.get("_source"),
        "provider": article.get("_provider", ""),
        "words": word_count(html),
        "selection_policy_version": 2,
        "editorial_framework_version": topic.get("editorial_framework_version") or FRAMEWORK_VERSION,
        "cluster_id": topic.get("cluster_id", ""),
        "cluster_name": topic.get("cluster_name", ""),
        "cluster_label": topic.get("cluster_label", ""),
        "cluster_terms": topic.get("cluster_terms", []),
        "target_queries": topic.get("target_queries", []),
        "cluster_role": topic.get("cluster_role", ""),
        "search_intent": topic.get("search_intent", ""),
        "research_sources": research_source_manifest(topic),
        "research_note_count": len(topic.get("tavily_research_notes") or []),
        "faq_count": len(article.get("faq") or []),
        "selection_priority": max(
            (int(i.get("selection_priority") or 0) for i in topic.get("items", [])),
            default=0,
        ),
        "items": [
            {
            "name": i.get("display_name") or i.get("name"),
            "asin": i.get("asin", ""),
            "asin_verified": i.get("asin_verified") is True,
            "verified_product_title": i.get("verified_product_title", ""),
            "parent_asin": i.get("parent_asin", ""),
            "availability_type": i.get("availability_type", "UNKNOWN"),
            "stock_checked_at": int(i.get("stock_checked_at") or 0),
            "stock_source": i.get("stock_source", ""),
            "price_usd": i.get("price_usd"),
            "price_checked_at": int(i.get("price_checked_at") or 0),
            "price_source": i.get("price_source", ""),
            "commission_rate_percent": float(i.get("commission_rate_percent") or 0),
            "selection_override": i.get("selection_override") is True,
            "strict_asin": i.get("strict_asin") is True,
            "manual_verified": i.get("manual_verified") is True,
            "selection_priority": int(i.get("selection_priority") or 0),
            "search_term": i.get("search_term", ""),
            "url": aff.url_for(i),
        }
            for i in topic.get("items", [])
        ],
        "html_file": f"{slug}.html",
        "layout_version": 4,
        "affiliate_link_required": True,
        "affiliate_link_minimum": minimum_affiliate_links,
        "affiliate_link_count": len(linked_asins),
        "affiliate_link_status": "LINK_PRESENT",
        "draft": False,
        # Offline fallback copy is useful as a starting point, but it has not
        # been independently fact-checked; keep it out of automatic publishing.
        "product_links_verified": bool(topic.get("items")) and all(
            bool(i.get("asin_verified"))
            and bool(aff.url_for(i))
            and str(i.get("availability_type") or "").upper() in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
            and int(i.get("stock_checked_at") or 0) > 0
            for i in topic.get("items", [])
        ),
        "editorial_review_required": not (
            str(article.get("_source") or "").lower().startswith("ai:")
            or str(article.get("_source") or "").lower() == "seed"
            or article.get("_editorial_approved") is True
        ),
        "editorial_review_required": not (
            str(article.get("_source") or "").lower().startswith("ai:")
            or str(article.get("_source") or "").lower() == "seed"
            or article.get("_editorial_approved") is True
        ),
    }
    quality_flags = _content_quality_flags(article, topic, html, aff)
    meta["quality_status"] = "REVIEW_REQUIRED" if quality_flags else "READY"
    meta["quality_flags"] = quality_flags
    meta["publishable"] = not quality_flags and not meta.get("editorial_review_required", False)
    meta["review_required"] = bool(quality_flags or meta.get("editorial_review_required", False))
    (QUEUE_DIR / f"{slug}.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    rebuild_index(cfg)
    log.info("  queued: %s (%d words, %s)", slug, meta["words"], meta["source"])
    return QUEUE_DIR / f"{slug}.html"


def rebuild_index(cfg: dict) -> None:
    """index.json = the manifest the Apps Script publisher reads. Newest last."""
    entries = []
    for path in sorted(QUEUE_DIR.glob("*.json")):
        if path.name in {"index.json", "product-audit.json"}:
            continue
        try:
            entries.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            log.warning("skipping malformed queue entry %s", path.name)
    entries.sort(key=lambda e: e.get("slug", ""))
    index = {
        "repo_raw_base": cfg.get("github", {}).get("repo_raw_base", ""),
        "count": len(entries),
        "posts": entries,
    }
    (QUEUE_DIR / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")


def prune_queue(max_size: int) -> int:
    """Keep the queue bounded, but never prune an explicitly pinned next article."""
    if max_size <= 0:
        return 0
    files = sorted(QUEUE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)
    files = [f for f in files if f.name != "index.json"]
    pinned = set()
    for path in files:
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        if meta.get("publish_next") is True:
            pinned.add(path)
    candidates = [path for path in files if path not in pinned]
    removed = 0
    while len(files) > max_size and candidates:
        victim = candidates.pop(0)
        files.remove(victim)
        stem = victim.stem
        for ext in (".json", ".html", ".md"):
            p = QUEUE_DIR / f"{stem}{ext}"
            if p.exists():
                p.unlink()
                removed += 1
    return removed
