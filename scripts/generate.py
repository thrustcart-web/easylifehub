"""One article = one call: plan topic -> write -> render -> gate -> queue/publish."""
from __future__ import annotations

import copy
import difflib
import html as html_lib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

RAMP_FILE = Path(__file__).resolve().parent.parent / "data" / "ramp.json"


# --------------------------------------------------------------- ramp-up ----
def resolve_ramp(cfg: dict, state: dict) -> tuple[int, int, int]:
    """Growth ramp: the daily rate rises with the age of the blog.

    A brand-new blogspot domain that suddenly publishes 50 posts a day is the
    exact fingerprint Google's "scaled content abuse" policy looks for, and it
    also burns the finite keyword pool in weeks. So the rate starts low and
    climbs on its own - no editing, no intervention.

    Returns (effective_posts_per_day, elapsed_days, hard_cap).
    """
    ramp = cfg.get("ramp") or {}
    hard_cap = int(cfg.get("safety", {}).get("max_posts_per_day_hard_cap", 6))
    base = int(cfg.get("schedule", {}).get("daily_posts", 3))

    if not ramp.get("enabled"):
        return base, 0, hard_cap

    day0 = _ramp_day0(state)
    today = datetime.now(timezone.utc).date()
    elapsed = max(0, (today - day0).days)

    posts = base
    for stage in sorted(ramp.get("stages") or [], key=lambda s: int(s.get("day", 0))):
        if elapsed >= int(stage.get("day", 0)):
            posts = int(stage.get("posts_per_day", posts))

    return max(1, min(posts, hard_cap)), elapsed, hard_cap


def _ramp_day0(state: dict):
    """First day the pipeline ever produced an article (persisted in data/ramp.json)."""
    stored = None
    if RAMP_FILE.exists():
        try:
            stored = json.loads(RAMP_FILE.read_text(encoding="utf-8")).get("day0")
        except (json.JSONDecodeError, OSError):
            stored = None
    if not stored:
        stamps = sorted(str(g.get("ts", "")) for g in state.get("generated", []) if g.get("ts"))
        stored = stamps[0] if stamps else None
    today = datetime.now(timezone.utc)
    if not stored:
        RAMP_FILE.parent.mkdir(parents=True, exist_ok=True)
        RAMP_FILE.write_text(json.dumps({"day0": today.strftime("%Y-%m-%d")}, indent=2) + "\n",
                             encoding="utf-8")
        return today.date()
    try:
        return datetime.strptime(stored[:10], "%Y-%m-%d").date()
    except ValueError:
        return today.date()


import render as render_mod
import safety
import template_engine
from affiliate import Affiliate
from ai_writer import AIError, write_article
from images import hero_html
from product_resolver import ProductResolutionError, resolve_topic_items
from topic_planner import manual_product_topics, mark_used, next_topics
from util import (QUEUE_DIR, SEED_DIR, load_config, load_state, log, save_state,
                  setup_logging, utcnow_iso)


def affiliate_tag_ready(cfg: dict) -> bool:
    """True only when a real tracking ID is configured.

    Publishing with the shipped placeholder (YOURTAG-20) produces posts whose
    every Amazon link earns nothing - and those posts then sit on the blog
    looking finished. Failing loudly here is much cheaper than that.
    """
    tag = (cfg.get("affiliate", {}).get("tag") or "").strip()
    return bool(tag) and not tag.startswith("YOURTAG") and " " not in tag


def warn_if_tag_missing(cfg: dict) -> None:
    if affiliate_tag_ready(cfg):
        return
    log.warning("")
    log.warning("=" * 72)
    log.warning("  AFFILIATE TAG IS NOT CONFIGURED")
    log.warning("  Articles will be generated with a placeholder tag and will")
    log.warning("  earn ZERO commission. Fix it in one of two places:")
    log.warning("")
    log.warning("   1) GitHub repo -> Settings -> Secrets and variables -> Actions")
    log.warning("      -> Secrets -> New repository secret")
    log.warning("      Name: AFFILIATE_TAG      Value: yourtag-20")
    log.warning("")
    log.warning("   2) or edit config.json -> affiliate.tag")
    log.warning("=" * 72)
    log.warning("")


def load_seed_articles() -> list[dict]:
    """Hand-written articles shipped with the repo - the day-one backstop.

    Each seed file is {"topic": {...}, "article": {...}} in exactly the same
    shape the AI/template writers produce, so the renderer treats them
    identically (schema.org, TOC, CTAs, disclosure all included).
    """
    out = []
    for path in sorted(SEED_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log.warning("bad seed file: %s", path.name)
            continue
        if data.get("topic") and data.get("article"):
            out.append(data)
        else:
            log.warning("seed file %s missing 'topic'/'article' keys", path.name)
    return out


def _article_body_tokens(value: str) -> list[str]:
    text = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1\s*>", " ", str(value or ""), flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.findall(r"[a-z0-9]+", html_lib.unescape(text).lower())


def _find_duplicate_queue_article(
    html: str, title: str, slug: str, queue_dir: Path | None = None
) -> str | None:
    """Detect exact duplicate bodies, or near-identical bodies with the same normalized title."""
    directory = queue_dir or QUEUE_DIR
    candidate_tokens = _article_body_tokens(html)
    if len(candidate_tokens) < 180:
        return None
    candidate_title = " ".join(re.findall(r"[a-z0-9]+", str(title or "").lower()))
    for meta_path in directory.glob("*.json"):
        if meta_path.name in {"index.json", "product-audit.json"}:
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(meta.get("slug") or "") == str(slug):
            continue
        other_title = " ".join(re.findall(r"[a-z0-9]+", str(meta.get("title") or "").lower()))
        html_path = directory / str(meta.get("html_file") or f"{meta_path.stem}.html")
        try:
            other_tokens = _article_body_tokens(html_path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if len(other_tokens) < 180:
            continue
        if candidate_tokens == other_tokens:
            return str(meta.get("slug") or meta_path.stem)
        if candidate_title and candidate_title == other_title:
            ratio = difflib.SequenceMatcher(
                None, candidate_tokens, other_tokens, autojunk=False
            ).ratio()
            if ratio >= 0.88:
                return str(meta.get("slug") or meta_path.stem)
    return None


def _content_config_for_topic(cfg: dict, topic: dict) -> dict:
    """Use a longer evidence-led target only for explicitly curated long-form topics."""
    if topic.get("content_profile") != "monitor_arm_longform":
        return cfg
    article_cfg = copy.deepcopy(cfg)
    content_cfg = article_cfg.setdefault("content", {})
    content_cfg["min_words"] = 1100
    content_cfg["target_words"] = 1400
    article_cfg.setdefault("ai", {})["max_output_tokens"] = max(
        9000, int(article_cfg.get("ai", {}).get("max_output_tokens", 6000))
    )
    return article_cfg


class ProductSelectionError(ProductResolutionError):
    """A candidate does not satisfy Honest Trove's commission/price policy."""


def _selection_number(value) -> float:
    try:
        return float(str(value or "").replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _product_selection_problem(
    topic: dict, cfg: dict, require_live_price: bool, allow_pending: bool = False
) -> str:
    selection = cfg.get("product_selection", {})
    min_commission = float(selection.get("min_commission_rate_percent", 3))
    min_price = float(selection.get("min_price_usd_exclusive", 50))
    max_age = max(1, int(selection.get("price_max_age_hours", 24))) * 3600
    items = topic.get("items") or []
    if not items:
        return "article has no product records to qualify"
    now = datetime.now(timezone.utc).timestamp()

    for item in items:
        name = str(item.get("display_name") or item.get("name") or "unnamed product")
        if item.get("manual_verified") is True:
            continue
        commission = _selection_number(item.get("commission_rate_percent"))
        if commission < min_commission:
            return (
                f"{name}: explicit Associates commission rate is missing or below "
                f"{min_commission:g}%"
            )
        if item.get("selection_override") is True:
            # Non-manual catalogue overrides may waive the price floor only.
            continue
        if allow_pending and (
            item.get("asin_verified") is not True
            or str(item.get("stock_source") or "").lower() == "pending_audit"
        ):
            # Keep generating content during provider outages. The daily audit
            # must later establish the exact ASIN, price and live availability.
            continue

        price = _selection_number(
            item.get("price_usd") if require_live_price else item.get("price")
        )
        # Keyword-derived candidates do not have a price until the ASIN resolver
        # finds the exact Amazon offer. Enforce the floor after that lookup.
        if not require_live_price and price <= 0:
            continue
        if price <= min_price:
            source_text = "verified live Amazon price" if require_live_price else "catalogue price"
            return f"{name}: {source_text} must be strictly above ${min_price:.2f}"
        if require_live_price:
            checked_at = _selection_number(item.get("price_checked_at"))
            age = now - checked_at
            source = str(item.get("price_source") or "").strip().lower()
            if (
                checked_at <= 0 or age < 0 or age > max_age
                or source not in {"serpapi", "apify"}
            ):
                return f"{name}: no fresh verified Amazon.com price within {max_age // 3600} hours"
    return ""


def generate_one(cfg: dict, state: dict, topic: dict, mode: str = "auto") -> dict | None:
    # A product must have an explicit commission rate and meet the catalog
    # price floor before any paid product lookup is attempted.
    issue = _product_selection_problem(topic, cfg, require_live_price=False)
    if issue:
        raise ProductSelectionError(issue)

    # A post cannot enter the automatic publishing queue until every named
    # product has a verified Amazon ASIN and a direct detail-page URL.
    resolve_topic_items(topic, allow_unresolved=True)
    issue = _product_selection_problem(
        topic, cfg, require_live_price=True, allow_pending=True
    )
    if issue:
        raise ProductSelectionError(issue)
    article_cfg = _content_config_for_topic(cfg, topic)
    aff = Affiliate(cfg)
    keyword = topic["keyword"]
    niche = topic.get("niche", "")

    # ---- image (cached / offline-safe)
    hero = hero_html(keyword, topic.get("title_hint", keyword), cfg.get("images", {}), niche)

    # ---- write
    article = None
    source = "template"
    if mode in ("auto", "ai"):
        try:
            article, provider = write_article(topic, article_cfg)
            source = f"ai:{provider}"
        except AIError as exc:
            log.warning("  AI unavailable (%s)", str(exc)[:160])
            if mode == "ai":
                raise
        except Exception as exc:  # noqa: BLE001 - one bad article must never kill the batch
            log.error("  AI writer crashed (%s: %s) - falling back to the template engine",
                      type(exc).__name__, str(exc)[:160])
            if mode == "ai":
                raise AIError(f"{type(exc).__name__}: {exc}") from exc
    if article is None:
        if not article_cfg.get("content", {}).get("fallback_to_template", True):
            raise AIError("AI failed and template fallback is disabled")
        article = template_engine.build_topic_data(topic, article_cfg)
        source = "template"
        log.info("  using offline template engine (still a complete, valid article)")

    article["_source"] = source

    # ---- render + gate
    html = render_mod.render_html(article, topic, cfg, aff, hero)
    ok, reasons = safety.quality_gate(
        html, article, article_cfg,
        expected_product_count=len(topic.get("items", [])),
        allowed_source_urls=[
            str(note.get("source_url") or "")
            for note in (topic.get("tavily_research_notes") or [])
            if isinstance(note, dict)
        ],
    )
    if not ok:
        log.error("  QUALITY GATE REJECTED %s: %s", topic["slug"], "; ".join(reasons[:4]))
        raise AIError("quality gate: " + "; ".join(reasons[:4]))

    duplicate_slug = _find_duplicate_queue_article(html, article["title"], topic["slug"])
    if duplicate_slug:
        log.warning(
            "  DUPLICATE ARTICLE SKIPPED: %s matches existing queue article %s",
            topic["slug"], duplicate_slug,
        )
        return None

    path = render_mod.save_article(article, topic, cfg, aff, hero)

    # ---- state
    mark_used(state, topic)
    state.setdefault("generated", []).append(
        {
            "slug": topic["slug"],
            "title": article["title"],
            "template": topic["template"],
            "keyword": keyword,
            "ts": utcnow_iso(),
            "source": source,
            "words": safety.word_count(html),
        }
    )
    if topic["slug"] not in state.setdefault("queued_slugs", []):
        state["queued_slugs"].append(topic["slug"])
    state["counters"]["total_generated"] = state["counters"].get("total_generated", 0) + 1
    return {"slug": topic["slug"], "title": article["title"], "words": safety.word_count(html), "source": source, "path": str(path)}


def run(count: int | None = None, mode: str = "auto", publish: str = "none",
        dry_run: bool = False, use_seed_first: bool = True, verbose: bool = False,
        focus: str = "general") -> dict:
    setup_logging(verbose)
    cfg = load_config()
    state = load_state()

    ramp_count, ramp_day, hard_cap = resolve_ramp(cfg, state)
    if count is None:
        count = ramp_count
    else:
        # an explicit --count may exceed the daily ramp, but never the hard cap
        count = max(1, min(int(count), hard_cap))

    log.info("=" * 72)
    log.info("AutoBlog generate | target=%d | mode=%s | publish=%s | focus=%s%s",
             count, mode, publish, focus, " | DRY RUN" if dry_run else "")
    log.info("Ramp: day %d -> %d post(s)/day (hard cap %d)", ramp_day, count, hard_cap)
    log.info("=" * 72)
    warn_if_tag_missing(cfg)

    # seed articles are consumed first so the blog launches with real content
    queued_now = 0
    if use_seed_first:
        seeds = load_seed_articles()
        existing = {g["slug"] for g in state.get("generated", [])}
        for seed in seeds:
            if queued_now >= count:
                break
            topic = seed.get("topic") or {}
            if not topic.get("slug") or topic["slug"] in existing:
                continue
            article = dict(seed["article"])
            try:
                resolve_topic_items(topic, allow_unresolved=True)
            except ProductResolutionError as exc:
                log.warning("seed %s skipped: %s", topic.get("slug"), exc)
                continue
            article["_source"] = "seed"
            article["_provider"] = "bundled"
            aff = Affiliate(cfg)
            hero = hero_html(topic.get("keyword", ""), article["title"], cfg.get("images", {}), topic.get("niche", ""))
            html = render_mod.render_html(article, topic, cfg, aff, hero)
            ok, reasons = safety.quality_gate(html, article, cfg, expected_product_count=len(topic.get("items", [])))
            if not ok:
                log.warning("seed %s rejected: %s", topic["slug"], "; ".join(reasons[:3]))
                continue
            render_mod.save_article(article, topic, cfg, aff, hero)
            state.setdefault("generated", []).append(
                {"slug": topic["slug"], "title": article["title"], "template": topic.get("template"),
                 "keyword": topic.get("keyword"), "ts": utcnow_iso(), "source": "seed",
                 "words": safety.word_count(html)}
            )
            state.setdefault("queued_slugs", []).append(topic["slug"])
            state["counters"]["total_generated"] = state["counters"].get("total_generated", 0) + 1
            queued_now += 1
            log.info("  seed article queued: %s", topic["slug"])

    remaining = max(0, count - queued_now)
    made: list[dict] = []
    if remaining:
        if focus == "monitor_arm":
            from focused_topics import monitor_arm_topics
            topics = monitor_arm_topics(state, count=remaining)
            log.info("Focused monitor-arm series: selected %d of %d requested topics.", len(topics), remaining)
        elif focus == "general":
            topics = next_topics(state, count=remaining)
        elif focus == "manual_products":
            topics = manual_product_topics(state, count=remaining)
            log.info("Manual-only mode: selected %d verified catalogue products; no keyword-only fallback.",
                     len(topics))
        elif focus == "mixed":
            schedule_cfg = cfg.get("schedule", {})
            daily_target = max(1, int(schedule_cfg.get("daily_posts", 12)))
            daily_manual = max(0, min(daily_target, int(schedule_cfg.get("manual_posts_per_day", 4))))
            manual_count = min(
                remaining,
                (remaining * daily_manual + daily_target // 2) // daily_target,
            )
            regular_count = max(0, remaining - manual_count)
            manual_topics = manual_product_topics(state, count=manual_count) if manual_count else []
            regular_topics = next_topics(state, count=regular_count) if regular_count else []
            topics = manual_topics + regular_topics
            log.info(
                "Mixed batch plan: requested %d total = %d manual + %d regular; selected %d manual + %d regular.",
                remaining, manual_count, regular_count, len(manual_topics), len(regular_topics),
            )
        else:
            raise ValueError(f"Unsupported content focus: {focus}")
        if not topics:
            log.warning("topic planner returned nothing - check data/keywords.csv and data/products.csv")
        for topic in topics:
            try:
                result = generate_one(cfg, state, topic, mode=mode)
                if result:
                    made.append(result)
            except ProductSelectionError as exc:
                for item in topic.get("items", []):
                    name = str(item.get("display_name") or item.get("name") or "").strip()
                    if name:
                        state.setdefault("keywords_used", {})[name] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                save_state(state)
                log.warning("  product selection skipped %s: %s", topic["slug"], str(exc)[:200])
                continue
            except ProductResolutionError as exc:
                log.warning("  product resolution skipped %s: %s", topic["slug"], str(exc)[:200])
                continue
            except Exception as exc:  # noqa: BLE001 - any failure skips this topic only
                log.error("  failed %s (%s): %s", topic["slug"], type(exc).__name__, str(exc)[:200])
                safety.record_failure(cfg, f"{type(exc).__name__}: {exc}")
                continue
            save_state(state)
    else:
        log.info("seed articles filled today's quota")

    # ---- publish (optional; production path is Apps Script)
    published = 0
    if publish == "blogger" and not dry_run:
        published = _publish_now(cfg, state, made)
    elif publish == "blogger":
        log.info("dry run: skipping Blogger publish")

    max_queue = int(cfg.get("schedule", {}).get("max_queue_size", 60))
    removed = render_mod.prune_queue(max_queue) if not dry_run else 0
    render_mod.rebuild_index(cfg)

    category_cfg = cfg.get("categories") or {}
    if category_cfg.get("enabled"):
        from categories import build_hub, markdown_copy
        build_hub(cfg, state)
        markdown_copy(cfg)

    save_state(state)

    summary = {
        "generated": len(made) + queued_now,
        "published": published,
        "queue_size": len(list(QUEUE_DIR.glob("*.json"))) - 1,
        "pruned": removed,
        "ramp_day": ramp_day,
        "ramp_posts_per_day": count,
        "articles": made,
    }
    log.info("-" * 72)
    log.info("DONE | queued=%d | published=%d | queue size=%d", summary["generated"], published, summary["queue_size"])
    return summary


def _publish_now(cfg: dict, state: dict, made: list[dict]) -> int:
    import os

    from blogger import Blogger

    sa_raw = os.environ.get("BLOGGER_SERVICE_ACCOUNT_JSON")
    blog_id = cfg.get("blog", {}).get("id")
    if not sa_raw or not blog_id or str(blog_id).startswith("PUT_YOUR"):
        log.error("publish=blogger needs BLOGGER_SERVICE_ACCOUNT_JSON env var and blog.id in config.json")
        return 0

    closed, reason = safety.breaker_closed(cfg)
    if closed:
        log.error("REFUSING TO PUBLISH: %s", reason)
        return 0

    client = Blogger(sa_raw, blog_id)
    count = 0
    for item in made:
        allowed, why = safety.rate_ok(cfg)
        if not allowed:
            log.warning("rate limiter: %s", why)
            break
        stem = QUEUE_DIR / item["slug"]
        html = Path(str(stem) + ".html").read_text(encoding="utf-8")
        meta = json.loads(Path(str(stem) + ".json").read_text(encoding="utf-8"))
        try:
            post = client.insert_post(meta["title"], html, meta.get("labels", []), is_draft=False)
            state.setdefault("published", []).append(
                {"slug": item["slug"], "post_id": post.get("id"), "ts": utcnow_iso(),
                 "url": post.get("url"), "title": meta.get("title", ""),
                 "niche": meta.get("niche", ""), "words": meta.get("words", 0),
                 "category_label": meta.get("category_label", "")}
            )
            if item["slug"] in state.get("queued_slugs", []):
                state["queued_slugs"].remove(item["slug"])
            safety.record_success(state)
            count += 1
            log.info("  published: %s", post.get("url"))
        except RuntimeError as exc:
            safety.record_failure(cfg, str(exc))
            log.error("  publish failed: %s", str(exc)[:220])
            break
    return count


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="AutoBlog: generate + queue + publish affiliate reviews")
    parser.add_argument("-n", "--count", default=None,
                        help="articles to generate (empty = the automatic growth ramp)")
    parser.add_argument("--mode", choices=["auto", "ai", "template"], default="auto",
                        help="auto = AI with offline fallback (recommended)")
    parser.add_argument("--publish", choices=["none", "blogger"], default="none")
    parser.add_argument("--dry-run", action="store_true", help="generate only, no state/publish side effects on Blogger")
    parser.add_argument("--no-seed", action="store_true", help="skip the bundled hand-written articles")
    parser.add_argument("--focus", choices=["general", "monitor_arm", "manual_products", "mixed"], default="general",
                        help="optional curated topic focus; monitor_arm produces long-form articles")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--ramp", action="store_true",
                        help="print the current growth-ramp stage and exit")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    def _as_count(value):
        """'' -> None (use the ramp); anything else must be a positive int."""
        text = str(value or "").strip()
        if not text:
            return None
        try:
            n = int(text)
        except ValueError:
            raise SystemExit(f"--count must be a number or empty, got: {value!r}")
        return n if n > 0 else None

    if args.ramp:
        from topic_planner import stats as tp_stats

        cfg = load_config()
        st = load_state()
        n, day, cap = resolve_ramp(cfg, st)
        s = tp_stats()
        print(json.dumps({
            "day": day,
            "posts_per_day": n,
            "hard_cap": cap,
            "ramp_enabled": bool((cfg.get("ramp") or {}).get("enabled")),
            "stages": (cfg.get("ramp") or {}).get("stages", []),
            "keyword_rows": s.get("keyword_rows"),
            "niches": s.get("niches"),
            "years_of_content_at_current_rate": round((s.get("keyword_rows") or 0) / (n * 365), 1) if n else 0,
        }, indent=2))
        return 0

    if args.stats:
        from topic_planner import stats
        print(json.dumps(stats(), indent=2))
        return 0

    run(count=_as_count(args.count), mode=args.mode, publish=args.publish,
        dry_run=args.dry_run, use_seed_first=not args.no_seed, verbose=args.verbose,
        focus=args.focus)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main(sys.argv[1:]))
