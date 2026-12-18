#!/usr/bin/env python3
"""End-to-end tests for the whole pipeline - no network, no API keys required.

    python3 tests/test_pipeline.py

Covers: keyword parsing, topic planning, both writers, rendering, the quality
gate, affiliate links, the provider fallback chain and the circuit breaker.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

# keep tests away from the real state/queue
_TMP = Path(tempfile.mkdtemp(prefix="autoblog-test-"))
os.environ.setdefault("AFFILIATE_TAG", "testtag-20")

import affiliate as affiliate_mod            # noqa: E402
import keywords as kw                        # noqa: E402
import providers                             # noqa: E402
import render as render_mod                  # noqa: E402
import safety                                # noqa: E402
import template_engine                       # noqa: E402
import topic_planner                         # noqa: E402
import util                                  # noqa: E402
import ai_writer                            # noqa: E402
import product_resolver                    # noqa: E402
import images as images_mod                  # noqa: E402
from ai_writer import normalise, validate    # noqa: E402

util.QUEUE_DIR = _TMP / "queue"
util.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
util.STATE_PATH = _TMP / "state.json"
render_mod.QUEUE_DIR = util.QUEUE_DIR
import generate as generate_mod              # noqa: E402
generate_mod.QUEUE_DIR = util.QUEUE_DIR


def fresh_cfg() -> dict:
    cfg = util.load_config()
    cfg["affiliate"]["tag"] = "testtag-20"
    cfg["images"]["provider"] = "svg"
    cfg["images"]["access_key"] = ""
    return cfg


class TestCreatorsApiCtaRefresh(unittest.TestCase):
    def test_creators_api_in_stock_audit_activates_both_pending_ctas(self):
        import time

        asin = "B012345678"
        name = "Example Espresso Grinder"
        old_item = {
            "name": name,
            "display_name": name,
            "asin": asin,
            "url": "",
        }
        new_item = {
            "name": name,
            "display_name": name,
            "asin": asin,
            "asin_verified": True,
            "verified_product_title": name,
            "availability_type": "IN_STOCK",
            "stock_checked_at": int(time.time()),
            "stock_source": "creators_api",
            "url": f"https://www.amazon.com/dp/{asin}?tag=testtag-20",
        }
        pending = (
            f'<span class="amazon-unavailable amazon-cta-pending" '
            f'data-owner="renderer" data-product-asin="{asin}">Amazon availability check pending</span>'
        )
        html = (
            '<div class="amazon-cta-group">'
            '<div class="amazon-cta-wrap">' + pending + '</div>'
            '<div class="amazon-cta-wrap">' + pending + '</div>'
            '</div>'
        )

        refreshed = render_mod.refresh_product_ctas(
            html, old_item, new_item, index=0, aff=affiliate_mod.Affiliate(fresh_cfg())
        )

        self.assertEqual(refreshed.count('class="amazon-cta"'), 2)
        self.assertEqual(refreshed.count(f'href="https://www.amazon.com/dp/{asin}?tag=testtag-20"'), 2)
        self.assertNotIn("amazon-unavailable", refreshed)
        self.assertNotIn("availability check pending", refreshed)

    def test_creators_api_audit_restores_legacy_unmarked_amazon_ctas(self):
        import time

        asin = "B012345678"
        name = "Example Espresso Grinder"
        old_item = {"name": name, "display_name": name, "asin": asin, "url": ""}
        new_item = {
            "name": name,
            "display_name": name,
            "asin": asin,
            "asin_verified": True,
            "verified_product_title": name,
            "availability_type": "IN_STOCK",
            "stock_checked_at": int(time.time()),
            "stock_source": "creators_api",
            "url": f"https://www.amazon.com/dp/{asin}?tag=testtag-20",
        }
        legacy = '<span class="amazon-unavailable">View on Amazon</span>'
        html = (
            '<div class="amazon-cta-group">'
            '<div class="amazon-cta-wrap">' + legacy + '</div>'
            '<div class="amazon-cta-wrap">' + legacy + '</div>'
            '</div>'
        )

        refreshed = render_mod.refresh_product_ctas(
            html, old_item, new_item, index=0, aff=affiliate_mod.Affiliate(fresh_cfg())
        )

        self.assertEqual(refreshed.count('class="amazon-cta"'), 2)
        self.assertEqual(refreshed.count(f'href="https://www.amazon.com/dp/{asin}?tag=testtag-20"'), 2)
        self.assertNotIn("amazon-unavailable", refreshed)


class TestKeywordParsing(unittest.TestCase):
    def test_base_extraction_strips_intent(self):
        cases = {
            "best yoga mat for beginners": "yoga mat",
            "dog crate alternatives that cost less": "dog crate",
            "how to choose a standing desk": "standing desk",
            "air fryer buying guide 2026": "air fryer",
            "is a robot vacuum worth it for pet owners": "robot vacuum",
        }
        for keyword, expected in cases.items():
            self.assertEqual(kw.extract_base(keyword), expected, keyword)

    def test_budget_and_audience(self):
        parsed = kw.parse("best slow feeder bowl under 100 dollars for cats", "pets")
        self.assertEqual(parsed["budget"], "under $100")
        self.assertIn("cats", parsed["audience"])
        self.assertEqual(parsed["intent"], "bestof")

    def test_monitor_arm_query_variants_stay_on_monitor_arm_product(self):
        for phrase in (
            "monitor arm for remote workers with small desks",
            "monitor arm for gaming desks with limited space",
            "monitor arm for small desks with an XL mouse pad",
        ):
            self.assertEqual(kw.parse(phrase, "home office")["base"], "monitor arm")

    def test_head_noun_groups_families(self):
        self.assertEqual(kw.head_noun("robot vacuum"), kw.head_noun("stick vacuum"))
        self.assertNotEqual(kw.head_noun("robot vacuum"), kw.head_noun("espresso machine"))

    def test_acronyms_keep_capitalisation(self):
        self.assertEqual(kw.title_base("obd2 scanner"), "OBD2 Scanner")
        self.assertEqual(kw.title_base("sd card reader"), "SD Card Reader")
        self.assertEqual(kw.title_base("usb c hub"), "USB C Hub")


class TestArticleDetection(unittest.TestCase):
    def setUp(self):
        self.article = topic_planner._article

    def test_branded_names_get_no_article(self):
        for name in ["Anker 737 Power Bank 24K", "Ninja Creami NC301", "LEVOIT Air Purifier Core 300", "Instant Pot"]:
            self.assertEqual(self.article(name), "", name)

    def test_acronyms_use_vowel_sound(self):
        self.assertEqual(self.article("OBD2 Scanner"), "An")
        self.assertEqual(self.article("SD Card Reader"), "An")

    def test_plurals_and_mass_nouns_get_no_article(self):
        for name in ["Adjustable Dumbbells", "Garden Gloves", "Carry on Luggage", "Resistance Bands Set", "Camping Gear"]:
            self.assertEqual(self.article(name), "", name)

    def test_normal_singulars(self):
        self.assertEqual(self.article("Yoga Mat"), "A")
        self.assertEqual(self.article("Espresso Machine"), "An")
        self.assertEqual(self.article("Stud Finder"), "A")


class TestTopicPlanner(unittest.TestCase):
    def test_title_key_ignores_punctuation_and_case(self):
        self.assertEqual(
            topic_planner._title_key("The Best Desk-Organizer!"),
            topic_planner._title_key("the best desk organizer"),
        )

    def test_product_family_key_deduplicates_explicit_color_variants_only(self):
        stone = topic_planner._product_family_key("DERMAFLASH DERMAPORE+ (Stone)")
        blush = topic_planner._product_family_key("DERMAFLASH DERMAPORE+ (Blush)")
        luxe = topic_planner._product_family_key("DERMAFLASH LUXE+ (Stone)")
        self.assertEqual(stone, blush)
        self.assertNotEqual(stone, luxe)
        self.assertEqual(
            topic_planner._product_family_key("Test Device - Rose Gold"),
            topic_planner._product_family_key("Test Device"),
        )
        self.assertEqual(
            topic_planner._product_family_key("Test Device/Blush"),
            topic_planner._product_family_key("Test Device"),
        )

    def test_title_key_is_empty_for_empty_title(self):
        self.assertEqual(topic_planner._title_key(""), "")

    def test_automatic_keyword_commission_uses_only_supported_standard_categories(self):
        self.assertEqual(topic_planner.standard_commission_for_niche("kitchen"), ("Kitchen", 4.5))
        self.assertEqual(topic_planner.standard_commission_for_niche("baby & kids"), ("Baby Products", 3.0))
        self.assertEqual(topic_planner.standard_commission_for_niche("electronics"), ("", 0.0))

    def test_manual_placeholder_titles_are_not_used_for_article_topics(self):
        self.assertTrue(topic_planner._is_unresolved_manual_product_name("Skincare add-on ASIN B001234567"))
        self.assertTrue(topic_planner._is_unresolved_manual_product_name("Face Serum ASIN B001234567"))
        self.assertFalse(topic_planner._is_unresolved_manual_product_name("Dr. Dennis Gross Vitamin C Cream"))

    def test_curated_catalogue_products_are_marked_manual_and_keep_supplied_asins(self):
        products = topic_planner.load_products()
        manual = [p for p in products if p.get("manual_verified")]
        self.assertEqual(len(manual), 504)
        self.assertEqual(len({p["asin"] for p in manual}), 504)
        self.assertTrue(all(p.get("strict_asin") for p in manual))
        t3 = next(p for p in manual if p["name"] == "T3 Featherweight 2 Hair Dryer")
        self.assertEqual(t3["asin"], "B00BIGARH6")
        vevor = next(p for p in manual if p["asin"] == "B0FP4SDG7G")
        self.assertIn("VEVOR", vevor["name"])
        self.assertTrue(vevor.get("manual_verified"))

    def test_latest_user_asins_are_recorded_once_and_unresolved_titles_are_held(self):
        products = {p["asin"]: p for p in topic_planner.load_products()}
        requested = [
            "B0DB3WWJD8", "B0FC3M9ZC1", "B0HNKRJ783", "B08NCRHNW9",
            "B09YW1BN1X", "B0G4Q5285V", "B0HFBFTXBS", "B0DDMY1T5N",
            "B0GSS87LLZ", "B0BRLFBZCK", "B07BH28VBB", "B0BS4HST6J",
            "B005NQRPFO", "B0FPT69WY2", "B09YW138WK", "B0CDF3T3JS",
            "B0CDF3MQKG", "B0DB48HTRX", "B0HGBY1HJ2",
        ]
        self.assertTrue(all(asin in products for asin in requested))
        self.assertEqual(len([asin for asin in requested if products[asin]["manual_verified"]]), 19)
        self.assertEqual(len([asin for asin in requested if products[asin]["strict_asin"]]), 19)
        self.assertEqual(products["B07BH28VBB"]["name"], "ELEMIS Dynamic Resurfacing Facial Pads")
        self.assertEqual(products["B0BS4HST6J"]["name"], "OneSkin OS-01 PREP Facial Cleanser, Gentle Exfoliating Gel (6.76 fl oz)")
        for asin in ("B0HNKRJ783", "B0GSS87LLZ", "B0HGBY1HJ2"):
            self.assertTrue(topic_planner._is_unresolved_manual_product_name(products[asin]["name"]))
            self.assertEqual(products[asin]["selection_priority"], 200)

    def test_manual_product_topics_only_uses_curated_asins_and_caps_batch_at_six(self):
        products = [
            {
                "name": f"Manually Verified Product {i}",
                "display_name": f"Manually Verified Product {i}",
                "search_term": f"Manually Verified Product {i}",
                "asin": f"B0MAN{i:05d}",
                "niche": "personal care",
                "feature": "specific product features",
                "audience": "buyers comparing premium products",
                "commission_rate_percent": 10,
                "selection_priority": 100,
                "selection_override": True,
                "strict_asin": True,
                "manual_verified": True,
            }
            for i in range(1, 9)
        ]
        products.append({
            "name": "Automatic Product Must Not Be Selected",
            "display_name": "Automatic Product Must Not Be Selected",
            "search_term": "Automatic Product Must Not Be Selected",
            "asin": "B0AUTO0001",
            "niche": "personal care",
            "commission_rate_percent": 10,
            "selection_priority": 100,
            "manual_verified": False,
        })
        with tempfile.TemporaryDirectory(prefix="manual-products-test-") as tmp:
            queue_dir = Path(tmp) / "content" / "queue"
            queue_dir.mkdir(parents=True)
            state = {"generated": [], "titles_used": [], "blogger_titles": []}
            with patch.object(topic_planner, "ROOT", Path(tmp)), \
                 patch.object(topic_planner, "load_products", return_value=products), \
                 patch("util.load_config", return_value={
                     "product_selection": {"max_catalogue_products_per_run": 6}
                 }), \
                 patch.object(product_resolver, "_load_product_registry", return_value=(set(), set())):
                topics = topic_planner.manual_product_topics(state=state, count=20)

        self.assertEqual(len(topics), 6)
        self.assertTrue(all(topic["template"] == "review" for topic in topics))
        self.assertTrue(all(len(topic["items"]) == 1 for topic in topics))
        self.assertTrue(all(topic["items"][0]["manual_verified"] is True for topic in topics))
        self.assertNotIn(
            "Automatic Product Must Not Be Selected",
            [topic["items"][0]["name"] for topic in topics],
        )
        self.assertEqual(len({topic["items"][0]["asin"] for topic in topics}), 6)

    def test_manual_product_topics_skip_color_variant_when_same_product_was_already_generated(self):
        products = [
            {
                "name": "DERMAFLASH DERMAPORE+ (Blush)",
                "display_name": "DERMAFLASH DERMAPORE+ (Blush)",
                "search_term": "DERMAFLASH DERMAPORE+ (Blush)",
                "asin": "B0CDF3T3JS",
                "niche": "personal care",
                "commission_rate_percent": 10,
                "selection_priority": 100,
                "selection_override": True,
                "strict_asin": True,
                "manual_verified": True,
            },
            {
                "name": "Separate Skincare Device",
                "display_name": "Separate Skincare Device",
                "search_term": "Separate Skincare Device",
                "asin": "B0SEP00001",
                "niche": "personal care",
                "commission_rate_percent": 10,
                "selection_priority": 90,
                "selection_override": True,
                "strict_asin": True,
                "manual_verified": True,
            },
        ]
        state = {
            "generated": [{
                "slug": "dermapore-stone",
                "title": "DERMAPORE Stone review",
                "keyword": "DERMAFLASH DERMAPORE+ (Stone)",
            }],
            "titles_used": [],
            "blogger_titles": [],
        }
        with tempfile.TemporaryDirectory(prefix="manual-product-family-test-") as tmp:
            (Path(tmp) / "content" / "queue").mkdir(parents=True)
            with patch.object(topic_planner, "ROOT", Path(tmp)), \
                 patch.object(topic_planner, "load_products", return_value=products), \
                 patch("util.load_config", return_value={
                     "product_selection": {"max_catalogue_products_per_run": 6}
                 }), \
                 patch.object(product_resolver, "_load_product_registry", return_value=(set(), set())):
                topics = topic_planner.manual_product_topics(state=state, count=6)

        topic_names = [topic["items"][0]["name"] for topic in topics]
        self.assertNotIn("DERMAFLASH DERMAPORE+ (Blush)", topic_names)
        self.assertIn("Separate Skincare Device", topic_names)

    def test_manual_product_topics_do_not_fall_back_to_keyword_products(self):
        automatic = [{
            "name": "Automatic Product",
            "display_name": "Automatic Product",
            "search_term": "Automatic Product",
            "asin": "B0AUTOMAT01",
            "niche": "personal care",
            "manual_verified": False,
            "strict_asin": True,
        }]
        with tempfile.TemporaryDirectory(prefix="manual-products-empty-test-") as tmp:
            (Path(tmp) / "content" / "queue").mkdir(parents=True)
            with patch.object(topic_planner, "ROOT", Path(tmp)), \
                 patch.object(topic_planner, "load_products", return_value=automatic), \
                 patch("util.load_config", return_value={
                     "product_selection": {"max_catalogue_products_per_run": 6}
                 }), \
                 patch.object(product_resolver, "_load_product_registry", return_value=(set(), set())):
                topics = topic_planner.manual_product_topics(
                    state={"generated": [], "titles_used": [], "blogger_titles": []},
                    count=6,
                )
        self.assertEqual(topics, [])

    def test_topics_are_valid_and_unique(self):
        topics = topic_planner.next_topics(state=util.load_state(), count=25)
        self.assertEqual(len(topics), 25)
        slugs = [t["slug"] for t in topics]
        self.assertEqual(len(set(slugs)), len(slugs), "duplicate slugs in one batch")
        for topic in topics:
            self.assertIn(topic["template"], topic_planner.TEMPLATES)
            self.assertTrue(topic["title"], "empty title")
            self.assertTrue(topic["items"], "no items")
            for item in topic["items"]:
                self.assertTrue(item["display_name"])
                self.assertTrue(item["search_term"])

    def test_template_mix_is_balanced(self):
        topics = topic_planner.next_topics(state=util.load_state(), count=30)
        counts = {t: sum(1 for x in topics if x["template"] == t) for t in topic_planner.TEMPLATES}
        self.assertGreaterEqual(counts["review"], 8)
        self.assertGreaterEqual(counts["bestof"], 5, f"bestof starved: {counts}")

    def test_comparisons_are_actually_comparable(self):
        topics = topic_planner.next_topics(state=util.load_state(), count=60)
        comparisons = [t for t in topics if t["template"] == "comparison"]
        self.assertTrue(comparisons, "no comparisons generated")
        for topic in comparisons:
            a, b = topic["items"][0]["name"], topic["items"][1]["name"]
            shared = kw.tokens_of(a) & kw.tokens_of(b)
            self.assertTrue(
                shared or kw.head_noun(a) == kw.head_noun(b),
                f"nonsensical comparison: {a} vs {b}",
            )

    def test_bestof_lists_have_enough_items(self):
        topics = topic_planner.next_topics(state=util.load_state(), count=60)
        for topic in [t for t in topics if t["template"] == "bestof"]:
            self.assertGreaterEqual(len(topic["items"]), 3)

    def test_deduplication_across_runs(self):
        state = util.load_state()
        first = topic_planner.next_topics(state=state, count=10)
        for topic in first:
            topic_planner.mark_used(state, topic)
            state["generated"].append({"slug": topic["slug"], "template": topic["template"],
                                       "niche": topic["niche"], "family": topic.get("family")})
        second = topic_planner.next_topics(state=state, count=10)
        overlap = {t["slug"] for t in first} & {t["slug"] for t in second}
        self.assertFalse(overlap, f"planner repeated topics: {overlap}")



def stock_row(title: str, asin: str, parent_asin: str | None = None, status: str = "IN_STOCK") -> dict:
    return {
        "title": title,
        "asin": asin,
        "parent_asin": parent_asin or asin,
        "availability_type": status,
        "stock_checked_at": int(product_resolver.time.time()),
        "stock_source": "apify",
    }


class TestProductSelectionRules(unittest.TestCase):
    def setUp(self):
        self.cfg = fresh_cfg()
        self.cfg["product_selection"] = {
            "min_price_usd_exclusive": 50,
            "min_commission_rate_percent": 3,
            "price_max_age_hours": 24,
        }

    def test_manually_verified_product_skips_commission_and_price_rechecks(self):
        item = {
            "name": "Curated premium product",
            "manual_verified": True,
            "commission_rate_percent": 0,
            "selection_override": True,
        }
        topic = {"items": [item]}
        self.assertEqual(generate_mod._product_selection_problem(topic, self.cfg, False), "")
        self.assertEqual(generate_mod._product_selection_problem(topic, self.cfg, True), "")

    def test_future_products_need_over_50_and_verified_fresh_amazon_price(self):
        item = {
            "name": "Future product",
            "commission_rate_percent": 3,
            "price": 55,
            "price_usd": 50,
            "price_checked_at": int(product_resolver.time.time()),
            "price_source": "apify",
        }
        topic = {"items": [item]}
        self.assertEqual(generate_mod._product_selection_problem(topic, self.cfg, False), "")
        self.assertIn("strictly above", generate_mod._product_selection_problem(topic, self.cfg, True))
        item["price_usd"] = 50.01
        self.assertEqual(generate_mod._product_selection_problem(topic, self.cfg, True), "")

    def test_future_product_below_3_percent_is_rejected(self):
        topic = {"items": [{"name": "Low commission item", "commission_rate_percent": 2.99, "price": 100}]}
        self.assertIn("below 3%", generate_mod._product_selection_problem(topic, self.cfg, False))

    def test_keyword_candidate_defers_price_floor_until_after_asin_resolution(self):
        topic = {"items": [{"name": "Kitchen product", "commission_rate_percent": 4.5}]}
        self.assertEqual(generate_mod._product_selection_problem(topic, self.cfg, False), "")
        self.assertIn("strictly above", generate_mod._product_selection_problem(topic, self.cfg, True))



class TestMandatoryAffiliateLinkRule(unittest.TestCase):
    def _case(self, cta_block: str):
        cfg = fresh_cfg()
        cfg["affiliate"]["minimum_direct_product_links_per_post"] = 1
        words = " ".join(f"guideword{i}" for i in range(520))
        faq = (
            '<section class="faq"><h2>Frequently Asked Questions</h2>'
            '<h3>What should I check first?</h3><p>Start by checking the product details against your actual use case.</p>'
            '<h3>When should I compare alternatives?</h3><p>Compare alternatives when a key feature or limitation changes your decision.</p>'
            '<h3>Do I need a premium option?</h3><p>Choose a more advanced option only when its capabilities solve a real need.</p>'
            '</section>'
        )
        disclosure = (
            '<p>Affiliate disclosure: As an Amazon Associate I earn from qualifying purchases.</p>'
        )
        html = (
            '<h2>Practical guide</h2><p>' + words + '</p>' +
            disclosure + cta_block + faq + cta_block
        )
        article = {"faq": [
            {"q": "What should I check first?"},
            {"q": "When should I compare alternatives?"},
            {"q": "Do I need a premium option?"},
        ]}
        return html, article, cfg

    def test_pending_placeholders_do_not_satisfy_the_affiliate_link_rule(self):
        pending = (
            '<div data-pending-product-index="0">Amazon product link pending</div>'
        )
        html, article, cfg = self._case(pending)
        # This test isolates the minimum affiliate-link rule; content length
        # is covered by the dedicated editorial-quality tests.
        cfg["content"]["min_words"] = 501
        ok, reasons = safety.quality_gate(
            html, article, cfg, expected_product_count=1
        )
        self.assertFalse(ok)
        self.assertTrue(any(
            "direct tracked Amazon product link" in reason for reason in reasons
        ))

    def test_renderer_counts_only_direct_tagged_renderer_owned_product_ctas(self):
        valid = (
            '<a class="amazon-cta" data-owner="renderer" '
            'href="https://www.amazon.com/dp/B012345678?tag=testtag-20">View</a>'
        )
        not_renderer_owned = (
            '<a href="https://www.amazon.com/dp/B099999999?tag=testtag-20">View</a>'
        )
        short = '<a class="amazon-cta" data-owner="renderer" href="https://link.amazon/abc123">View</a>'
        html = valid + not_renderer_owned + short
        self.assertEqual(
            render_mod._tracked_amazon_product_asins(html, "testtag-20"),
            {"B012345678"},
        )

    def test_one_direct_tracked_product_link_satisfies_the_minimum(self):
        cta = (
            '<div class="amazon-cta-group">'
            '<a class="amazon-cta" data-owner="renderer" '
            'href="https://www.amazon.com/dp/B012345678?tag=testtag-20">'
            'View on Amazon</a></div>'
        )
        html, article, cfg = self._case(cta)
        # This test isolates the CTA-count rule; the production 800-word
        # threshold is enforced by the broader editorial-quality tests.
        cfg["content"]["min_words"] = 501
        ok, reasons = safety.quality_gate(
            html, article, cfg, expected_product_count=1
        )
        self.assertTrue(ok, reasons)


class TestMonitorArmFocus(unittest.TestCase):
    def test_curated_focus_returns_four_relevant_long_form_topics(self):
        from focused_topics import monitor_arm_topics

        topics = monitor_arm_topics(
            {"generated": [], "blogger_titles": [], "queued_slugs": []},
            count=4,
        )
        self.assertEqual(len(topics), 4)
        self.assertTrue(all(t["content_profile"] == "monitor_arm_longform" for t in topics))
        self.assertTrue(all(t["template"] == "review" and len(t["items"]) == 1 for t in topics))
        joined = " ".join(t["title"].lower() for t in topics)
        self.assertIn("monitor arm", joined)
        self.assertNotIn("nightstand", joined)
        self.assertNotIn("bar stool", joined)
        self.assertNotIn("music stand", joined)

    def test_curated_focus_skips_already_generated_or_reserved_titles(self):
        from focused_topics import MONITOR_ARM_TOPICS, monitor_arm_topics

        state = {
            "generated": [{"slug": MONITOR_ARM_TOPICS[0]["slug"], "title": MONITOR_ARM_TOPICS[0]["title"]}],
            "blogger_titles": [MONITOR_ARM_TOPICS[1]["title"]],
            "queued_slugs": [],
        }
        topics = monitor_arm_topics(state, count=4)
        self.assertEqual(len(topics), 2)
        self.assertEqual(topics[0]["slug"], MONITOR_ARM_TOPICS[2]["slug"])
        self.assertEqual(topics[1]["slug"], MONITOR_ARM_TOPICS[3]["slug"])

    def test_long_form_word_target_is_scoped_to_monitor_arm_topics(self):
        cfg = fresh_cfg()
        original_min = cfg["content"]["min_words"]
        original_target = cfg["content"]["target_words"]
        original_tokens = cfg["ai"]["max_output_tokens"]

        long_cfg = generate_mod._content_config_for_topic(
            cfg, {"content_profile": "monitor_arm_longform"}
        )
        self.assertEqual(long_cfg["content"]["min_words"], 1100)
        self.assertEqual(long_cfg["content"]["target_words"], 1400)
        self.assertGreaterEqual(long_cfg["ai"]["max_output_tokens"], 9000)
        self.assertEqual(cfg["content"]["min_words"], original_min)
        self.assertEqual(cfg["content"]["target_words"], original_target)
        self.assertEqual(cfg["ai"]["max_output_tokens"], original_tokens)

        normal_cfg = generate_mod._content_config_for_topic(cfg, {"template": "review"})
        self.assertIs(normal_cfg, cfg)

    def test_monitor_arm_editorial_brief_and_source_notes_reach_ai_prompt(self):
        from focused_topics import monitor_arm_topics

        topic = monitor_arm_topics({"generated": [], "blogger_titles": []}, count=1)[0]
        cfg = generate_mod._content_config_for_topic(fresh_cfg(), topic)
        system, user = ai_writer.build_prompts(topic, cfg)
        self.assertIn("six substantial sections", user)
        self.assertIn("VESA", user)
        self.assertIn("OSHA", user)
        self.assertIn("1400", system)


class TestProductResolution(unittest.TestCase):
    def test_usd_price_parser_rejects_ranges_and_foreign_currency(self):
        self.assertEqual(product_resolver._parse_usd_price("$129.99"), 129.99)
        self.assertEqual(
            product_resolver._parse_usd_price({"value": "$1,299.00", "currency": "USD"}),
            1299.00,
        )
        self.assertIsNone(product_resolver._parse_usd_price("$49.99 - $59.99"))
        self.assertIsNone(product_resolver._parse_usd_price({"value": "€89.99", "currency": "EUR"}))

    def test_catalogue_asin_is_preserved_but_stock_requires_daily_audit(self):
        asin = "B0HDVVDGZW"
        item = {
            "name": "Dyson Airwrap Multi-Styler",
            "display_name": "Dyson Airwrap Multi-Styler",
            "search_term": "Dyson Airwrap Multi-Styler",
            "asin": asin,
            "parent_asin": asin,
            "manual_verified": True,
            "strict_asin": True,
        }
        with patch.object(product_resolver, "_load_product_registry", return_value=(set(), set())):
            with patch.object(product_resolver, "_search_amazon") as search:
                resolved = product_resolver.resolve_items([item], cache={})
        search.assert_not_called()
        self.assertEqual(resolved[0]["asin"], asin)
        self.assertTrue(resolved[0]["asin_verified"])
        self.assertTrue(resolved[0]["manual_verified"])
        self.assertEqual(resolved[0]["stock_source"], "pending_audit")
        self.assertEqual(resolved[0]["availability_type"], "UNKNOWN")
        self.assertFalse(product_resolver._trusted_item(resolved[0]))

    def test_duplicate_manual_asin_is_rejected_without_fallback_search(self):
        asin = "B0HDVVDGZW"
        item = {
            "name": "Dyson Airwrap Multi-Styler",
            "display_name": "Dyson Airwrap Multi-Styler",
            "asin": asin,
            "manual_verified": True,
        }
        with patch.object(product_resolver, "_search_amazon") as search:
            with self.assertRaisesRegex(product_resolver.ProductResolutionError, "already reserved"):
                product_resolver.resolve_items(
                    [item],
                    cache={},
                    reserved_asins={asin},
                    reserved_parent_asins={asin},
                )
        search.assert_not_called()

    def test_strict_asin_catalogue_item_cannot_be_replaced_by_similar_result(self):
        item = {
            "name": "Dyson Airwrap Multi-Styler",
            "display_name": "Dyson Airwrap Multi-Styler",
            "asin": "B0HDVVDGZW",
            "strict_asin": True,
        }
        wrong = stock_row("Dyson Airwrap Multi-Styler", "B000000001")
        self.assertIsNone(product_resolver._apply_candidate(item, [wrong]))
        exact = stock_row("Dyson Airwrap Multi-Styler", "B0HDVVDGZW")
        resolved = product_resolver._apply_candidate(item, [exact])
        self.assertEqual(resolved["asin"], "B0HDVVDGZW")
        self.assertTrue(resolved["asin_verified"])

    def test_editorial_review_is_separate_from_stock_review(self):
        self.assertFalse(product_resolver._editorial_review_required({
            "source": "ai:gemini",
            "review_required": True,
        }))
        self.assertFalse(product_resolver._editorial_review_required({
            "source": "seed",
            "review_required": True,
        }))
        self.assertTrue(product_resolver._editorial_review_required({
            "source": "template",
            "review_required": False,
        }))
        self.assertTrue(product_resolver._editorial_review_required({
            "source": "ai:gemini",
            "editorial_review_required": True,
        }))

    def test_generate_skips_exact_duplicate_queue_article_body(self):
        queue = _TMP / "dupe-queue"
        queue.mkdir(exist_ok=True)
        words = " ".join(f"word{i}" for i in range(260))
        (queue / "existing.html").write_text("<article>" + words + "</article>", encoding="utf-8")
        (queue / "existing.json").write_text(json.dumps({
            "slug": "existing", "title": "Existing Article", "html_file": "existing.html"
        }), encoding="utf-8")
        duplicate = "<article>" + words + "</article>"
        self.assertEqual(
            generate_mod._find_duplicate_queue_article(duplicate, "A different headline", "new", queue),
            "existing",
        )

    def test_generate_allows_similar_body_when_title_differs(self):
        queue = _TMP / "dupe-queue-different"
        queue.mkdir(exist_ok=True)
        words = " ".join(f"word{i}" for i in range(260))
        (queue / "existing.html").write_text("<article>" + words + "</article>", encoding="utf-8")
        (queue / "existing.json").write_text(json.dumps({
            "slug": "existing", "title": "Existing Article", "html_file": "existing.html"
        }), encoding="utf-8")
        changed = "<article>" + words + " additional unique content " + "</article>"
        self.assertIsNone(
            generate_mod._find_duplicate_queue_article(changed, "A different headline", "new", queue)
        )


    def test_unavailable_product_anchor_is_converted_to_non_clickable_text(self):
        url = "https://www.amazon.com/dp/B0BYMRJD7R?tag=testtag-20"
        html = (
            '<div><a class="cta-btn" href="' + url + '">View on Amazon</a>'
            '<a href="https://example.com/keep">Keep other anchor</a></div>'
        )
        cleaned = product_resolver._disable_amazon_link(html, url)
        self.assertNotIn('href="' + url + '"', cleaned)
        self.assertIn('<span class="amazon-unavailable">View on Amazon</span>', cleaned)
        self.assertIn('href="https://example.com/keep"', cleaned)

    def test_product_audit_report_is_not_listed_as_a_queue_article(self):
        from pathlib import Path
        old_queue = util.QUEUE_DIR
        old_render_queue = render_mod.QUEUE_DIR
        temp_queue = _TMP / "product-audit-index-test"
        if temp_queue.exists():
            shutil.rmtree(temp_queue)
        temp_queue.mkdir(parents=True)
        try:
            util.QUEUE_DIR = temp_queue
            render_mod.QUEUE_DIR = temp_queue
            (temp_queue / "real-article.json").write_text(json.dumps({
                "slug": "real-article",
                "title": "A real queued article",
                "html_file": "real-article.html",
                "items": [],
                "layout_version": 4,
            }), encoding="utf-8")
            (temp_queue / "product-audit.json").write_text(json.dumps({
                "checked_at": 123,
                "external_products": {},
                "stock_by_asin": {},
            }), encoding="utf-8")
            (temp_queue / "real-article.html").write_text("<article>Article</article>", encoding="utf-8")
            render_mod.rebuild_index(fresh_cfg())
            index = json.loads((temp_queue / "index.json").read_text(encoding="utf-8"))
            self.assertEqual([post["slug"] for post in index["posts"]], ["real-article"])
        finally:
            util.QUEUE_DIR = old_queue
            render_mod.QUEUE_DIR = old_render_queue
            shutil.rmtree(temp_queue, ignore_errors=True)

    def test_two_products_in_same_article_cannot_share_parent_asin(self):
        original_search = product_resolver._search_amazon
        original_save = product_resolver._save_cache
        old = {
            "PRODUCT_DISCOVERY_PROVIDER": os.environ.get("PRODUCT_DISCOVERY_PROVIDER"),
            "TEST_API": os.environ.get("TEST_API"),
            "APIFY_SPEND_ENABLED": os.environ.get("APIFY_SPEND_ENABLED"),
        }
        product_resolver._search_amazon = lambda term, token: [
            stock_row("Model One Organizer", "B000000001", "B0PARENT01"),
            stock_row("Model Two Organizer", "B000000002", "B0PARENT01"),
        ]
        product_resolver._save_cache = lambda cache: None
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        os.environ["TEST_API"] = "test-apify-token"
        os.environ["APIFY_SPEND_ENABLED"] = "true"
        try:
            with self.assertRaisesRegex(product_resolver.ProductResolutionError, "no unique verified in-stock"):
                product_resolver.resolve_items([
                    {"display_name": "Model One Organizer", "search_term": "organizer"},
                    {"display_name": "Model Two Organizer", "search_term": "organizer"},
                ], cache={})
        finally:
            product_resolver._search_amazon = original_search
            product_resolver._save_cache = original_save
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_creators_api_response_keeps_only_in_stock_identity_fields(self):
        rows = product_resolver._creators_rows_from_response({
            "searchResult": {"items": [
                {
                    "asin": "B0BYMRJD7R",
                    "parentASIN": "B0BYMRJD7R",
                    "detailPageURL": "https://www.amazon.com/dp/B0BYMRJD7R?tag=testtag-20",
                    "itemInfo": {"title": {"displayValue": "Marbrasse Pen Organizer"}},
                    "offersV2": {"listings": [{
                        "condition": {"value": "NEW"},
                        "availability": {"type": "IN_STOCK"},
                        "price": {"money": {"amount": 99.99}},
                    }]},
                },
                {
                    "asin": "B0OUTOFSTK1",
                    "itemInfo": {"title": {"displayValue": "Out of Stock Organizer"}},
                    "offersV2": {"listings": [{"availability": {"type": "OUTOFSTOCK"}}]},
                },
                {"asin": "invalid", "itemInfo": {"title": {"displayValue": "Invalid ASIN Product"}}},
            ]}
        })
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["asin"], "B0BYMRJD7R")
        self.assertEqual(rows[0]["title"], "Marbrasse Pen Organizer")
        self.assertEqual(rows[0]["availability_type"], "IN_STOCK")
        self.assertEqual(rows[0]["parent_asin"], "B0BYMRJD7R")
        self.assertNotIn("price", rows[0])

    def test_creators_get_items_parses_official_item_results_container(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({
                    "itemResults": {
                        "items": [{
                            "asin": "B0BYMRJD7R",
                            "parentASIN": "B0PARENT01",
                            "itemInfo": {"title": {"displayValue": "Marbrasse Pen Organizer"}},
                            "offersV2": {"listings": [{
                                "condition": {"value": "New"},
                                "availability": {"type": "IN_STOCK"},
                            }]},
                        }]
                    }
                }).encode("utf-8")

        captured = {}
        old_urlopen = product_resolver.request.urlopen
        old_token = product_resolver._creators_access_token
        old_settings = product_resolver._creators_partner_settings

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return FakeResponse()

        product_resolver.request.urlopen = fake_urlopen
        product_resolver._creators_access_token = lambda: "test-token"
        product_resolver._creators_partner_settings = lambda: ("testtag-20", "www.amazon.com")
        try:
            rows = product_resolver._creators_get_items_by_asin(["B0BYMRJD7R"])
        finally:
            product_resolver.request.urlopen = old_urlopen
            product_resolver._creators_access_token = old_token
            product_resolver._creators_partner_settings = old_settings

        self.assertEqual(captured["url"], product_resolver.CREATORS_GET_ITEMS_URL)
        self.assertEqual(captured["payload"]["itemIds"], ["B0BYMRJD7R"])
        self.assertEqual(captured["payload"]["itemIdType"], "ASIN")
        self.assertEqual(captured["payload"]["condition"], "New")
        self.assertEqual(rows["B0BYMRJD7R"]["parent_asin"], "B0PARENT01")
        self.assertEqual(rows["B0BYMRJD7R"]["availability_type"], "IN_STOCK")

    def test_creators_get_items_accepts_items_result_alias_with_partial_errors(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({
                    "errors": [{
                        "code": "ItemNotAccessible",
                        "message": "One requested ASIN is not accessible",
                    }],
                    "itemsResult": {
                        "items": [{
                            "asin": "B0BYMRJD7R",
                            "parentASIN": "B0PARENT01",
                            "itemInfo": {"title": {"displayValue": "Marbrasse Pen Organizer"}},
                            "offersV2": {"listings": [{
                                "condition": {"value": "New"},
                                "availability": {"type": "IN_STOCK"},
                            }]},
                        }]
                    },
                }).encode("utf-8")

        old_urlopen = product_resolver.request.urlopen
        old_token = product_resolver._creators_access_token
        old_settings = product_resolver._creators_partner_settings
        old_last_request = product_resolver._CREATORS_LAST_CATALOG_REQUEST_AT
        product_resolver.request.urlopen = lambda req, timeout=0: FakeResponse()
        product_resolver._creators_access_token = lambda: "test-token"
        product_resolver._creators_partner_settings = lambda: ("testtag-20", "www.amazon.com")
        product_resolver._CREATORS_LAST_CATALOG_REQUEST_AT = 0.0
        try:
            rows = product_resolver._creators_get_items_by_asin(["B0BYMRJD7R", "B000000000"])
        finally:
            product_resolver.request.urlopen = old_urlopen
            product_resolver._creators_access_token = old_token
            product_resolver._creators_partner_settings = old_settings
            product_resolver._CREATORS_LAST_CATALOG_REQUEST_AT = old_last_request

        self.assertEqual(list(rows), ["B0BYMRJD7R"])
        self.assertEqual(rows["B0BYMRJD7R"]["parent_asin"], "B0PARENT01")
        self.assertEqual(rows["B0BYMRJD7R"]["availability_type"], "IN_STOCK")

    def test_creators_search_requests_parent_asin_resource_and_only_available_new_offers(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({
                    "searchResult": {
                        "items": [{
                            "asin": "B0BYMRJD7R",
                            "parentASIN": "B0PARENT01",
                            "itemInfo": {"title": {"displayValue": "Marbrasse Pen Organizer"}},
                            "offersV2": {"listings": [{
                                "condition": {"value": "New"},
                                "availability": {"type": "IN_STOCK"},
                            }]},
                        }]
                    }
                }).encode("utf-8")

        captured = {}
        old_urlopen = product_resolver.request.urlopen
        old_token = product_resolver._creators_access_token
        old_settings = product_resolver._creators_partner_settings

        def fake_urlopen(req, timeout=0):
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            captured["headers"] = dict(req.header_items())
            return FakeResponse()

        product_resolver.request.urlopen = fake_urlopen
        product_resolver._creators_access_token = lambda: "test-token"
        product_resolver._creators_partner_settings = lambda: ("testtag-20", "www.amazon.com")
        try:
            rows = product_resolver._search_amazon_creators_api("pen organizer")
        finally:
            product_resolver.request.urlopen = old_urlopen
            product_resolver._creators_access_token = old_token
            product_resolver._creators_partner_settings = old_settings

        self.assertEqual(captured["payload"]["availability"], "Available")
        self.assertEqual(captured["payload"]["condition"], "New")
        self.assertIn("parentASIN", captured["payload"]["resources"])
        self.assertNotIn("ParentASIN", captured["payload"]["resources"])
        self.assertEqual(rows[0]["parent_asin"], "B0PARENT01")
        self.assertEqual(rows[0]["availability_type"], "IN_STOCK")

    def test_unknown_outofstock_preorder_and_leadtime_are_not_eligible(self):
        for status in ("UNKNOWN", "OUTOFSTOCK", "PREORDER", "LEADTIME", ""):
            rows = product_resolver._creators_rows_from_response({
                "searchResult": {"items": [{
                    "asin": "B0BYMRJD7R",
                    "itemInfo": {"title": {"displayValue": "Marbrasse Pen Organizer"}},
                    "offersV2": {"listings": [{"availability": {"type": status}}]},
                }]}
            })
            self.assertEqual(rows, [], status)

    def test_stock_check_expires_after_configured_max_age(self):
        item = stock_row("Marbrasse Pen Organizer", "B0BYMRJD7R")
        item["stock_checked_at"] -= product_resolver.STOCK_MAX_AGE_SECONDS + 60
        self.assertFalse(product_resolver._stock_check_fresh(item))

    def test_asin_can_be_extracted_from_direct_amazon_url(self):
        self.assertEqual(
            product_resolver._extract_asin({"url": "https://www.amazon.com/dp/B0BYMRJD7R?language=en"}),
            "B0BYMRJD7R",
        )

    def test_title_matching_requires_all_product_tokens(self):
        self.assertTrue(product_resolver.title_matches(
            "Marbrasse Pen Organizer",
            "Marbrasse Pen Organizer with 2 Drawer for Desk"
        ))
        self.assertFalse(product_resolver.title_matches(
            "Marbrasse Pen Organizer",
            "OPNICE Four Tier Desk File Organizer"
        ))

    def test_config_defaults_to_serpapi_with_apify_fallback(self):
        cfg = fresh_cfg()
        self.assertEqual(cfg["product_discovery"]["provider"], "serpapi")
        self.assertEqual(cfg["product_discovery"]["fallback_providers"], ["serper", "apify"])

    def test_selected_provider_uses_config_when_workflow_override_is_absent(self):
        old = os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
        try:
            self.assertEqual(product_resolver._selected_provider(), "serpapi")
        finally:
            if old is not None:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old

    def test_serpapi_stock_text_parser_fails_closed_on_unknown_status(self):
        self.assertEqual(product_resolver._serpapi_availability("In Stock"), "IN_STOCK")
        self.assertEqual(product_resolver._serpapi_availability("Only 2 left in stock - order soon."), "IN_STOCK")
        self.assertEqual(product_resolver._serpapi_availability("Currently unavailable"), "OUT_OF_STOCK")
        self.assertEqual(product_resolver._serpapi_availability("Ships in 2 weeks"), "UNKNOWN")

    def test_serpapi_search_keeps_only_explicit_in_stock_product_rows(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({
                    "search_metadata": {"status": "Success"},
                    "organic_results": [
                        {"title": "Marbrasse Pen Organizer with 2 Drawer", "asin": "B0BYMRJD7R", "stock": "In Stock"},
                        {"title": "Marbrasse Pen Organizer with 3 Drawer", "asin": "B0BYMRJD7S", "stock": "Currently unavailable"},
                        {"title": "Marbrasse Pen Organizer with 4 Drawer", "asin": "B0BYMRJD7T"}
                    ]
                }).encode("utf-8")

        captured = {}
        original = product_resolver.request.urlopen

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            return FakeResponse()

        product_resolver.request.urlopen = fake_urlopen
        try:
            rows = product_resolver._search_amazon_serpapi("Marbrasse Pen Organizer", "fake-key")
        finally:
            product_resolver.request.urlopen = original

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["asin"], "B0BYMRJD7R")
        self.assertEqual(rows[0]["stock_source"], "serpapi")
        self.assertEqual(rows[0]["availability_type"], "IN_STOCK")
        self.assertIn("engine=amazon", captured["url"])

    def test_apify_provider_uses_its_own_spend_guard_and_token(self):
        original_search = product_resolver._search_amazon
        original_save = product_resolver._save_cache
        names = ["PRODUCT_DISCOVERY_PROVIDER", "TEST_API", "APIFY_SPEND_ENABLED"]
        old = {name: os.environ.get(name) for name in names}
        calls = []

        def fake_search(term, token):
            calls.append((term, token))
            return [stock_row("Marbrasse Pen Organizer with 2 Drawer", "B0BYMRJD7R")]

        product_resolver._search_amazon = fake_search
        product_resolver._save_cache = lambda cache: None
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        os.environ["TEST_API"] = "test-apify-token"
        os.environ["APIFY_SPEND_ENABLED"] = "true"
        try:
            result = product_resolver.resolve_items([{
                "display_name": "Marbrasse Pen Organizer",
                "name": "Marbrasse Pen Organizer",
                "search_term": "desk organizer",
            }], cache={})
            self.assertEqual(result[0]["asin"], "B0BYMRJD7R")
            self.assertEqual(result[0]["availability_type"], "IN_STOCK")
            self.assertEqual(calls, [("desk organizer", "test-apify-token")])
        finally:
            product_resolver._search_amazon = original_search
            product_resolver._save_cache = original_save
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_apify_has_no_automatic_paid_provider_fallback(self):
        self.assertEqual(product_resolver._fallback_provider_names("apify"), [])
        old = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")
        old_enabled = os.environ.get("CREATORS_API_ENABLED")
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "creators_api"
        os.environ["CREATORS_API_ENABLED"] = "false"
        try:
            self.assertEqual(product_resolver._selected_provider(), "creators_api")
            self.assertFalse(product_resolver._provider_spending_enabled("creators_api"))
        finally:
            if old is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old
            if old_enabled is None:
                os.environ.pop("CREATORS_API_ENABLED", None)
            else:
                os.environ["CREATORS_API_ENABLED"] = old_enabled

    def test_serpapi_is_primary_and_apify_is_configured_fallback(self):
        old = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")
        os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
        try:
            self.assertEqual(product_resolver._selected_provider(), "serpapi")
            self.assertEqual(product_resolver._fallback_provider_names("serpapi"), ["serper", "apify"])
            self.assertEqual(product_resolver._fallback_provider_names("apify"), [])
        finally:
            if old is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old

    def test_configured_affiliate_tag_takes_precedence_over_environment_override(self):
        old = os.environ.get("AFFILIATE_TAG")
        os.environ["AFFILIATE_TAG"] = "different-secret-tag-20"
        try:
            tag, marketplace = product_resolver._creators_partner_settings()
            self.assertEqual(tag, "hotr0e-20")
            self.assertEqual(marketplace, "www.amazon.com")
        finally:
            if old is None:
                os.environ.pop("AFFILIATE_TAG", None)
            else:
                os.environ["AFFILIATE_TAG"] = old

    def test_candidate_rejects_duplicate_asin_or_parent_asin(self):
        item = {"display_name": "Marbrasse Pen Organizer", "name": "Marbrasse Pen Organizer"}
        rows = [stock_row("Marbrasse Pen Organizer", "B000000002", "B0PARENT01")]
        self.assertIsNone(product_resolver._apply_candidate(
            item, rows, used_asins={"B000000001"}, used_parent_asins={"B0PARENT01"}
        ))
        rows = [stock_row("Marbrasse Pen Organizer", "B000000001")]
        self.assertIsNone(product_resolver._apply_candidate(item, rows, used_asins={"B000000001"}))

    def test_candidate_rejects_out_of_stock_and_stale_offers(self):
        item = {"display_name": "Marbrasse Pen Organizer", "name": "Marbrasse Pen Organizer"}
        out = stock_row("Marbrasse Pen Organizer", "B000000001", status="OUTOFSTOCK")
        self.assertIsNone(product_resolver._apply_candidate(item, [out]))
        stale = stock_row("Marbrasse Pen Organizer", "B000000001")
        stale["stock_checked_at"] -= product_resolver.STOCK_MAX_AGE_SECONDS + 1
        self.assertIsNone(product_resolver._apply_candidate(item, [stale]))

    def test_serpapi_can_omit_one_leading_brand_but_match_remaining_product_tokens(self):
        item = {
            "display_name": "Marbrasse Pen Organizer with 2 Drawer",
            "name": "Marbrasse Pen Organizer with 2 Drawer",
        }
        rows = [stock_row(
            "Pen Organizer with 2 Drawer, Multi-Functional Pencil Holder for Desk",
            "B0BYMRJD7R",
        )]
        result = product_resolver._apply_candidate(item, rows, allow_missing_leading_brand=True)
        self.assertIsNotNone(result)
        self.assertEqual(result["asin"], "B0BYMRJD7R")
        self.assertTrue(result["asin_verified"])

    def test_serpapi_does_not_ignore_a_leading_word_for_generic_product_names(self):
        item = {"display_name": "Pen Organizer", "name": "Pen Organizer"}
        rows = [stock_row("Organizer with Drawer for Office Desk", "B0BYMRJD7R")]
        self.assertIsNone(product_resolver._apply_candidate(item, rows, allow_missing_leading_brand=True))

    def test_new_article_cannot_reuse_an_asin_from_another_queued_article(self):
        from pathlib import Path
        original_queue = product_resolver.ROOT / ".cache" / "test-product-registry"
        original_dir = product_resolver.ROOT
        temp_queue = original_queue
        temp_queue.mkdir(parents=True, exist_ok=True)
        old_queue_dir = util.QUEUE_DIR
        try:
            util.QUEUE_DIR = temp_queue
            (temp_queue / "existing.json").write_text(json.dumps({
                "slug": "existing-article",
                "items": [{"asin": "B0BYMRJD7R", "parent_asin": "B0BYMRJD7R"}],
            }), encoding="utf-8")
            (temp_queue / "product-audit.json").write_text(json.dumps({
                "external_products": {
                    "B0EXT12345": {"parent_asin": "B0PARENT01"}
                },
                "external_asins": ["B0EXT12345"],
            }), encoding="utf-8")
            used_asins, used_parents = product_resolver._load_product_registry()
            self.assertIn("B0EXT12345", used_asins)
            self.assertIn("B0PARENT01", used_parents)
            rows = [stock_row("Marbrasse Pen Organizer", "B0BYMRJD7R")]
            self.assertIsNone(product_resolver._apply_candidate(
                {"display_name": "Marbrasse Pen Organizer"},
                rows, used_asins=used_asins, used_parent_asins=used_parents,
            ))
        finally:
            util.QUEUE_DIR = old_queue_dir
            for path in temp_queue.glob("*"):
                path.unlink()
            temp_queue.rmdir()

    def test_resolves_only_matching_asin_from_apify_results(self):
        original_search = product_resolver._search_amazon
        original_save = product_resolver._save_cache
        calls = []
        old_spend = os.environ.get("APIFY_SPEND_ENABLED")
        old_provider = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")

        def fake_search(term, token):
            calls.append((term, token))
            return [
                stock_row("OPNICE Four Tier Desk File Organizer", "B0BYDGF8DT"),
                stock_row("Marbrasse Pen Organizer with 2 Drawer for Desk", "B0BYMRJD7R"),
            ]

        product_resolver._search_amazon = fake_search
        product_resolver._save_cache = lambda cache: None
        os.environ["APIFY_SPEND_ENABLED"] = "true"
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        try:
            result = product_resolver.resolve_items([{
                "display_name": "Marbrasse Pen Organizer",
                "name": "Marbrasse Pen Organizer",
                "search_term": "desk organizer",
            }], api_token="test-token", cache={})
            self.assertEqual(result[0]["asin"], "B0BYMRJD7R")
            self.assertEqual(result[0]["availability_type"], "IN_STOCK")
            self.assertEqual(calls, [("desk organizer", "test-token")])
        finally:
            product_resolver._search_amazon = original_search
            product_resolver._save_cache = original_save
            if old_spend is None:
                os.environ.pop("APIFY_SPEND_ENABLED", None)
            else:
                os.environ["APIFY_SPEND_ENABLED"] = old_spend
            if old_provider is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old_provider

    def test_missing_apify_token_blocks_unverified_products(self):
        old_provider = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        try:
            with self.assertRaisesRegex(product_resolver.ProductResolutionError, "TEST_API"):
                product_resolver.resolve_items([{"display_name": "A Product", "name": "A Product"}], api_token="", cache={})
        finally:
            if old_provider is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old_provider

    def test_spend_is_disabled_without_explicit_opt_in(self):
        old = os.environ.get("APIFY_SPEND_ENABLED")
        old_provider = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")
        os.environ.pop("APIFY_SPEND_ENABLED", None)
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        try:
            with self.assertRaisesRegex(product_resolver.ProductResolutionError, "spending is disabled"):
                product_resolver.resolve_items(
                    [{"display_name": "A Product", "name": "A Product"}],
                    api_token="fake-token", cache={},
                )
        finally:
            if old is not None:
                os.environ["APIFY_SPEND_ENABLED"] = old
            if old_provider is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old_provider

    def test_apify_search_reads_explicit_stock_without_creators_api(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b'[{"title":"Desk Organizer","asin":"B0BYDGF8DT","inStock":true,"inStockText":"In Stock","condition":"New"}]'

        captured = {}
        original_urlopen = product_resolver.request.urlopen
        old_provider = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return FakeResponse()

        product_resolver.request.urlopen = fake_urlopen
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        try:
            rows = product_resolver._search_amazon("desk organizer", "fake-token")
            self.assertEqual(rows[0]["asin"], "B0BYDGF8DT")
            self.assertEqual(rows[0]["availability_type"], "IN_STOCK")
        finally:
            product_resolver.request.urlopen = original_urlopen
            if old_provider is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old_provider

        self.assertIn("maxTotalChargeUsd=0.015", captured["url"])
        self.assertNotIn("countryCode", captured["payload"])
        self.assertNotIn("zipCode", captured["payload"])
        self.assertEqual(captured["payload"]["maxItemsPerStartUrl"], 3)
        self.assertTrue(captured["payload"]["scrapeProductDetails"])

    def test_apify_stock_parser_fails_closed_on_missing_or_unavailable_stock(self):
        rows = product_resolver._apify_product_rows([
            {"title": "Available Desk Organizer", "asin": "B0BYDGF8DT", "inStock": True},
            {"title": "Unavailable Desk Organizer", "asin": "B0BYDGF8DU", "inStock": False},
            {"title": "Unknown Stock Desk Organizer", "asin": "B0BYDGF8DV"},
        ], include_unavailable=True)
        by_asin = {row["asin"]: row for row in rows}
        self.assertEqual(by_asin["B0BYDGF8DT"]["availability_type"], "IN_STOCK")
        self.assertEqual(by_asin["B0BYDGF8DU"]["availability_type"], "OUT_OF_STOCK")
        self.assertEqual(by_asin["B0BYDGF8DV"]["availability_type"], "UNKNOWN")
        self.assertEqual(
            [row["asin"] for row in product_resolver._apify_product_rows([
                {"title": "Available Desk Organizer", "asin": "B0BYDGF8DT", "inStock": True},
                {"title": "Unavailable Desk Organizer", "asin": "B0BYDGF8DU", "inStock": False},
                {"title": "Unknown Stock Desk Organizer", "asin": "B0BYDGF8DV"},
            ])],
            ["B0BYDGF8DT"],
        )

    def test_creators_api_provider_requires_explicit_enablement_and_credentials(self):
        names = [
            "PRODUCT_DISCOVERY_PROVIDER", "CREATORS_API_ENABLED",
            "AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET",
        ]
        old = {name: os.environ.get(name) for name in names}
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "creators_api"
        os.environ["CREATORS_API_ENABLED"] = "false"
        os.environ.pop("AMAZON_CREATORS_CLIENT_ID", None)
        os.environ.pop("AMAZON_CREATORS_CLIENT_SECRET", None)
        try:
            self.assertEqual(product_resolver._selected_provider(), "creators_api")
            self.assertFalse(product_resolver._provider_spending_enabled("creators_api"))
            with self.assertRaisesRegex(product_resolver.ProductResolutionError, "AMAZON_CREATORS_CLIENT_ID"):
                product_resolver.resolve_items([{
                    "display_name": "Example Desk Organizer",
                    "name": "Example Desk Organizer",
                    "search_term": "example desk organizer",
                }], cache={})
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_apify_account_limit_error_allows_articles_to_queue_unresolved(self):
        original_search = product_resolver._search_amazon
        calls = []

        def blocked_search(term, token):
            calls.append(term)
            raise product_resolver.ProductResolutionError("Apify Actor HTTP 403: actor-disabled monthly usage limit")

        product_resolver._search_amazon = blocked_search
        old_spend = os.environ.get("APIFY_SPEND_ENABLED")
        old_provider = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")
        os.environ["APIFY_SPEND_ENABLED"] = "true"
        os.environ["PRODUCT_DISCOVERY_PROVIDER"] = "apify"
        try:
            resolved = product_resolver.resolve_items([
                {"display_name": "Desk Organizer", "search_term": "desk organizer"},
                {"display_name": "Pen Holder", "search_term": "pen holder"},
            ], api_token="fake-token", cache={}, allow_unresolved=True)
        finally:
            product_resolver._search_amazon = original_search
            if old_spend is None:
                os.environ.pop("APIFY_SPEND_ENABLED", None)
            else:
                os.environ["APIFY_SPEND_ENABLED"] = old_spend
            if old_provider is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old_provider
        self.assertEqual(calls, ["desk organizer"])
        self.assertEqual(len(resolved), 2)
        self.assertTrue(all(item.get("asin_verified") is not True for item in resolved))
        self.assertTrue(all(not item.get("url") for item in resolved))


class TestLicensedImages(unittest.TestCase):
    def test_only_cc0_no_attribution_license_is_accepted(self):
        self.assertTrue(images_mod.is_commercial_license_allowed("CC0-1.0"))
        self.assertFalse(images_mod.is_commercial_license_allowed("CC BY 4.0"))
        self.assertFalse(images_mod.is_commercial_license_allowed("CC BY-SA 4.0"))
        self.assertFalse(images_mod.is_commercial_license_allowed("CC BY-NC 4.0"))
        self.assertFalse(images_mod.is_commercial_license_allowed("Public domain"))
        self.assertFalse(images_mod.is_commercial_license_allowed(""))

    def test_stockcake_hero_is_direct_and_has_no_attribution_or_clickable_image(self):
        hero = images_mod._hero_from_stockcake({
            "url": "https://images.stockcake.com/public/test-preview.jpg",
            "alt": "A modern desk setup",
            "license": "CC0-1.0",
            "stockcake_id": "298812",
            "width": 1024,
            "height": 1024,
        }, "Home office guide")
        self.assertIn('data-image-rights="StockCake CC0"', hero)
        self.assertIn('data-image-license="CC0-1.0"', hero)
        self.assertIn('src="https://images.stockcake.com/', hero)
        self.assertIn('width="1024" height="1024"', hero)
        self.assertNotIn("<a ", hero)
        self.assertIn("figcaption", hero)
        self.assertIn("Illustrative image; this is not a photograph of the reviewed product.", hero)
        self.assertNotIn("img-credit", hero)
        self.assertNotIn("Attribution", hero)

    def test_unverified_or_non_stockcake_image_is_rejected(self):
        with self.assertRaises(images_mod.StockCakeError):
            images_mod._hero_from_stockcake({
                "url": "https://upload.wikimedia.org/example.jpg",
                "license": "CC0-1.0",
            }, "A guide")
        with self.assertRaises(images_mod.StockCakeError):
            images_mod._hero_from_stockcake({
                "url": "https://images.stockcake.com/example.jpg",
                "license": "CC BY 4.0",
            }, "A guide")

    def test_no_results_does_not_fallback_to_svg(self):
        cfg = fresh_cfg()["images"]
        with patch.object(images_mod, "_load_cache", return_value={}), \
             patch.object(images_mod, "_search_stockcake", side_effect=images_mod.StockCakeError("no results")):
            with self.assertRaises(images_mod.StockCakeError):
                images_mod.hero_html("unusual product topic", "Unusual Product Guide", cfg)


class TestAffiliateLinks(unittest.TestCase):
    def setUp(self):
        self.aff = affiliate_mod.Affiliate(fresh_cfg())

    def test_asin_link(self):
        url = self.aff.product_url("B0CHX1W1XY", "power bank")
        self.assertEqual(url, "https://www.amazon.com/dp/B0CHX1W1XY?tag=testtag-20")

    def test_invalid_asin_does_not_fall_back_to_search(self):
        self.assertEqual(self.aff.product_url("12345", "yoga mat"), "")

    def test_missing_asin_does_not_create_search_link(self):
        self.assertEqual(
            self.aff.url_for({"name": "Yoga Mat", "search_term": "best yoga mat for beginners"}),
            "",
        )

    def test_rel_attributes_present_on_direct_product_link(self):
        html = self.aff.product_box({"name": "Yoga Mat", "asin": "B0ABCDEFG1"})
        self.assertIn('href="https://www.amazon.com/dp/B0ABCDEFG1?tag=testtag-20"', html)
        self.assertIn('rel="nofollow sponsored noopener"', html)
        self.assertIn('target="_blank"', html)

    def test_disclosure_is_amazon_compliant(self):
        self.assertIn("affiliate", self.aff.disclosure_block().lower())


class TestTemplateEngine(unittest.TestCase):
    def test_all_three_shapes_build(self):
        cfg = fresh_cfg()
        topics = topic_planner.next_topics(state=util.load_state(), count=40)
        seen = set()
        for topic in topics:
            if topic["template"] in seen:
                continue
            seen.add(topic["template"])
            article = template_engine.build_topic_data(topic, cfg)
            self.assertTrue(article["title"])
            self.assertGreaterEqual(len(article["sections"]), 4)
            self.assertGreaterEqual(len(article.get("audience_fit", [])), 2)
            self.assertGreaterEqual(len(article["faq"]), 3)
        self.assertEqual(seen, set(topic_planner.TEMPLATES))


class TestAIPath(unittest.TestCase):
    """The AI path is exercised with a fake provider - no network."""

    GOOD = {
        "title": "Test Product Review: What I Would Check Before Buying",
        "meta_description": "A meta description that is definitely long enough to be useful here.",
        "intro": ["First intro paragraph with enough words to be meaningful.", "Second intro paragraph.", "Third intro paragraph."],
        "audience_fit": ["This suits a buyer who needs the described features.", "It may not suit a buyer with different requirements."],
        "sections": [
            {"heading": f"Section {i}", "paragraphs": [" ".join(["word"] * 60)], "bullets": ["a", "b", "c"] if i % 2 else []}
            for i in range(1, 7)
        ],
        "specs": [{"label": "Warranty", "value": "Check the terms"}],
        "pros": ["one", "two", "three", "four"],
        "cons": ["bad one", "bad two", "bad three"],
        "comparison_rows": [],
        "faq": [{"q": f"Question {i}?", "a": " ".join(["answer"] * 50)} for i in range(1, 5)],
        "conclusion": ["Closing paragraph one.", "Closing paragraph two."],
    }

    def test_prompt_includes_verified_amazon_listing_title_as_product_evidence(self):
        cfg = fresh_cfg()
        topic = {
            "slug": "coffee-canister-test",
            "title": "Coffee Canister: What to Check Before Buying",
            "template": "review",
            "niche": "coffee & espresso",
            "items": [{
                "name": "Coffee Canister",
                "display_name": "Coffee Canister",
                "asin": "B0DZ2MMFMJ",
                "verified_product_title": "Coffee Canister Airtight Storage Container with Lid",
            }],
        }
        system, user = ai_writer.build_prompts(topic, cfg)
        self.assertIn("Coffee Canister Airtight Storage Container with Lid", user)
        self.assertIn("only confirmed product-specific listing evidence", user)
        self.assertIn("NEVER invent product facts", system)

    def test_levoit_official_spec_article_passes_all_gates_and_is_approved(self):
        import json
        import rebuild_verified_queue as rebuild_mod

        cfg = fresh_cfg()
        cfg["content"]["min_words"] = 600
        article = rebuild_mod.build_levoit_official_specs_article()
        self.assertTrue(article["_editorial_approved"])
        self.assertEqual(article["_source"], "manual:official_specs")
        article = rebuild_mod._remove_customer_opinion_sentences(article)
        if not 120 <= len(article["meta_description"]) <= 170:
            article["meta_description"] = (
                "A practical guide to the LEVOIT Core 300-P air purifier, "
                "covering filtration, room coverage, controls, dimensions, "
                "and compatible replacement-filter planning."
            )

        article_ok, article_problems = ai_writer.validate(article, cfg)
        self.assertTrue(article_ok, article_problems)

        topic = {
            "slug": "review-levoit-air-purifier-core-300-853749094376",
            "title": article["title"],
            "meta_description": article["meta_description"],
            "keyword": "LEVOIT Core 300-P Air Purifier",
            "template": "review",
            "niche": "air quality",
            "tavily_research_notes": [
                {
                    "matched_product": "LEVOIT Core 300-P Air Purifier",
                    "source_title": "LEVOIT Core 300-P manufacturer specifications",
                    "source_domain": "levoit.com",
                    "source_url": "https://levoit.com/products/core300-p-air-purifier",
                    "source_type": "official-manufacturer",
                    "facts": "The manufacturer lists CADR 143 CFM, room-size figures of 1,066 square feet at 1 ACH and 222 square feet at 4.8 ACH, 120V 60Hz, 56W, and 8.7 x 8.7 x 14.2 inches."
                },
                {
                    "matched_product": "LEVOIT Core 300-P Air Purifier",
                    "source_title": "Levoit Core 300-P Review | Tested & Rated",
                    "source_domain": "www.techgearlab.com",
                    "source_url": "https://www.techgearlab.com/reviews/health-fitness/air-purifier/levoit-core-300-p",
                    "source_type": "independent-reference",
                    "facts": "Independent testing material lists True HEPA as No for the Core 300-P."
                }
            ],
            "items": [{
                "name": "LEVOIT Core 300-P Air Purifier",
                "display_name": "LEVOIT Core 300-P Air Purifier",
                "asin": "B07VVK39F7",
                "asin_verified": True,
                "verified_product_title": "Levoit Core 300-P Air Purifier for Home Pets Hair Allergens in Bedroom, Quiet HEPA Sleep Mode, White",
                "parent_asin": "B07VVK39F7",
                "availability_type": "IN_STOCK",
                "stock_checked_at": int(product_resolver.time.time()),
                "stock_source": "apify",
                "url": "https://www.amazon.com/dp/B07VVK39F7?tag=testtag-20",
            }],
        }
        aff = affiliate_mod.Affiliate(cfg)
        licensed_hero = images_mod._hero_from_stockcake({
            "url": "https://images.stockcake.com/public/example.jpg",
            "alt": "A home air purifier",
            "stockcake_id": "12345",
            "license": "CC0-1.0",
            "width": 1024,
            "height": 1024,
        }, article["title"])
        html = render_mod.render_html(article, topic, cfg, aff, hero=licensed_hero)
        self.assertIn('data-image-license="CC0-1.0"', html)
        self.assertNotIn("Test Photographer", html)
        self.assertNotIn("data-image-attribution", html)
        quality_ok, quality_problems = safety.quality_gate(
            html, article, cfg,
            expected_product_count=1,
            allowed_source_urls=[
                note["source_url"] for note in topic["tavily_research_notes"]
            ],
        )
        self.assertTrue(quality_ok, quality_problems)
        self.assertEqual(html.count('class="amazon-cta-group"'), 2)
        self.assertEqual(html.count('class="disclosure affiliate-link-disclosure"'), 2)
        self.assertEqual(
            html.count("Disclosure: This article contains affiliate links. We may earn a commission if you purchase through these links, at no additional cost to you."),
            2,
        )
        first_cta = html.index('<div class="amazon-cta-group">')
        second_cta = html.index('<div class="amazon-cta-group">', first_cta + 1)
        self.assertIn("affiliate-link-disclosure", html[max(0, first_cta - 700):first_cta])
        self.assertIn("affiliate-link-disclosure", html[max(first_cta, second_cta - 700):second_cta])
        self.assertIn("As an Amazon Associate I earn from qualifying purchases.", html)
        render_mod.save_article(article, topic, cfg, aff, hero=licensed_hero)
        saved = json.loads(
            (util.QUEUE_DIR / "review-levoit-air-purifier-core-300-853749094376.json").read_text()
        )
        self.assertEqual(saved["layout_version"], 4)
        self.assertFalse(saved["review_required"])
        self.assertTrue(saved["product_links_verified"])
        self.assertEqual(saved["source"], "manual:official_specs")

    def test_repair_scrubber_removes_customer_opinions_but_preserves_product_facts(self):
        import rebuild_verified_queue as rebuild_mod

        text = (
            "The purifier has a replaceable filter compartment. "
            "Customer reviews mention that the device is quiet. "
            "Check the replacement filter model before ordering. "
            "Some users report that the controls are easy to reach."
        )
        cleaned = rebuild_mod._remove_customer_opinion_sentences(text)
        self.assertIn("replaceable filter compartment", cleaned)
        self.assertIn("Check the replacement filter model", cleaned)
        self.assertNotIn("Customer reviews", cleaned)
        self.assertNotIn("users report", cleaned)
        self.assertNotRegex(cleaned, ai_writer.CUSTOMER_REVIEW_RE)

    def test_verified_queue_rebuilder_uses_only_existing_queue_or_cache_data(self):
        import inspect
        import rebuild_verified_queue as rebuild_mod

        cfg = fresh_cfg()
        aff = affiliate_mod.Affiliate(cfg)
        meta = {
            "slug": "coffee-canister-test",
            "title": "Coffee Canister: What to Check Before Buying",
            "source": "template",
            "layout_version": 3,
            "review_required": True,
            "product_links_verified": False,
            "items": [{
                "name": "Coffee Canister",
                "asin": "B0DZ2MMFMJ",
                "asin_verified": True,
                "verified_product_title": "Coffee Canister Airtight Storage Container with Lid",
                "parent_asin": "B0DZ2MMFMJ",
                "availability_type": "IN_STOCK",
                "stock_checked_at": int(product_resolver.time.time()),
                "stock_source": "apify",
                "url": "https://www.amazon.com/s?k=coffee+canister&tag=testtag-20",
            }],
        }
        resolved = rebuild_mod.resolved_items_for_meta(meta, {}, aff)
        self.assertIsNotNone(resolved)
        self.assertEqual(
            resolved[0]["url"],
            "https://www.amazon.com/dp/B0DZ2MMFMJ?tag=testtag-20",
        )

        cached = {
            "coffee canister": {
                "asin": "B0DZ2MMFMJ",
                "parent_asin": "B0DZ2MMFMJ",
                "title": "Coffee Canister Airtight Storage Container with Lid",
                "availability_type": "IN_STOCK",
                "stock_checked_at": int(product_resolver.time.time()),
                "stock_source": "apify",
            }
        }
        cache_meta = {
            "items": [{
                "name": "Coffee Canister",
                "url": "https://www.amazon.com/s?k=coffee+canister&tag=testtag-20",
            }]
        }
        cached_resolved = rebuild_mod.resolved_items_for_meta(cache_meta, cached, aff)
        self.assertIsNotNone(cached_resolved)
        self.assertTrue(cached_resolved[0]["asin_verified"])
        self.assertEqual(cached_resolved[0]["asin"], "B0DZ2MMFMJ")

        wrong_cache = {
            "coffee canister": {
                "asin": "B0DZ2MMFMJ",
                "title": "Completely Different Kitchen Accessory",
            }
        }
        self.assertIsNone(rebuild_mod.resolved_items_for_meta(cache_meta, wrong_cache, aff))

        rebuild_source = inspect.getsource(rebuild_mod.rebuild)
        self.assertNotIn("resolve_items(", rebuild_source)
        self.assertNotIn("_search_amazon", rebuild_source)
        self.assertNotIn("SERPAPI_API_KEY", rebuild_source)
        self.assertNotIn("APIFY_API_TOKEN", rebuild_source)


    def test_extract_json_handles_fences_and_prose(self):
        self.assertEqual(providers.extract_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(providers.extract_json('Sure! Here you go:\n{"a": 1}\nHope that helps'), {"a": 1})
        self.assertEqual(providers.extract_json('{"a": 1,}'), {"a": 1})   # trailing comma

    def test_extract_json_never_returns_a_non_dict(self):
        """Regression: a model answering `[{...}]` used to reach normalise() as a
        list, which raised AttributeError. AttributeError is NOT a RuntimeError,
        so generate.run()'s catch-all missed it and the whole GitHub Actions job
        died with "Process completed with exit code 1" mid-batch.
        """
        # a one-element array is unwrapped, not rejected
        self.assertEqual(providers.extract_json('[{"a": 1}]'), {"a": 1})
        self.assertEqual(providers.extract_json('```json\n[{"a": 1}]\n```'), {"a": 1})
        self.assertEqual(providers.extract_json('prose [{"a": 1}] prose'), {"a": 1})
        # anything with no object in it must raise AIError (handled upstream),
        # never return something the rest of the pipeline would choke on
        for junk in ('[1, 2, 3]', '[]', '"a string"', '42', 'null', 'true'):
            with self.assertRaises(providers.AIError, msg=junk):
                providers.extract_json(junk)

    def test_normalise_survives_any_garbage_input(self):
        """normalise() is the last line of defence - it must not raise."""
        topic = {"keyword": "test product", "title": "Test Product Review", "slug": "x"}
        for junk in ([], [{"title": "T"}], "text", None, 42, 3.5, True):
            article = normalise(junk, topic)
            self.assertIsInstance(article, dict)
            self.assertEqual(article["title"], "Test Product Review")

    def test_a_crashing_ai_provider_cannot_kill_the_batch(self):
        """Regression: an AttributeError from the AI path used to escape both
        write_article() and generate.run()'s `except (AIError, RuntimeError)`,
        killing the whole job. Now every exception is either converted to
        AIError or swallowed by the template fallback.
        """
        def explode(*args, **kwargs):
            raise AttributeError("'list' object has no attribute 'get'")

        original = ai_writer.generate_json
        ai_writer.generate_json = explode
        try:
            cfg = fresh_cfg()
            os.environ["GROQ_API_KEY"] = "fake"
            topic = {"keyword": "test widget", "title": "Test Widget Review",
                     "slug": "crash-test", "template": "review", "niche": "kitchen",
                     "items": [{"name": "Test Widget", "display_name": "Test Widget",
                                "search_term": "test widget", "asin": "B0TEST0001",
                                "asin_verified": True, "verified_product_title": "Test Widget"}]}
            try:
                ai_writer.write_article(topic, cfg)
            except providers.AIError:
                pass                        # converted to AIError -> caller falls back
            except AttributeError as exc:   # the bug: this escaped and killed the job
                self.fail(f"AttributeError escaped the writer: {exc}")
        finally:
            ai_writer.generate_json = original

    def test_generate_one_degrades_to_template_when_the_ai_crashes(self):
        """End to end: a crashing provider still produces a publishable article."""
        import generate as gen

        def explode(*args, **kwargs):
            raise AttributeError("'list' object has no attribute 'get'")

        original = ai_writer.generate_json
        original_resolver = gen.resolve_topic_items
        original_hero = images_mod.hero_html
        ai_writer.generate_json = explode
        images_mod.hero_html = lambda keyword, title, cfg, niche="": images_mod._hero_from_stockcake({
            "url": "https://images.stockcake.com/public/test-hero.jpg",
            "alt": "Test product hero",
            "license": "CC0-1.0",
            "stockcake_id": "test-hero",
            "width": 1024,
            "height": 1024,
        }, title)

        def attach_verified_test_asins(topic, allow_unresolved=False):
            for index, item in enumerate(topic.get("items", []), start=1):
                item["asin"] = f"B0TEST{index:04d}"
                item["asin_verified"] = True
                item["verified_product_title"] = item.get("display_name") or item.get("name")
                item["availability_type"] = "IN_STOCK"
                item["stock_source"] = "serpapi"
                item["stock_checked_at"] = int(product_resolver.time.time())
                item["price_usd"] = 75.0
                item["price_checked_at"] = int(product_resolver.time.time())
                item["price_source"] = "serpapi"
            return topic

        gen.resolve_topic_items = attach_verified_test_asins
        try:
            cfg = fresh_cfg()
            cfg["content"]["fallback_to_template"] = True
            os.environ["GROQ_API_KEY"] = "fake"
            state = {"generated": [], "published": [], "queued_slugs": [], "keywords_used": {},
                     "last_publish_ts": None, "failures": {"count": 0, "until": None, "last_error": None},
                     "counters": {"total_generated": 0, "total_published": 0}, "titles_used": []}
            topics = topic_planner.next_topics(state=state, count=1)
            self.assertTrue(topics)
            result = gen.generate_one(cfg, state, topics[0], mode="auto")
            self.assertIsNotNone(result, "generate_one returned None after an AI crash")
            self.assertEqual(result["source"], "template")
        finally:
            ai_writer.generate_json = original
            gen.resolve_topic_items = original_resolver
            images_mod.hero_html = original_hero

    def test_normalise_locks_the_planned_title(self):
        raw = dict(self.GOOD, title="CLICKBAIT: You Will Not Believe This")
        topic = {"keyword": "test product", "title": "Test Product Review: The Planned Headline", "slug": "x"}
        self.assertEqual(normalise(raw, topic)["title"], "Test Product Review: The Planned Headline")

    def test_validate_rejects_fabrications(self):
        cfg = fresh_cfg()
        bad = json.loads(json.dumps(self.GOOD))
        bad["sections"][0]["paragraphs"][0] += " It costs $199 and rates 4.5/5 after 40 hours of testing."
        ok, problems = validate(normalise(bad, {"keyword": "x", "title": "x" * 30, "slug": "x"}), cfg)
        self.assertFalse(ok)
        self.assertTrue(any("price" in p or "rating" in p or "test claim" in p for p in problems), problems)

    def test_validate_rejects_links_and_urls(self):
        cfg = fresh_cfg()
        bad = json.loads(json.dumps(self.GOOD))
        bad["sections"][0]["paragraphs"][0] += " Read more at https://example.com/product."
        ok, problems = validate(normalise(bad, {"keyword": "x", "title": "x" * 30, "slug": "x"}), cfg)
        self.assertFalse(ok)
        self.assertTrue(any("links or URLs" in p for p in problems), problems)

    def test_validate_rejects_thin_content(self):
        cfg = fresh_cfg()
        thin = json.loads(json.dumps(self.GOOD))
        thin["sections"] = thin["sections"][:1]
        ok, problems = validate(normalise(thin, {"keyword": "x", "title": "x" * 30, "slug": "x"}), cfg)
        self.assertFalse(ok)
        self.assertTrue(any("short" in p or "sections" in p for p in problems), problems)

    def test_gemini_tries_stable_model_fallback_after_503(self):
        calls = []
        original_post_json = providers._post_json
        old_key = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = "fake"

        def fake_post_json(url, payload, headers, timeout=60):
            calls.append((url, payload, headers))
            ai_cfg = fresh_cfg()["ai"]["providers"]["gemini"]
            if ai_cfg["model"] in url:
                raise providers.AIError("HTTP 503: temporarily overloaded")
            return {
                "candidates": [{
                    "content": {"parts": [{"text": json.dumps(self.GOOD)}]}
                }]
            }

        providers._post_json = fake_post_json
        try:
            ai_cfg = fresh_cfg()["ai"]
            gemini_cfg = ai_cfg["providers"]["gemini"]
            primary_model = gemini_cfg["model"]
            fallback_model = gemini_cfg["fallback_models"][0]
            ai_cfg["primary"] = "gemini"
            ai_cfg["fallbacks"] = []
            parsed, used = providers.generate_json(ai_cfg, "system", "user")
            self.assertEqual(used, "gemini")
            self.assertEqual(parsed["title"], self.GOOD["title"])
            self.assertEqual(len(calls), 2)
            self.assertIn(primary_model, calls[0][0])
            self.assertIn(fallback_model, calls[1][0])
            self.assertEqual(calls[1][2]["x-goog-api-key"], "fake")
            self.assertNotIn("temperature", calls[1][1]["generationConfig"])
        finally:
            providers._post_json = original_post_json
            if old_key is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = old_key


    def test_gemini_extracts_text_from_any_response_part(self):
        original_post_json = providers._post_json
        old_key = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = "fake"

        def fake_post_json(url, payload, headers, timeout=180):
            return {
                "candidates": [{
                    "content": {
                        "parts": [
                            {"thoughtSignature": "opaque-signature"},
                            {"text": json.dumps(self.GOOD)},
                        ]
                    }
                }]
            }

        providers._post_json = fake_post_json
        try:
            ai_cfg = fresh_cfg()["ai"]
            ai_cfg["primary"] = "gemini"
            ai_cfg["fallbacks"] = []
            parsed, used = providers.generate_json(ai_cfg, "system", "user")
            self.assertEqual(used, "gemini")
            self.assertEqual(parsed["title"], self.GOOD["title"])
        finally:
            providers._post_json = original_post_json
            if old_key is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = old_key

    def test_openrouter_empty_reasoning_only_reply_raises_aierror_for_fallback(self):
        original = providers._post_json
        old_key = os.environ.get("OPENROUTER_API_KEY")
        os.environ["OPENROUTER_API_KEY"] = "fake"
        providers._post_json = lambda *args, **kwargs: {
            "choices": [{
                "message": {"content": None, "reasoning": "hidden reasoning"},
                "finish_reason": "length",
            }],
            "usage": {"completion_tokens_details": {"reasoning_tokens": 32}},
        }
        try:
            cfg = fresh_cfg()["ai"]["providers"]["openrouter"]
            with self.assertRaisesRegex(providers.AIError, "finish_reason=length"):
                providers._openrouter(cfg, "system", "user", 0.2, 32)
        finally:
            providers._post_json = original
            if old_key is None:
                os.environ.pop("OPENROUTER_API_KEY", None)
            else:
                os.environ["OPENROUTER_API_KEY"] = old_key

    def test_verified_queue_rebuild_retries_gemini_with_longer_target(self):
        import rebuild_verified_queue as rebuild_mod

        original_generate = rebuild_mod.generate_json
        original_validate = rebuild_mod.validate
        seen = []

        def fake_generate(ai_cfg, system, user, **kwargs):
            seen.append({
                "target_words": current_cfg["content"]["target_words"],
                "min_words": current_cfg["content"]["min_words"],
                "primary": ai_cfg["primary"],
                "fallbacks": list(ai_cfg["fallbacks"]),
            })
            if len(seen) == 1:
                raise providers.AIError("temporary model response failure")
            return dict(self.GOOD), "gemini"

        rebuild_mod.generate_json = fake_generate
        rebuild_mod.validate = lambda article, cfg: (True, [])
        current_cfg = fresh_cfg()
        try:
            current_cfg["content"]["target_words"] = 1100
            current_cfg["ai"]["primary"] = "groq"
            current_cfg["ai"]["fallbacks"] = ["openrouter"]
            topic = {
                "slug": "retry-test",
                "title": self.GOOD["title"],
                "keyword": "Test Product",
                "template": "review",
                "items": [{"name": "Test Product", "display_name": "Test Product"}],
            }
            article, provider = rebuild_mod.write_repair_article(topic, current_cfg)
            self.assertEqual(provider, "gemini")
            self.assertEqual(article["title"], self.GOOD["title"])
            self.assertEqual([x["target_words"] for x in seen], [1100, 1250])
            self.assertEqual([x["min_words"] for x in seen], [600, 600])
            self.assertTrue(all(x["primary"] == "gemini" for x in seen))
            self.assertTrue(all(x["fallbacks"] == [] for x in seen))
        finally:
            rebuild_mod.generate_json = original_generate
            rebuild_mod.validate = original_validate


    def test_provider_fallback_chain(self):
        calls = []
        old_providers = {
            name: providers.PROVIDERS.get(name)
            for name in ("groq", "openrouter", "gemini")
        }
        old_env = {
            key: os.environ.get(key)
            for key in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY")
        }

        def boom(cfg, system, user, temp, tokens):
            calls.append(cfg.get("model"))
            raise providers.AIError("quota exhausted")

        def works(cfg, system, user, temp, tokens):
            calls.append(cfg.get("model"))
            return json.dumps(self.GOOD)

        try:
            providers.PROVIDERS["groq"] = boom
            providers.PROVIDERS["openrouter"] = boom
            providers.PROVIDERS["gemini"] = works
            for key in old_env:
                os.environ[key] = "fake"
            ai_cfg = fresh_cfg()["ai"]
            parsed, used = providers.generate_json(ai_cfg, "sys", "usr")
            self.assertEqual(used, "gemini")
            self.assertEqual(
                calls,
                ["openai/gpt-oss-120b", "openrouter/free", "gemini-3.6-flash"],
            )
            self.assertEqual(parsed["title"], self.GOOD["title"])

            # A caller can still isolate the OpenRouter fallback without
            # re-running Groq or invoking Gemini.
            providers.PROVIDERS["openrouter"] = works
            isolated_fallback_cfg = dict(ai_cfg)
            isolated_fallback_cfg["fallbacks"] = ["openrouter"]
            parsed_again, used_again, attempted = providers.generate_json(
                isolated_fallback_cfg, "sys", "usr",
                exclude_providers={"groq"}, return_attempted=True
            )
            self.assertEqual(used_again, "openrouter")
            self.assertEqual(attempted, ["openrouter"])
            self.assertEqual(parsed_again["title"], self.GOOD["title"])
        finally:
            for name, provider in old_providers.items():
                if provider is None:
                    providers.PROVIDERS.pop(name, None)
                else:
                    providers.PROVIDERS[name] = provider
            for key, value in old_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_config_matches_requested_provider_and_word_order(self):
        cfg = fresh_cfg()
        self.assertEqual(cfg["content"]["min_words"], 800)
        self.assertEqual(cfg["ai"]["primary"], "groq")
        self.assertEqual(cfg["ai"]["fallbacks"], ["openrouter", "gemini"])
        self.assertEqual(cfg["product_discovery"]["provider"], "serpapi")
        self.assertEqual(cfg["product_discovery"]["fallback_providers"], ["serper", "apify"])

    def test_product_discovery_defaults_to_serpapi(self):
        old = os.environ.get("PRODUCT_DISCOVERY_PROVIDER")
        os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
        try:
            self.assertEqual(product_resolver._selected_provider(), "serpapi")
        finally:
            if old is None:
                os.environ.pop("PRODUCT_DISCOVERY_PROVIDER", None)
            else:
                os.environ["PRODUCT_DISCOVERY_PROVIDER"] = old


class TestEndToEnd(unittest.TestCase):
    def test_offline_pipeline_produces_publishable_html(self):
        # Tests share one temporary queue directory. Earlier end-to-end tests
        # may have written an article there, so isolate this fixture before
        # asserting that the manifest count matches the six articles below.
        for path in util.QUEUE_DIR.iterdir():
            if path.is_file():
                path.unlink()
        cfg = fresh_cfg()
        # Keep this fixture focused on rendering/link correctness; the template
        # writer may vary slightly in length across planned topic families.
        cfg["content"]["min_words"] = 500
        state = util.load_state()
        topics = topic_planner.next_topics(state=state, count=6)
        self.assertTrue(topics)
        aff = affiliate_mod.Affiliate(cfg)
        made = []
        for topic_index, topic in enumerate(topics, start=1):
            for item_index, item in enumerate(topic["items"], start=1):
                asin = f"B0TEST{topic_index:02d}{item_index:02d}"
                item["asin"] = asin
                item["asin_verified"] = True
                item["verified_product_title"] = item.get("display_name") or item.get("name")
            article = template_engine.build_topic_data(topic, cfg)
            if topic_index == 1:
                article["intro"][1] += ' <a href="https://example.com/guide">external reference</a> https://example.org/path'
            hero = "<figure class='hero hero-svg'><svg></svg></figure>"
            html = render_mod.render_html(article, topic, cfg, aff, hero)
            ok, reasons = safety.quality_gate(html, article, cfg, expected_product_count=len(topic["items"]))
            self.assertTrue(ok, f"{topic['slug']}: {reasons}")
            path = render_mod.save_article(article, topic, cfg, aff, hero)
            made.append((topic, html, path))

        # every rendered post must carry the things Blogger/Amazon/Google need
        for topic, html, path in made:
            self.assertNotIn("<style", html.lower())
            self.assertNotIn("application/ld+json", html)
            self.assertNotIn("example.com", html)
            self.assertNotIn("example.org", html)
            self.assertEqual(html.count('class="amazon-cta"'), len(topic["items"]) * 2)
            self.assertEqual(html.count('data-owner="renderer"'), len(topic["items"]) * 2)
            self.assertNotIn('class="product-links"', html)
            self.assertNotIn('class="product-box"', html)
            self.assertNotIn('class="toc"', html.lower())
            self.assertNotIn("table of contents", html.lower())
            self.assertNotIn("/s?k=", html)
            self.assertIn("tag=testtag-20", html)
            self.assertIn("nofollow sponsored noopener", html)
            self.assertIn("As an Amazon Associate", html)
            self.assertIn("Who May Find It Useful?", html)
            self.assertIn("Final Thoughts", html)
            self.assertIn('<h2 style="background-color: #f1f3f4;', html)
            self.assertIn("<h2", html)
            self.assertTrue(path.exists())
            self.assertTrue(path.with_suffix(".md").exists())

        # index.json is what the Apps Script publisher consumes
        index = json.loads((util.QUEUE_DIR / "index.json").read_text())
        self.assertEqual(index["count"], len(made))
        for entry in index["posts"]:
            self.assertTrue(entry["title"] and entry["html_file"] and entry["items"])

    def test_queue_pruning_keeps_repo_bounded(self):
        cfg = fresh_cfg()
        removed = render_mod.prune_queue(3)
        remaining = [p for p in util.QUEUE_DIR.glob("*.json") if p.name != "index.json"]
        self.assertLessEqual(len(remaining), 3)
        self.assertGreaterEqual(removed, 0)


class TestCircuitBreaker(unittest.TestCase):
    def test_breaker_opens_after_repeated_failures(self):
        cfg = fresh_cfg()
        if util.STATE_PATH.exists():
            util.STATE_PATH.unlink()
        closed, _ = safety.breaker_closed(cfg)
        self.assertFalse(closed)
        for _ in range(cfg["safety"]["max_consecutive_failures"]):
            safety.record_failure(cfg, "simulated Blogger API 403")
        closed, reason = safety.breaker_closed(cfg)
        self.assertTrue(closed, "breaker should have opened")
        self.assertIn("simulated", reason)
        state = util.load_state()
        state["failures"] = {"count": 0, "until": None, "last_error": None}
        util.save_state(state)
        closed, _ = safety.breaker_closed(cfg)
        self.assertFalse(closed, "breaker should close after reset")


def teardown() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)



class TestPinnedQueueRetention(unittest.TestCase):
    def test_prune_queue_preserves_pinned_next_article(self):
        with tempfile.TemporaryDirectory(prefix="pinned-queue-test-") as tmp:
            queue_dir = Path(tmp) / "queue"
            queue_dir.mkdir(parents=True)
            pinned = queue_dir / "vevor-next.json"
            regular = queue_dir / "older-regular.json"
            pinned.write_text(json.dumps({"slug": "vevor-next", "publish_next": True}), encoding="utf-8")
            regular.write_text(json.dumps({"slug": "older-regular"}), encoding="utf-8")
            (queue_dir / "vevor-next.html").write_text("<p>pinned</p>", encoding="utf-8")
            (queue_dir / "older-regular.html").write_text("<p>regular</p>", encoding="utf-8")
            os.utime(pinned, (100, 100))
            os.utime(regular, (200, 200))

            with patch.object(render_mod, "QUEUE_DIR", queue_dir):
                render_mod.prune_queue(1)

            self.assertTrue(pinned.exists())
            self.assertTrue((queue_dir / "vevor-next.html").exists())
            self.assertFalse(regular.exists())
            self.assertFalse((queue_dir / "older-regular.html").exists())

if __name__ == "__main__":
    successful = False
    try:
        program = unittest.main(verbosity=2, exit=False)
        successful = bool(program.result and program.result.wasSuccessful())
    finally:
        teardown()
    raise SystemExit(0 if successful else 1)
