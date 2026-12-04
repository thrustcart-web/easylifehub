# Honest Trove Product-Review Editorial Standard

**Framework version:** `honest-trove-review-framework-2026-12-v1`

This standard adapts Niche Pursuits' public guidance on building a focused product-review blog and writing useful product reviews. It is a working editorial method for Honest Trove, not a promise of rankings or earnings.

## 1. Build around a coherent subject

- Keep product reviews, comparisons and roundups grouped by niche and product family.
- Give each article a recorded `cluster_id`, `cluster_name`, `cluster_role` and search intent.
- Prioritise closely related products and real buyer decisions; do not compare unrelated items just to target a keyword.
- Cluster metadata is for planning and performance analysis only. Do not add internal links while the site's current rule permits only Amazon product CTA links in articles.

## 2. Match the article to the decision

### Individual product review
Answer what the product is, who it may suit, what verified features mean in practical use, which compatibility/setup/maintenance details matter, and what a buyer should verify before ordering.

### Head-to-head comparison
Use the same criteria for both products. Explain where each is the better fit. Do not force a universal winner when the available facts do not support one.

### Best-of shortlist
State the selection criteria. Give every option a distinct, defensible use case. Do not claim that products were tested or ranked in a lab.

### Informational intent
Answer a how/what/why question directly. Do not force a product recommendation into a question that is not really about buying.

## 3. Research before drafting

1. Confirm the exact product identity from the user-supplied ASIN and resolved listing title. Preserve strict/manual ASINs exactly.
2. Look for exact-model manufacturer product pages, manuals, compatibility pages and support documentation first.
3. Use independent references only when they clearly match the exact model. Treat search excerpts as leads, not proof that the complete source says everything in the snippet.
4. Keep source title, domain and URL in queue metadata for audit. Never turn research-source URLs into article hyperlinks.
5. Do not treat third-party stock signals as proof of Amazon availability. Amazon inventory checks remain a separate workflow.

## 4. Write for the reader

- Start with a concise answer to the reader's main question.
- Explain a feature's practical consequence instead of just repeating a specification.
- Discuss use cases, fit, setup, compatibility and maintenance where relevant.
- Separate verified product facts from general category advice and buyer checks.
- Include limitations only when supported. When a detail is unknown, explain what to verify rather than guessing.
- Add 3–5 distinct, useful FAQs that answer real follow-up questions.
- A concise benefits / points-to-check summary may be used, but a check must never be described as a confirmed defect.
- Use natural language and meaningful headings. Do not pad articles to hit a word count.

## 5. Honest Trove publishing constraints

These rules remain in force even when a source guide recommends something different:

- English-language content.
- No product prices, price ranges, discounts, star ratings, review counts or summaries of customer opinions.
- No Table of Contents.
- No invented personal testing, hands-on ownership, laboratory results or experience.
- No links or URLs in article copy. The renderer creates only the approved Amazon `/dp/ASIN` CTA buttons with tag `hotr0e-20`.
- Keep the disclosure and two CTA positions (mid-article and end).
- Preserve the user's manual ASIN identity and skip unresolved placeholder product names.
- Do not auto-publish template fallback copy when the AI/evidence process fails.

## 6. Pre-queue quality gate

An article is rejected when it is missing its required sections or 3–5 distinct FAQs, has thin or repetitive copy, uses prohibited price/rating/review claims, claims fake testing, includes a Table of Contents, includes non-Amazon links, has the wrong ASIN/tag or lacks both CTA placements and the affiliate disclosure.

A product may be held when identity or source evidence is too weak. It is better to miss a publishing slot than to publish an invented product claim.

## 7. Improve from performance

Use Search Console queries and page data to identify:
- impressions with weak click-through rate (revise the title and meta description only when the page still matches the query);
- queries that reveal missing subtopics or comparison angles;
- pages with impressions but no meaningful progression toward a buying decision;
- articles whose product identity, Amazon link or stock status needs review.

Refresh the article's actual usefulness first. Do not make cosmetic edits solely to change a date or repeat keywords.

## Reference reading

- [Niche Pursuits: Product Review Blog](https://www.nichepursuits.com/review-blog/)
- [Niche Pursuits: How to Write a Product Review in 13 Steps](https://www.nichepursuits.com/how-to-write-a-product-review/)
- [Niche Pursuits: The Blogging Process](https://www.nichepursuits.com/blogging-process/)
- [Google Search Central: Write high quality reviews](https://developers.google.com/search/docs/specialty/ecommerce/write-high-quality-reviews)
