#!/usr/bin/env python3
"""Offline tests for the Niche Pursuits-informed Honest Trove review framework."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import review_framework as framework
import ai_writer
import render
import topic_planner


class ReviewFrameworkTests(unittest.TestCase):
    def sample_topic(self):
        return {
            "slug": "northstar-desk-lamp-review",
            "title": "Northstar Desk Lamp Review: What to Check Before Buying",
            "keyword": "Northstar Desk Lamp",
            "primary_query": "Northstar Desk Lamp review and setup questions",
            "template": "review",
            "niche": "home office",
            "family": "desk lamps",
            "items": [{
                "name": "Northstar Desk Lamp",
                "display_name": "Northstar Desk Lamp",
                "asin": "B012345678",
                "verified_product_title": "Northstar Desk Lamp Model NL200",
            }],
        }

    def test_topic_gets_stable_cluster_and_editorial_role(self):
        topic = framework.decorate_topic(self.sample_topic())
        self.assertEqual(topic["cluster_id"], "home-office-desk-lamps")
        self.assertEqual(topic["cluster_role"], "individual-product-review")
        self.assertEqual(topic["search_intent"], "commercial-investigation")
        self.assertTrue(topic["editorial_framework_version"].startswith("honest-trove-review-framework"))
        self.assertTrue(topic["cluster_label"])

    def test_brand_names_override_pack_size_families(self):
        topic = {
            "title": "Dr. Dennis Gross HA Serum Review",
            "keyword": "Dr. Dennis Gross HA Serum 1 oz",
            "template": "review",
            "niche": "beauty & skincare",
            "family": "1 oz",
            "items": [{"name": "Dr. Dennis Gross HA Serum (1 oz)", "display_name": "Dr. Dennis Gross HA Serum (1 oz)"}],
        }
        decorated = framework.decorate_topic(topic)
        self.assertEqual(decorated["cluster_id"], "beauty-skincare-dr-dennis-gross")
        self.assertIn("Dr. Dennis Gross", decorated["cluster_label"])
        self.assertIn("Dr. Dennis Gross", decorated["cluster_terms"])

    def test_alastin_products_share_a_brand_cluster(self):
        topic = {
            "title": "ALASTIN HA Serum Review",
            "keyword": "ALASTIN HA Serum 1 oz",
            "template": "review",
            "niche": "beauty & skincare",
            "family": "1 oz",
            "items": [{"name": "ALASTIN HA IMMERSE Serum", "display_name": "ALASTIN HA IMMERSE Serum"}],
        }
        decorated = framework.decorate_topic(topic)
        self.assertEqual(decorated["cluster_id"], "beauty-skincare-alastin")

    def test_brief_answers_reader_decision_and_feature_to_benefit(self):
        topic = self.sample_topic()
        brief = framework.build_editorial_brief(topic)
        self.assertIn("Northstar Desk Lamp review and setup questions", brief)
        self.assertIn("feature", brief.lower())
        self.assertIn("practical benefit", brief.lower())
        self.assertIn("what to check before buying", brief.lower())
        self.assertIn("3-5 useful FAQs", brief)

    def test_fact_fidelity_rejects_unverified_product_name_and_numeric_spec(self):
        topic = {
            "title": "TV Input Lag Guide",
            "keyword": "tv input lag",
            "items": [{"name": "Generic TV", "display_name": "Generic TV", "verified_product_title": "Generic TV"}],
        }
        article = {
            "title": "TV Input Lag Guide",
            "intro": ["The JARHETUN TV stand supports 55 inches and adds built-in lighting."],
            "sections": [],
            "audience_fit": [],
            "conclusion": [],
            "faq": [],
        }
        problems = ai_writer.validate_topic_fidelity(article, topic)
        self.assertTrue(any("unverified brand/model" in item for item in problems))
        self.assertTrue(any("unverified numeric specification" in item for item in problems))

    def test_fact_fidelity_accepts_supported_brand_and_spec(self):
        topic = {
            "title": "Northstar Desk Lamp Review",
            "keyword": "Northstar Desk Lamp",
            "items": [{
                "name": "Northstar Desk Lamp Model NL200",
                "display_name": "Northstar Desk Lamp",
                "verified_product_title": "Northstar Desk Lamp Model NL200",
                "notes": "The lamp is 12 inches tall and uses a USB-C connection.",
            }],
        }
        article = {
            "title": "Northstar Desk Lamp Review",
            "intro": ["The Northstar Desk Lamp Model NL200 is 12 inches tall and uses USB-C."],
            "sections": [],
            "audience_fit": [],
            "conclusion": [],
            "faq": [],
        }
        self.assertEqual(ai_writer.validate_topic_fidelity(article, topic), [])

    def test_prompt_receives_framework_and_research_caveat(self):
        topic = self.sample_topic()
        topic["tavily_research_notes"] = [{
            "matched_product": "Northstar Desk Lamp Model NL200",
            "source_domain": "northstar.example",
            "source_title": "NL200 official support manual",
            "source_type": "potential-official-or-support-source",
            "facts": "The NL200 supports three adjustable brightness modes.",
        }]
        system, user = ai_writer.build_prompts(topic, {
            "content": {"language": "en", "min_words": 501, "target_words": 700},
        })
        self.assertIn("feature-to-benefit", system)
        self.assertIn("3-5 distinct FAQs", system)
        self.assertIn("EDITORIAL STRATEGY", user)
        self.assertIn("three adjustable brightness modes", user)
        self.assertIn("never proof of Amazon availability", user)
        research_section = user.split("SUPPLEMENTAL VERIFIED RESEARCH NOTES")[1].split("Niche:")[0]
        self.assertNotIn("northstar.example", research_section)
        self.assertIn("three adjustable brightness modes", research_section)

    def test_faq_is_visible_and_external_urls_are_removed_from_answers(self):
        html = render._faq_html({
            "faq": [{
                "q": "What should be checked before installing it?",
                "a": "Check the exact model documentation and compatibility details at https://example.com/manual before installation.",
            }]
        })
        self.assertIn('<section class="faq">', html)
        self.assertIn("Questions Buyers Ask", html)
        self.assertIn("What should be checked before installing it?", html)
        self.assertNotIn("https://example.com", html)
        self.assertNotRegex(html, r"<a\b")

    def test_keyword_variants_are_not_mixed_across_search_intents(self):
        rows = [
            {"keyword": "desk lamp review", "intent": "review"},
            {"keyword": "desk lamp vs floor lamp", "intent": "comparison"},
            {"keyword": "best desk lamps", "intent": "bestof"},
            {"keyword": "how to position a desk lamp", "intent": "guide"},
        ]
        self.assertEqual(
            [row["intent"] for row in topic_planner._variants_for(rows, "review")],
            ["review"],
        )
        self.assertEqual(
            [row["intent"] for row in topic_planner._variants_for(rows, "comparison")],
            ["comparison"],
        )
        self.assertEqual(
            [row["intent"] for row in topic_planner._variants_for(rows, "bestof")],
            ["bestof"],
        )
        self.assertEqual(topic_planner._variants_for(rows, "guide"), [
            {"keyword": "how to position a desk lamp", "intent": "guide"}
        ])

    def test_research_source_manifest_is_metadata_not_post_link_markup(self):
        topic = {"tavily_research_notes": [{
            "matched_product": "Northstar Desk Lamp Model NL200",
            "source_title": "NL200 support manual",
            "source_domain": "northstar.example",
            "source_url": "https://northstar.example/support/nl200",
            "source_type": "potential-official-or-support-source",
        }]}
        manifest = framework.research_source_manifest(topic)
        self.assertEqual(len(manifest), 1)
        self.assertEqual(manifest[0]["source_domain"], "northstar.example")
        self.assertEqual(manifest[0]["source_url"], "https://northstar.example/support/nl200")
        self.assertNotIn("<a", str(manifest).lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
