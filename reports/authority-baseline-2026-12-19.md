# Honest Trove — Authority Baseline Audit
**Audit date:** 2026-12-19  
**Source snapshot:** Blogger LIVE export `ht-live-export-20261218-091019-6eb89133`, exported 2026-12-18T09:11:03Z  
**Scope:** Static analysis of 104 live Blogger posts and current repository configuration. This is not a live stock check, an indexing guarantee, or a legal opinion.

## Executive findings

The site has a meaningful existing content base, but it is not yet ready to be treated as a mature authority property or a clean sale asset. The priority is content trust, affiliate-link coverage, image rights/policy, analytics ownership, and operational documentation—not increasing publishing volume.

### 1. Published content and affiliate coverage

| Check | Result | Interpretation |
|---|---:|---|
| LIVE posts in export | 104 | Baseline content inventory |
| Posts with at least one recognized direct Amazon ASIN link | 58 | Link extraction found a direct product destination |
| Posts without a recognized direct ASIN link | 46 | Must be audited; this is not proof that every post has no usable link |
| Posts with no external editorial source URL in HTML | 102 | Weak source traceability for product claims |
| Posts below 650 extracted words | 28 | Short pages are not inherently bad, but need value/intent review |
| Average extracted words per post | ~775 | Word count is descriptive only, not a quality target |

The ASIN extraction is based on the exported HTML and the site's direct-link patterns. It does not verify current stock or product identity. Current stock must be checked immediately before any link is used or restored.

### 2. Image relevance and rights

Every sampled export includes an editorial image, but the audit found examples where the hero image does not represent the product or topic. Examples include a fantasy woodland image on a coffee grinder article, a traffic-light image on an LED skincare device article, and a spine image on a neck serum article. These are material trust and quality defects.

The 2026-12-19 image insertion job added 78 Amazon product images to 58 posts. These images were inserted as Creators API image URLs and marked for six-hour refresh. The insertion code does not download image bytes, and each image is linked to its matching Amazon Special Link.

**Policy gate:** Amazon's Associates Program IP License, Creators API/PA API Usage Requirements §2(d), says Product Advertising Content may not be used on a site designed or intended for mobile/handheld use without express prior written approval, subject to defined exceptions. The current Blogger theme's mobile-design status and any written approval must be verified before treating the images as compliant. The six-hour link refresh addresses the 24-hour maximum for storing an image link, but it does not override the separate mobile-site restriction.

Until that gate is resolved, the conservative action is to pause Product Advertising Content images and keep direct Special Links separate. A cleanup worker is being added to remove only the Amazon-marked images while preserving editorial images, article text and existing CTA links.

### 3. Editorial quality

Sampled posts contain generic, speculative phrasing (for example, "likely", "probably", "may", "might", and "the listing does not specify") without linked manufacturer evidence. This wording is not automatically wrong; however, repeated use without documented research makes product reviews read like generic buying templates rather than evidence-led reviews.

Future rewrites must:
- Separate manufacturer-confirmed facts, third-party evidence, and general buyer advice.
- Link to primary manufacturer manuals/specification pages and reliable supporting sources.
- Never imply hands-on testing unless the author actually performed it.
- Replace vague filler with useful comparisons, measurements, compatibility details, limitations and decision rules.
- Keep FAQs only when they answer real buyer questions not already answered in the body.

### 4. Topic architecture

The export spans multiple unrelated categories: beauty and skincare, home and office, electronics, coffee, garden, pets, auto, fitness, travel, tools and more. Existing category labels show breadth but not yet a coherent authority architecture. Content planning should consolidate around a small number of commercially relevant clusters supported by Search Console and Associates performance data, rather than continuing to expand unrelated topics.

User-provided Associates category performance priorities remain a useful commercial signal: Home, Health & Household, Pet Food & Supplies, Automotive, and Electronic Components. These are not sufficient by themselves to choose topics; they must be reconciled with organic demand, product availability, commission eligibility, and the site's ability to create genuinely useful content.

### 5. Analytics and measurement blockers

Windsor.ai currently has two connected sources under a Free plan that allows one account: Google Search Console and GA4. Reads were blocked by the account limit. The connected Search Console property is `sc-domain:easylifehub.top`, and the GA4 account label is `easy life`; neither confirms current reporting for `honesttrove.com`.

Before using analytics to decide the content plan:
1. Free the Windsor.ai account limit or use another approved reporting route.
2. Connect/confirm the exact `honesttrove.com` Search Console property.
3. Confirm the GA4 web stream uses the Honest Trove domain and has working outbound-Amazon click events.
4. Do not treat Amazon clicks as purchases or revenue; reconcile clicks, shipped orders and commission income from the Associates reports separately.

## Priority roadmap

### P0 — Compliance and measurement
- Resolve the Amazon mobile Product Advertising Content restriction; pause/remove marked Amazon images until written approval or a verified applicable exception.
- Keep publishing and queue refill paused while repairing the live inventory.
- Confirm current GSC and GA4 properties for Honest Trove; fix the Windsor.ai account limit before analytics-based decisions.
- Audit all 104 posts for direct product links, ASIN-to-topic identity, current stock evidence, disclosure, canonical URL, image relevance and source links.

### P1 — Editorial repair and topical authority
- Prioritize existing pages with real impressions/clicks first, once Search Console is readable.
- Rewrite rather than mass-produce: primary sources, product-identity matching, spec tables only where verified, useful buyer scenarios, trade-offs, safety notes, and explicit limits.
- Merge or redirect genuinely overlapping pages only after URL and backlink checks; preserve high-value canonical URLs.
- Create clear pillar/cluster structures and contextual internal links across the selected focus areas.

### P2 — Technical SEO and answer visibility
- Inspect robots.txt, sitemap, canonical tags, indexability, redirect chains, page templates, mobile usability and Core Web Vitals.
- Validate structured data only where visible content supports it. Do not add fabricated Product, Offer, Review, AggregateRating or FAQ markup.
- Align AEO/GEO with Google's current guidance: crawlable pages, clear answers, unique evidence, consistent entities and Search Console measurement—not special markup hacks or mass rewriting.

### P3 — Monetization and sale-readiness
- Measure clicks and shipped orders by article/product and prioritize high-intent pages.
- Keep Amazon links as exact, relevant, fresh Special Links; never use Amazon search links or fabricated ASINs.
- Maintain an asset register: domains, content inventory, product-link evidence, image permissions, source records, automation map, credentials ownership, analytics properties and change log.
- Prepare buyer-facing SOPs and a clean transfer package; secrets must be transferred through secure owner-controlled channels, never placed in the repository.

## Operating guardrails

- Publishing remains disabled until the user explicitly approves reactivation after the audit.
- No automatic article generation or bulk rewriting while this baseline is being repaired.
- No change to an Amazon product link without exact product identity and a fresh availability check.
- Every live content change must have a backup, a reason, a validation step and a rollback path.
- Never invent hands-on experience, specifications, ratings, prices, stock status, reviews, or search metrics.

## Official references checked 2026-12-19

- Google, people-first and helpful content: https://developers.google.com/search/docs/fundamentals/creating-helpful-content
- Google, Search spam policies including scaled content abuse: https://developers.google.com/search/docs/essentials/spam-policies
- Google, AI search optimization guidance: https://developers.google.com/search/docs/fundamentals/ai-optimization-guide
- Amazon Associates policies and IP License (updated 2026-04-14): https://affiliate-program.amazon.com/help/operating/policies


## 2026-12-19 follow-up — Amazon image policy cleanup completed

The conservative cleanup was executed in Apps Script after deployment of the policy-cleanup worker. Final execution status reported:

- `status=COMPLETE`
- `cursor=58`, `totalPosts=58`
- `postsProcessed=58`, `postsChanged=58`
- `markedImagesRemoved=78`
- `amazonImageContentPaused=true`
- `publishingEnabled=false`
- `contentWritesPaused=true`

This confirms the marked Amazon Product Advertising images were removed from the 58 posts processed by the cleanup worker. It does **not** establish that every non-marked editorial image is suitable, and it does not independently verify Amazon's written approval/exception position. The Amazon image refresh/insertion system remains paused. The remaining editorial-image audit is a separate workstream.

## Editorial-image sample findings (from the 2026-12-18 LIVE export)

The sampled hero-image audit found clearly mismatched subjects in multiple posts, including:

- Baratza Encore ESP — fantasy woodland enchantress.
- Dr. Dennis Gross SpectraLite LED device — traffic light.
- Murad Retinal Resculpt Neck & Decollete serum — cervical spine illustration.
- VEVOR shoe dryer — classic-car blueprint.
- DERMAFLASH DERMAPORE+ — anatomical ear close-up.
- Ninja Creami NC301 — cartoon ninja character.
- LEVOIT Core 300-P air purifier — Sistine Chapel ceiling.
- Resistance-band guides — cross-country runners rather than resistance bands.
- Anker 737 power bank guide — airplane interior.
- TV input-lag guide — illuminated computer keyboard rather than a TV/gaming display.

These are confirmed examples, not a final count of all image mismatches. Do not replace a mismatched hero with an image that falsely appears to be the real product. Use relevant contextual editorial imagery or properly licensed, verified product imagery after policy review.

## Immediate execution guardrails

- No new Blogger post edits, redirects, merges, unpublishing, or mass image swaps are authorized by this static audit alone.
- Preserve all existing article URLs while reviewing overlap. Use live Search Console performance, backlinks and internal-link value before merging or redirecting.
- Keep publishing and content writes paused until the content/link/image gates are passed.
- A product page missing a recognized ASIN in the export is an audit lead, not proof that no valid product link exists. Never generate an ASIN to fill the gap.
