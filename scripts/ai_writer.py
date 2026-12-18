"""AI writer: prompts, validation and normalisation of model output.

The prompt is engineered for one thing above all: output that is *publishable
without a human reading it*. That means:

  * strict JSON schema (so parsing never fails silently)
  * the headline is assigned by the planner, not invented by the model - that is
    what stops 300 posts from sharing one title formula
  * explicit bans on fabricated prices, ratings, fake lab data and hype words
  * practical, evidence-based buyer guidance without fabricated product claims
"""
from __future__ import annotations

import json
import os
import random
import re
from urllib import error, request
from urllib.parse import urlparse

from providers import AIError, available_providers, generate_json
from review_framework import build_editorial_brief
from util import log

REQUIRED_FIELDS = ("title", "intro", "sections", "audience_fit", "conclusion", "faq")


TAVILY_SEARCH_URL = "https://api.tavily.com/search"
TAVILY_HARD_CALLS_PER_RUN = 3
_TAVILY_CALLS_THIS_RUN = 0
_TAVILY_MARKETPLACE_DOMAINS = (
    "amazon.", "desertcart.", "ubuy.", "walmart.", "ebay.", "bestbuy.",
    "target.", "homedepot.", "lowes.", "newegg.", "aliexpress.", "temu.",
    "etsy.", "costco.", "wayfair.",
)
_TAVILY_AVAILABILITY_RE = re.compile(
    r"\b(?:in stock|out of stock|currently unavailable|sold out|available now|"
    r"add to cart|buy now|ready to ship)\b", re.I
)
_TAVILY_PRICE_RE = re.compile(r"(?<![\w.])(?:\$|USD\s?)\s?[\d,]+(?:\.\d{1,2})?", re.I)
_TAVILY_MODEL_RE = re.compile(r"\b(?=[A-Z0-9-]{3,}\b)(?=[A-Z0-9-]*\d)[A-Z0-9-]+\b", re.I)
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



def attach_tavily_research(topic: dict) -> int:
    """Attach bounded, non-marketplace research notes; never verifies Amazon stock."""
    global _TAVILY_CALLS_THIS_RUN
    api_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not api_key:
        return 0
    if _TAVILY_CALLS_THIS_RUN >= min(
        TAVILY_HARD_CALLS_PER_RUN,
        max(0, int(os.environ.get("TAVILY_MAX_RESEARCH_CALLS_PER_RUN", "3"))),
    ):
        return 0

    items = topic.get("items") or []
    identities = []
    for item in items:
        if not isinstance(item, dict):
            continue
        # Search with the verified listing identity and the exact catalogue name
        # separately; some official manuals use the brand/model but omit the
        # full Amazon listing title.
        for raw_identity in (
            item.get("verified_product_title"),
            item.get("display_name"),
            item.get("name"),
        ):
            identity = str(raw_identity or "").strip()
            if identity and identity.casefold() not in {value.casefold() for value in identities}:
                identities.append(identity)
    if not identities:
        return 0

    query = (
        "official manufacturer specifications and support manual; independent expert product review, "
        "comparative testing, technical analysis and buyer guide for the exact product model: "
        + " ; ".join(identities[:4])
    )
    payload = {
        "query": query[:900],
        "search_depth": "basic",
        "topic": "general",
        "max_results": 8,
        "include_answer": False,
        "include_raw_content": True,
        "include_images": False,
        "include_usage": False,
        "language": "en",
        "safe_search": False,
    }
    req = request.Request(
        TAVILY_SEARCH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "HonestTroveArticleResearch/1.0",
        },
        method="POST",
    )
    _TAVILY_CALLS_THIS_RUN += 1
    try:
        with request.urlopen(req, timeout=25) as response:
            data = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        log.warning("  Tavily research unavailable (HTTP %s); continuing without web notes.", exc.code)
        return 0
    except (error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        log.warning("  Tavily research unavailable (%s); continuing without web notes.", type(exc).__name__)
        return 0

    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return 0

    notes = []
    for result in results:
        if not isinstance(result, dict):
            continue
        url = str(result.get("url") or "")
        host = (urlparse(url).hostname or "").lower()
        if not host or any(marker in host for marker in _TAVILY_MARKETPLACE_DOMAINS):
            continue

        title = str(result.get("title") or "").strip()
        raw_content = str(result.get("raw_content") or "")
        source_text = raw_content if len(raw_content.strip()) >= 120 else str(result.get("content") or "")
        snippet = re.sub(r"\s+", " ", source_text).strip()
        evidence_text = (title + " " + snippet).casefold()
        matched_identity = ""
        for identity in identities:
            if identity.casefold() in evidence_text:
                matched_identity = identity
                break
            model_codes = _TAVILY_MODEL_RE.findall(identity)
            if any(code.casefold() in evidence_text for code in model_codes):
                matched_identity = identity
                break
        if not matched_identity:
            continue

        # Omit pricing, inventory, ratings and review/opinion sentences from writing context.
        sentences = re.split(r"(?<=[.!?])\s+", snippet)
        safe_sentences = [
            sentence.strip() for sentence in sentences
            if sentence.strip()
            and not _TAVILY_PRICE_RE.search(sentence)
            and not _TAVILY_AVAILABILITY_RE.search(sentence)
            and not re.search(r"\b(?:customer|buyer|user)\s+(?:review|rating)|\bstars?\b", sentence, re.I)
        ]
        safe_excerpt = " ".join(safe_sentences)[:650]
        if not safe_excerpt:
            continue
        source_title = re.sub(r"\s+", " ", title).strip()[:220]
        compact_host = re.sub(r"[^a-z0-9]", "", host.casefold())
        identity_tokens = [
            re.sub(r"[^a-z0-9]", "", token.casefold())
            for token in re.findall(r"[A-Za-z][A-Za-z0-9&'-]{2,}", matched_identity)
            if token.casefold() not in GENERIC_PRODUCT_TOKENS
            and len(re.sub(r"[^a-z0-9]", "", token.casefold())) >= 3
        ]
        official_match = any(token and token in compact_host for token in identity_tokens)
        root_domain = ".".join(host.casefold().split(".")[-2:])
        is_government = host.casefold().endswith(".gov") or root_domain in GOVERNMENT_DOMAINS
        is_independent = any(
            host.casefold() == domain or host.casefold().endswith("." + domain)
            for domain in TRUSTED_INDEPENDENT_DOMAINS
        )
        if not (official_match or is_government or is_independent):
            continue
        source_type = (
            "official-manufacturer" if official_match
            else "government-or-regulator" if is_government
            else "independent-reference"
        )
        notes.append({
            "source_domain": host,
            "source_title": source_title,
            "source_url": url,
            "source_type": source_type,
            "source_score": float(result.get("score") or 0),
            "matched_product": matched_identity,
            "facts": safe_excerpt,
        })
        if len(notes) >= 4:
            break

    if notes:
        notes.sort(
            key=lambda note: (
                note.get("source_type") in {"official-manufacturer", "government-or-regulator"},
                note.get("source_score", 0),
            ),
            reverse=True,
        )
        topic["tavily_research_notes"] = notes[:4]
        source_hosts = sorted({str(note.get("source_domain") or "") for note in topic["tavily_research_notes"] if note.get("source_domain")})
        log.info(
            "  Tavily research attached: %d trusted notes from %s.",
            len(topic["tavily_research_notes"]),
            ", ".join(source_hosts) if source_hosts else "no trusted domains",
        )
    return len(notes)



def research_quality_problems(topic: dict) -> list[str]:
    """Require manufacturer/regulator evidence plus a separate independent reference."""
    notes = [
        note for note in (topic.get("tavily_research_notes") or [])
        if isinstance(note, dict) and note.get("facts") and note.get("source_url")
    ]
    domains = {str(note.get("source_domain") or "").lower() for note in notes}
    kinds = {str(note.get("source_type") or "") for note in notes}
    problems = []
    if len(domains) < 2:
        problems.append("fewer than two distinct trusted research domains")
    if not kinds.intersection({"official-manufacturer", "government-or-regulator"}):
        problems.append("no matching manufacturer or government source")
    if not kinds.intersection({"independent-reference", "government-or-regulator"}):
        problems.append("no independent technical or government reference")
    return problems



BANNED_PHRASES = [
    "in today's fast-paced world",
    "in the world of",
    "look no further",
    "game-changer",
    "game changer",
    "revolutionize",
    "revolutionise",
    "unlock the power",
    "dive into",
    "delve into",
    "tapestry",
    "elevate your",
    "seamless",
    "robust solution",
    "it's important to note",
    "in conclusion",
    "when it comes to",
    "a testament to",
    "navigating the",
    "embark on",
]

HYPE_RE = re.compile(r"\b(best ever|world's #1|guaranteed|miracle|perfect for everyone|100% risk-free)\b", re.I)
PRICE_RE = re.compile(r"(?<![\w])(?:\$|USD\s?|£|€)\s?\d+(?:\.\d{2})?")
RATING_RE = re.compile(r"\b\d(?:\.\d)?\s?(?:/|out of)\s?5\b", re.I)
CUSTOMER_REVIEW_RE = re.compile(r"\b(?:customer|buyer|user)\s+(?:reviews?|ratings?)\b|\b\d[\d,]*\s+(?:customer\s+)?reviews?\b|\b(?:star\s+ratings?|review\s+counts?)\b", re.I)
FAKE_TEST_RE = re.compile(
    r"\b(?:we (?:tested|measured|ran|used) it for|in our (?:lab|tests)|after \d+ (?:hours|days|weeks) of testing)\b", re.I
)
URL_RE = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\(https?://[^)]+\)", re.I)


# ------------------------------------------------------ topic fact fidelity --
COMMON_ACRONYMS = {
    "OLED", "LCD", "LED", "HDMI", "USB", "USB-C", "VESA", "TV", "PC", "CPU", "GPU",
    "FPS", "HDR", "ALLM", "VRR", "AC", "DC", "WiFi", "Wi-Fi", "FAQ", "FAQS", "FDA",
}


def validate_topic_fidelity(article: dict, topic: dict) -> list[str]:
    """Reject conspicuous named-product and numeric-spec claims absent from source data."""
    items = topic.get("items") or []
    if not items:
        return []
    # Search phrases express intent; they are not proof that the named product supports that use.
    source_parts = []
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in (
            "name", "display_name", "verified_product_title", "verified_specs",
            "manufacturer_specs", "confirmed_facts", "notes",
        ):
            value = item.get(key)
            if value:
                source_parts.append(str(value))
    for note in topic.get("tavily_research_notes") or []:
        if isinstance(note, dict) and note.get("facts"):
            source_parts.append(str(note["facts"]))
    source_lower = " ".join(source_parts).casefold()

    article_text = " ".join([
        str(article.get("title") or ""),
        " ".join(str(x) for x in article.get("intro") or []),
        " ".join(
            str(section.get("heading") or "") + " " +
            " ".join(str(x) for x in section.get("paragraphs") or []) + " " +
            " ".join(str(x) for x in section.get("bullets") or [])
            for section in article.get("sections") or [] if isinstance(section, dict)
        ),
        " ".join(str(x) for x in article.get("audience_fit") or []),
        " ".join(str(x) for x in article.get("conclusion") or []),
        " ".join(str(x.get("q") or "") + " " + str(x.get("a") or "")
                 for x in article.get("faq") or [] if isinstance(x, dict)),
    ])
    problems = []

    allowed_brands = {
        token.casefold()
        for token in re.findall(r"\b[A-Z][A-Z0-9&-]{4,}\b", " ".join(source_parts))
    }
    for token in re.findall(r"\b[A-Z][A-Z0-9&-]{4,}\b", article_text):
        if token not in COMMON_ACRONYMS and token.casefold() not in allowed_brands:
            problems.append(f"unverified brand/model name: {token}")
            break

    unit_pattern = re.compile(
        r"\b\d+(?:\.\d+)?\s?(?:inches?|inch|in\b|hz\b|khz\b|ghz\b|ms\b|milliseconds?|"
        r"mm\b|cm\b|kg\b|lbs?\b|watts?\b|mah\b|hours?\b|minutes?\b|mins?\b|"
        r"volts?\b|amps?\b|ml\b|fl\s?oz\b|oz\b|litres?\b|liters?\b)",
        re.I,
    )
    for match in unit_pattern.finditer(article_text):
        claim = re.sub(r"\s+", " ", match.group(0)).casefold()
        if claim not in source_lower:
            problems.append(f"unverified numeric specification: {match.group(0)}")
            break
    return problems


# ----------------------------------------------------------------- prompts --
def _template_brief(template: str, items: list[dict], topic: dict | None = None) -> str:
    names = ", ".join((i.get("display_name") or i.get("name", "")) for i in items)
    if topic and topic.get("content_profile") == "monitor_arm_longform":
        return (
            "ARTICLE TYPE: long-form monitor-arm category buying and setup guide.\n"
            f"Cover the reader's real decision in six substantial sections. Subject: {names}.\n"
            "Use practical explanations, a step-by-step checklist, and clear distinctions between general "
            "category advice and confirmed facts about the selected Amazon listing. No shallow filler, "
            "no generic comparison against unrelated products, and no invented product specifications.\n"
            f"EDITORIAL BRIEF: {topic.get('editorial_brief', '')}\n"
            f"Available context: {names}"
        )
    if template == "comparison":
        a, b = items[0], items[1]
        return (
            f"ARTICLE TYPE: head-to-head comparison.\n"
            f"Compare exactly these two products: (A) {a.get('display_name')} and (B) {b.get('display_name')}.\n"
            f"Use 4-6 useful sections comparing verified product features, setup, compatibility, practical use and ownership considerations.\n"
            f"Put audience suitability in audience_fit and reserve conclusion for Final Thoughts.\n"
            f"Available context: {names}"
        )
    if template == "bestof":
        return (
            f"ARTICLE TYPE: curated product roundup.\n"
            f"Cover these options, one focused section each, in this order: {names}.\n"
            f"Use 4-6 useful sections covering verified features, setup, practical use and ownership considerations.\n"
            f"Put audience suitability in audience_fit and reserve conclusion for Final Thoughts.\n"
            f"Do not invent product weaknesses or unsupported comparisons."
        )
    return (
        f"ARTICLE TYPE: single-product review.\n"
        f"Subject: {items[0].get('display_name') if items else ''}.\n"
        f"Use 4-6 useful sections covering verified features, design, operation, installation/setup and maintenance.\n"
        f"Put audience suitability in audience_fit and reserve conclusion for Final Thoughts.\n"
        f"Available context: {names}"
    )

def _voice_variation(seed: int) -> str:
    voices = [
        "Voice: a practical buyer-guide editor. Concrete, measured and useful; never claims personal ownership or testing.",
        "Voice: a careful product researcher who separates known facts from points buyers should verify.",
        "Voice: a methodical reviewer who explains who each option suits without inventing test results.",
        "Voice: a consumer guide writer who is precise about evidence and avoids marketing language.",
        "Voice: a category specialist explaining product-selection criteria in plain English.",
        "Voice: an independent editorial analyst who states uncertainty instead of guessing.",
    ]
    styles = [
        "Sentence rhythm: mostly short. One long sentence per section, maximum.",
        "Sentence rhythm: mixed. Open several sections with a single blunt statement.",
        "Sentence rhythm: conversational, as if explaining across a table. No rhetorical questions.",
        "Sentence rhythm: clipped and declarative. Prefer specifics over adjectives.",
        "Openings: never restate the title. Start mid-thought, with the most useful fact.",
    ]
    rng = random.Random(seed)
    return rng.choice(voices) + " " + rng.choice(styles)


SYSTEM_PROMPT = """You are a senior product reviewer for an independent buyer's-guide blog.
You write clear, useful buyer guides for readers who want accurate product information without sales hype.

HARD RULES - violating any of these makes the article unusable and it will be rejected automatically:
1. Output ONLY one valid JSON object. No markdown fences, no text before or after.
2. NEVER invent product facts: prices, ratings, sales ranks, measurements, battery numbers, materials,
   included components, ports, compatibility, warranty terms, defects, performance or test results.
   A product-specific fact may be stated only when it appears in supplied topic data or verified source notes.
3. If the supplied context does not confirm a feature, do not guess from the product category or model name.
   Turn the unknown into a practical buyer check ("verify the supported ports on the current manufacturer listing").
4. Never imply personal ownership, hands-on testing, lab work, or first-hand experience.
5. Do not include product prices, price ranges, discounts, star ratings, review counts, customer opinions, customer-review summaries, or claims about what buyers say. These details are not needed.
6. Do not invent weaknesses, defects, drawbacks, or negative experiences. Explain practical fit and what a buyer should verify instead.\n7. Never use these words or phrases: {banned}.
8. No hype, no exclamation marks, no flattery of the reader.
9. Be specific only when the evidence supports it; otherwise explain the decision criterion clearly.
10. Address the reader as "you" at most twice per section.
11. Do not write an introduction that restates the title.
12. Body copy: {min_words}-{target_words} words. Substance, not padding. The three-paragraph intro, main sections, audience_fit and conclusion are mandatory.
13. Vary paragraph length. Some sections get two sentences, some get five.
14. The first introduction paragraph must directly answer the reader's central buying question in plain language (about 35-60 words), before adding context.
15. Each main section's first paragraph must answer or resolve the question implied by its heading; use natural question-led headings when helpful.
16. Cover the real intent behind the topic, including who the product suits, what to compare, compatibility checks and ownership considerations. Do not repeat the same keyword unnaturally.
17. The first paragraph must answer the exact search question, not introduce a different product angle or repeat the title. Use each heading to resolve a distinct reader question. A reader should not need to search again to understand the decision.
18. Never introduce another brand, model, accessory, product name, or specific product feature that is not in the supplied item data or research notes. If the data only confirms a product name, say what cannot be verified and give the reader a useful checklist; do not invent a complete feature review.
19. Do not use category-level generalisations as if they were facts about the named model. Do not confuse input lag with response time, capacity with output, or a product accessory with the product being reviewed.
20. Write for people first and make answers clear enough to stand alone when quoted by answer engines. This is useful structure, not a promise of AI citations or rankings.
18. Write a unique meta description of 145-160 characters that accurately summarizes the article and includes the topic naturally.
19. Use the REQUIRED TITLE exactly as given. Do not rewrite it, do not add a year.
20. Never include hyperlinks, internal links, external links, bare URLs, Markdown links, HTML anchors, or a Table of Contents. Amazon links are inserted later by the renderer as green buttons; do not write any link yourself.
21. Follow the editorial brief: identify the reader's decision, explain feature-to-benefit connections, cover practical use and fit, and make limitations or checks explicit without inventing product flaws.
22. Add 3-5 distinct FAQs based on real buying questions. Answers must be useful, self-contained, and consistent with the evidence in the article.
23. Populate concise pros and cons fields only where supported. A point to verify is not a confirmed defect; label it as a check rather than a drawback.

JSON SCHEMA (exact keys):
{{
  "title": "the REQUIRED TITLE, verbatim",
  "meta_description": "string, 145-160 chars",
  "decision_summary": "a concise, qualified answer to the buying question",
  "intro": ["opening paragraph 1", "opening paragraph 2", "opening paragraph 3"],
  "sections": [
    {{"heading": "product-specific heading, 4-12 words",
     "paragraphs": ["two or three detailed paragraphs"],
     "bullets": []}}
  ],
  "audience_fit": ["paragraph about who may find this useful", "second practical audience-fit paragraph"],
  "checklist": ["practical check 1", "practical check 2", "practical check 3"],
  "specs": [{{"label": "evidence-backed specification", "value": "verified value"}}],
  "pros": ["evidence-supported potential benefit"],
  "cons": ["documented limitation or clearly labelled point to verify"],
  "faq": [
    {{"q": "distinct buyer question", "a": "clear, evidence-aware answer"}}
  ],
  "conclusion": ["Final Thoughts paragraph 1", "Final Thoughts paragraph 2"]
}}

Notes:
- The renderer always applies the same visual template to every article.
- Return a direct decision summary that explains who the product may suit and its most important limitation.
- Return exactly 3 introduction paragraphs.
- Return 4-6 substantial, non-repetitive main sections that answer separate buyer questions.
- Include at least three concrete buyer checks and at least two supported specification rows; never invent missing values.
- Cite at least two distinct source notes inline as [1] and [2] at the factual claims they support.
- Do not add an audience section or verdict inside "sections".
- Return exactly 2 paragraphs in "audience_fit" and 2 in "conclusion".
- Return 3-5 distinct FAQs and concise pros/cons fields; use "points to verify" where a limitation is not confirmed.
- Keep claims factual and product-specific. Do not invent specifications, prices,
  ratings, customer-review counts or personal testing experience.
- No links, URLs, HTML anchors, CSS, scripts, markdown headings, markdown link syntax, or Table of Contents.
- Everything in {language}.
"""


def build_prompts(topic: dict, cfg: dict) -> tuple[str, str]:
    content_cfg = cfg.get("content", {})
    language = content_cfg.get("language", "en")
    lang_name = {"en": "English", "ar": "Arabic", "es": "Spanish", "fr": "French", "de": "German"}.get(language, "English")
    items = topic.get("items", [])
    seed = abs(hash(topic["slug"])) % 10_000

    system = SYSTEM_PROMPT.format(
        banned=", ".join(f'"{b}"' for b in BANNED_PHRASES),
        language=lang_name,
        min_words=content_cfg.get("min_words", 501),
        target_words=content_cfg.get("target_words", 700),
    )

    fields = []
    for item in items:
        bits = [f"product: {item.get('display_name') or item.get('name')}"]
        verified_title = item.get("verified_product_title")
        if verified_title:
            bits.append(f"verified Amazon listing title (confirmed listing wording only): {verified_title}")
        for key in ("search_term", "asin", "niche", "feature", "audience", "notes"):
            value = item.get(key)
            if value:
                bits.append(f"{key}: {value}")
        fields.append(" | ".join(bits))

    planned_title = topic.get("title", "")
    research_notes = topic.get("tavily_research_notes") or []
    research_text = "\n".join(
        f"[{index}] Product: {note.get('matched_product', '')}; source type: {note.get('source_type', 'external reference')}; "
        f"source title: {note.get('source_title', '')}; "
        f"evidence excerpt: {note.get('facts', '')}"
        for index, note in enumerate(research_notes[:4], start=1)
    ) or "No trusted supplemental research was returned. Do not infer missing product-specific facts."
    user = f"""{_template_brief(topic['template'], items, topic)}

EDITORIAL STRATEGY (apply this brief to the article; it is a planning aid, not permission to invent facts):
{build_editorial_brief(topic)}

REQUIRED TITLE (use verbatim as the "title" value): "{planned_title}"

{_voice_variation(seed)}

TOPIC DATA - this is the evidence currently available. Do not invent beyond it. You may explain general
category-selection principles, but clearly distinguish those principles from facts about the named product.
IMPORTANT: keyword, search_term, audience, and niche describe search intent only. They are NOT proof that
the product supports that use case. Never turn an unusual query modifier into a product feature or suitability claim.
If a verified Amazon listing title is supplied, treat its wording as the only confirmed product-specific listing evidence, and use it only for facts literally present in that title. Do not infer
materials, dimensions, compatibility, performance, warranty, included accessories, safety, or test results.
For product-specific claims, use only the numbered trusted research notes below and add inline [1], [2], etc.
citations immediately after each supported statement:
{chr(10).join(fields)}

SUPPLEMENTAL VERIFIED RESEARCH NOTES (numbered excerpts; never proof of Amazon availability or stock):
Use at least two distinct sources in the article. Do not cite a source for facts absent from its excerpt. If evidence
is limited, say exactly what remains unverified and give a useful buyer check instead of filling gaps:
{research_text}
Prioritise potential official/manufacturer/support material over independent references. Use only details clearly tied to the exact product/model. Treat an ambiguous excerpt as a reason to tell the reader what to verify, not as a product fact. Do not mention source URLs, prices, stock status, ratings, customer reviews, or unsupported details.

Niche: {topic.get('niche', 'general')}

Return the JSON object now."""
    return system, user


# ------------------------------------------------------------ normalisation --
def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v is not None and str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def _clean_text(text: str) -> str:
    text = str(text or "").strip()
    text = re.sub(r"!\s*", ". ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text


def _strip_markdown(text: str) -> str:
    """Models sneak markdown into JSON strings. Convert the useful bits to HTML."""
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"^#{1,6}\s*", "", text)
    text = re.sub(r"^\s*[-*]\s+", "", text)
    return text.strip()


def normalise(raw, topic: dict) -> dict:
    """Coerce whatever the model returned into the article schema.

    Defensive on purpose: `raw` should already be a dict (providers.extract_json
    guarantees it), but a crash here kills the whole batch instead of one
    article, and AttributeError is not caught by the RuntimeError handlers.
    """
    if isinstance(raw, list):
        raw = next((x for x in raw if isinstance(x, dict)), {})
    if not isinstance(raw, dict):
        raw = {}
    keyword = topic.get("keyword", "")
    planned = (topic.get("title") or "").strip()

    title = _clean_text(raw.get("title") or "").strip('"')
    if planned:
        title = planned                      # the planner owns the headline
    if not title:
        title = f"{keyword.title()} Review: Worth Buying?"
    title = title[:95]

    sections = []
    for sec in raw.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        heading = _strip_markdown(_clean_text(sec.get("heading")))
        paragraphs = [_strip_markdown(_clean_text(p)) for p in _as_list(sec.get("paragraphs"))]
        bullets = [_strip_markdown(_clean_text(b)) for b in _as_list(sec.get("bullets"))]
        if not heading or not (paragraphs or bullets):
            continue
        sections.append({"heading": heading[:110], "paragraphs": paragraphs, "bullets": bullets})

    audience_fit = [_strip_markdown(_clean_text(p)) for p in _as_list(raw.get("audience_fit"))]

    faq = []
    for entry in raw.get("faq") or []:
        if not isinstance(entry, dict):
            continue
        q = _strip_markdown(_clean_text(entry.get("q") or entry.get("question")))
        a = _strip_markdown(_clean_text(entry.get("a") or entry.get("answer")))
        if q and a:
            faq.append({"q": q[:180], "a": a})

    specs = []
    for entry in raw.get("specs") or []:
        if isinstance(entry, dict) and entry.get("label"):
            specs.append(
                {
                    "label": _clean_text(entry["label"])[:60],
                    "value": _clean_text(entry.get("value", ""))[:220],
                }
            )

    comparison_rows = []
    for row in raw.get("comparison_rows") or []:
        if isinstance(row, dict) and row.get("criterion"):
            comparison_rows.append(
                {
                    "criterion": _clean_text(row["criterion"])[:80],
                    "a": _clean_text(row.get("a", ""))[:300],
                    "b": _clean_text(row.get("b", ""))[:300],
                }
            )

    return {
        "title": title,
        "meta_description": _clean_text(raw.get("meta_description"))[:320],
        "decision_summary": _strip_markdown(_clean_text(raw.get("decision_summary") or ""))[:500],
        "intro": [_strip_markdown(_clean_text(p)) for p in _as_list(raw.get("intro"))],
        "sections": sections,
        "audience_fit": audience_fit[:2],
        "checklist": [_strip_markdown(_clean_text(p))[:260] for p in _as_list(raw.get("checklist"))][:5],
        "specs": specs[:8],
        "pros": [_strip_markdown(_clean_text(p))[:160] for p in _as_list(raw.get("pros"))][:8],
        "cons": [_strip_markdown(_clean_text(p))[:160] for p in _as_list(raw.get("cons"))][:8],
        "comparison_rows": comparison_rows[:10],
        "faq": faq[:5],
        "conclusion": [_strip_markdown(_clean_text(p)) for p in _as_list(raw.get("conclusion"))],
        "_source": "ai",
    }


# ---------------------------------------------------------------- validation --
def validate(article: dict, cfg: dict) -> tuple[bool, list[str]]:
    """(ok, problems). ok=False blocks publishing."""
    problems: list[str] = []
    content_cfg = cfg.get("content", {})
    min_words = int(content_cfg.get("min_words", 501))

    for field in REQUIRED_FIELDS:
        if not article.get(field):
            problems.append(f"missing field: {field}")
    description = str(article.get("meta_description") or "").strip()
    if len(description) < 120 or len(description) > 170:
        problems.append(f"meta description length must be 120-170 characters (got {len(description)})")

    blob = json.dumps(article, ensure_ascii=False).lower()
    for phrase in BANNED_PHRASES:
        if phrase in blob:
            problems.append(f"banned phrase: {phrase}")
    if HYPE_RE.search(blob):
        problems.append("hype language detected")
    if PRICE_RE.search(blob):
        problems.append("fabricated price detected")
    if RATING_RE.search(blob):
        problems.append("fabricated rating detected")
    if FAKE_TEST_RE.search(blob):
        problems.append("fabricated test claim detected")
    if CUSTOMER_REVIEW_RE.search(blob):
        problems.append("customer review or rating claims are not allowed")
    if URL_RE.search(blob) or MARKDOWN_LINK_RE.search(blob) or re.search(r"<a\b", blob, re.I):
        problems.append("links or URLs are not allowed in article copy")

    words = len(re.findall(r"[\w'-]+", re.sub(r"<[^>]+>", " ", blob)))
    if words < min_words:
        problems.append(f"too short: {words} words < {min_words}")
    if len(article.get("intro", [])) != 3:
        problems.append("intro must contain exactly 3 paragraphs")
    if len(article.get("sections", [])) < 4:
        problems.append(f"only {len(article.get('sections', []))} main sections")
    if len(article.get("audience_fit", [])) < 2:
        problems.append("audience_fit must contain 2 paragraphs")
    if len(article.get("conclusion", [])) < 2:
        problems.append("Final Thoughts must contain 2 paragraphs")
    faq = article.get("faq") or []
    if not 3 <= len(faq) <= 5:
        problems.append(f"FAQ must contain 3-5 distinct questions (got {len(faq)})")
    faq_questions = [
        re.sub(r"[^a-z0-9]+", " ", str(item.get("q") or "").lower()).strip()
        for item in faq if isinstance(item, dict)
    ]
    if len(faq_questions) != len(faq) or any(not q for q in faq_questions):
        problems.append("FAQ entries must each contain a question and answer")
    if len(set(faq_questions)) != len(faq_questions):
        problems.append("FAQ questions must be distinct")
    if any(len(re.findall(r"[\w'-]+", str(item.get("a") or ""))) < 15 for item in faq if isinstance(item, dict)):
        problems.append("FAQ answers must provide a useful, self-contained response")
    if not article.get("title") or len(article["title"]) < 15:
        problems.append("title missing or too short")
    if len(str(article.get("decision_summary") or "").split()) < 18:
        problems.append("decision summary is missing or too thin")
    if len(article.get("checklist") or []) < 3:
        problems.append("at least three practical buyer checks are required")
    if len(article.get("specs") or []) < 2:
        problems.append("at least two evidence-backed specification rows are required")
    cited = {int(value) for value in re.findall(r"\[(\d+)\]", json.dumps(article, ensure_ascii=False))}
    if len(cited) < 2:
        problems.append("at least two inline source citations are required")
    if cited and max(cited) > 4:
        problems.append("citation points outside the four-source evidence set")

    return (not problems), problems


def write_article(topic: dict, cfg: dict) -> tuple[dict, str]:
    """AI-first writing with one pass through independent providers."""
    ai_cfg = cfg.get("ai", {})
    attach_tavily_research(topic)
    research_problems = research_quality_problems(topic)
    if os.environ.get("TAVILY_API_KEY", "").strip() and research_problems:
        raise AIError("Insufficient trusted research; article held instead of padded: " + "; ".join(research_problems))
    system, user = build_prompts(topic, cfg)
    active_providers = available_providers(ai_cfg)
    attempts = max(len(active_providers), 1)
    tried_providers: set[str] = set()
    last_problems: list[str] = []

    if active_providers:
        log.info("  AI failover order available: %s", " -> ".join(active_providers))
    else:
        log.warning("  No AI provider API keys are configured in this workflow.")

    for attempt in range(1, attempts + 1):
        try:
            raw, provider, attempted = generate_json(
                ai_cfg, system, user,
                timeout_note=f"(provider pass {attempt}/{attempts})",
                exclude_providers=tried_providers,
                return_attempted=True,
            )
            tried_providers.update(attempted)
        except AIError as exc:
            tried_providers.update(getattr(exc, "attempted_providers", []))
            # generate_json has already tried every remaining configured source.
            # _post_json handles short transient retries; do not repeat a quota-
            # exhausted provider chain for the same article.
            raise
        except Exception as exc:  # noqa: BLE001 - provider wrapper must never crash the batch
            log.warning("  AI provider wrapper crashed: %s: %s",
                        type(exc).__name__, str(exc)[:160])
            if attempt == attempts:
                raise AIError(f"{type(exc).__name__}: {exc}") from exc
            continue

        try:
            article = normalise(raw, topic)
            ok, problems = validate(article, cfg)
            fidelity_problems = validate_topic_fidelity(article, topic)
            if fidelity_problems:
                problems.extend(fidelity_problems)
                ok = False
        except Exception as exc:  # noqa: BLE001 - malformed output is one provider's failure
            log.warning("  could not read model reply from %s: %s: %s",
                        provider, type(exc).__name__, str(exc)[:160])
            last_problems = [f"unusable model reply: {type(exc).__name__}: {exc}"]
            continue

        if ok:
            article["_provider"] = provider
            return article, provider

        last_problems = problems
        log.warning("  validation failed from %s: %s",
                    provider, "; ".join(problems[:5]))
        user += (
            "\n\nYour previous attempt was rejected for: "
            + "; ".join(problems[:8])
            + "\nFix every one of those and return the corrected JSON object only."
        )
        # Next iteration excludes the provider that returned invalid content.

    raise AIError("AI output failed validation: " + "; ".join(last_problems[:6]))
