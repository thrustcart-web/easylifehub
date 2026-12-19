/**
 * ============================================================================
 *  AutoBlog Publisher  -  the "set up and forget" engine
 * ============================================================================
 *  Runs on Google Apps Script (100% free, no server, no credit card).
 *  Every hour it wakes up, checks whether the current hour is a posting hour,
 *  and if so publishes the next article from the GitHub queue to Blogger.
 *
 *  WHY THIS DESIGN
 *  - Hourly trigger + hour matching  => exact posting times, no drifting cron
 *  - Random sleep inside the hour    => posts never land on the same second,
 *                                       which is what spam classifiers look for
 *  - Circuit breaker                 => after 3 consecutive failures the script
 *                                       stops for 24h and emails you, instead
 *                                       of hammering the Blogger API and getting
 *                                       your account's API access restricted
 *  - Reads content from GitHub raw   => you can edit/queue articles anywhere
 *
 *  SETUP (once, ~10 minutes) - see docs/SETUP_AR.md
 *  1. script.google.com -> New project -> paste this file -> Save
 *  2. Run `setup` and fill in the values it prints in the Execution log
 *     (or edit the DEFAULTS object below, then run `setup` once)
 *  3. Run `installTrigger` once  -> creates the hourly trigger
 *  4. Run `testConnection`        -> must print OK + your blog name
 * ============================================================================
 */

// ---------------------------------------------------------------- defaults --
var DEFAULTS = {
  RAW_BASE:      'https://raw.githubusercontent.com/YOUR_GITHUB_USER/YOUR_REPO/main',
  QUEUE_DIR:     'content/queue',
  BLOG_ID:       'PUT_YOUR_BLOGGER_BLOG_ID_HERE',
  SA_JSON:       '',                 // full contents of the service-account .json
  POST_HOURS:    '0,2,4,6,8,10,12,14,16,18,20,22', // every two hours
  MAX_PER_DAY:   '12',
  MANUAL_PER_DAY: '4',
  JITTER_MAX:    '240',              // random 0-4 min delay; Utilities.sleep is capped at 5 min
  NOTIFY_EMAIL:  '',                 // blank = your Google account email
  NOTIFY_ON_SUCCESS: 'true',      // Email the live Blogger permalink after successful publication
  TZ:            'Africa/Cairo',
  MIN_GAP_HOURS: '1.9',
  GITHUB_REPO: 'thrustcart-web/easylifehub',
  REFILL_MIN_PENDING: '24',
  REFILL_MIN_MANUAL: '8',
  REFILL_MIN_REGULAR: '16',
  REFILL_COUNT: '12',
  REFILL_COOLDOWN_HOURS: '12',
  AUTOMATION_ENABLED: 'false',   // keep scheduled publishing/refill off until explicitly approved
  // ---- category hub + related posts (topical authority plumbing) ----
  BLOG_URL:        '',                    // current custom domain is refreshed from Blogger API
  CATEGORY_HUB:    'content/categories/index.html',
  CATEGORY_PAGE:   'Browse All Categories',
  RELATED_LIMIT:   '4',
  RELATED_ENABLED: 'false'
};

var P = PropertiesService.getScriptProperties();

// GitHub automation uses ONLY the verified GITHUB_PAT property.
// Legacy GITHUB_ACTIONS_TOKEN and GITHUB_TOKEN are intentionally ignored.
var GITHUB_PAT_PROPERTY_ = 'GITHUB_PAT';

function githubPatPropertyName_() {
  var value = P.getProperty(GITHUB_PAT_PROPERTY_);
  return value && String(value).trim() ? GITHUB_PAT_PROPERTY_ : '';
}

function getGitHubPAT_() {
  var token = String(P.getProperty(GITHUB_PAT_PROPERTY_) || '').trim();
  if (!token) {
    throw new Error('GITHUB_PAT is missing. Add the verified PAT under Script Properties.');
  }
  return token;
}

function githubPATFingerprint_(token) {
  var bytes = Utilities.computeDigest(
    Utilities.DigestAlgorithm.SHA_256,
    String(token || ''),
    Utilities.Charset.UTF_8
  );
  return bytes.map(function (b) {
    var unsigned = b < 0 ? b + 256 : b;
    return ('0' + unsigned.toString(16)).slice(-2);
  }).join('').toUpperCase();
}


function setup() {
  Object.keys(DEFAULTS).forEach(function (k) {
    if (!P.getProperty(k)) P.setProperty(k, String(DEFAULTS[k]));
  });
  Logger.log('=== Current settings (edit them in Project Settings > Script Properties) ===');
  Object.keys(DEFAULTS).forEach(function (k) {
    var v = P.getProperty(k) || '';
    Logger.log(k + ' = ' + (k === 'SA_JSON' ? (v ? '[' + v.length + ' chars]' : '(EMPTY)') : v));
  });
  Logger.log('');
  Logger.log('Next: run testConnection(), then createQueuePreviewDraft() for a Blogger draft.');
  Logger.log('Scheduled publishing/refill remain DISABLED until AUTOMATION_ENABLED is explicitly set to true.');
}


/**
 * Apply the 12/day publishing plan to existing Script Properties.
 * Existing hourly publisher and 4-hour refill triggers are reused; none are recreated.
 */
function apply12PostDailyPlan() {
  var values = {
    POST_HOURS: '0,2,4,6,8,10,12,14,16,18,20,22',
    MAX_PER_DAY: '12',
    MANUAL_PER_DAY: '4',
    MIN_GAP_HOURS: '1.9',
    REFILL_MIN_PENDING: '24',
    REFILL_MIN_MANUAL: '8',
    REFILL_MIN_REGULAR: '16',
    REFILL_COUNT: '12',
    REFILL_COOLDOWN_HOURS: '12'
  };
  Object.keys(values).forEach(function (key) {
    P.setProperty(key, values[key]);
    Logger.log(key + ' = ' + values[key]);
  });
  var triggers = ScriptApp.getProjectTriggers();
  var publisherExists = triggers.some(function (trigger) {
    return trigger.getHandlerFunction() === 'publishScheduled';
  });
  var refillExists = triggers.some(function (trigger) {
    return trigger.getHandlerFunction() === 'refillQueueIfLow';
  });
  Logger.log('Existing publishScheduled trigger: ' + (publisherExists ? 'FOUND' : 'MISSING'));
  Logger.log('Existing refillQueueIfLow trigger: ' + (refillExists ? 'FOUND' : 'MISSING'));
  Logger.log('Daily target set to 12 posts: 4 manual + 8 regular. No triggers were created.');
}

function cfg(key, fallback) {
  var v = P.getProperty(key);
  return (v === null || v === '') ? (fallback || DEFAULTS[key] || '') : v;
}

/**
 * HARD PAUSE: stop all scheduled publishing, queue refill, and automated
 * content edits to existing Blogger posts. Safe to run once from Apps Script.
 *
 * This preserves every queue item, Blogger post, backup and progress property.
 * To resume later, an owner must explicitly clear CONTENT_WRITES_PAUSED and
 * set AUTOMATION_ENABLED=true before reinstalling the publishing triggers.
 */
function pauseAllContentAutomation() {
  P.setProperty('AUTOMATION_ENABLED', 'false');
  P.setProperty('CONTENT_WRITES_PAUSED', 'true');

  var pausedHandlers = {
    publishScheduled: true,
    refillQueueIfLow: true,
    auditAmazonProducts: true,
    syncPublishedProductLinks: true,
    applyPublishedArticleEnhancement: true,
    applyPublishedArticleImageUpdate: true,
    refreshAmazonProductImages: true
  };
  var deleted = [];
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    var handler = trigger.getHandlerFunction();
    if (pausedHandlers[handler]) {
      ScriptApp.deleteTrigger(trigger);
      deleted.push(handler);
    }
  });

  var remaining = [];
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    var handler = trigger.getHandlerFunction();
    if (pausedHandlers[handler]) remaining.push(handler);
  });

  Logger.log('CONTENT AUTOMATION HARD PAUSE COMPLETE');
  Logger.log('AUTOMATION_ENABLED=false');
  Logger.log('CONTENT_WRITES_PAUSED=true');
  Logger.log('Deleted managed triggers: ' + (deleted.length ? deleted.join(', ') : 'none found'));
  Logger.log('Remaining managed triggers: ' + (remaining.length ? remaining.join(', ') : 'none'));
  Logger.log('No Blogger posts, queue records, or backups were changed.');

  if (remaining.length) {
    throw new Error('Some content automation triggers remain: ' + remaining.join(', '));
  }
  return {
    automation_enabled: false,
    content_writes_paused: true,
    deleted_triggers: deleted,
    remaining_managed_triggers: remaining
  };
}

// Remove the obsolete manual spending toggle. SerpApi is the primary
// product source; Apify is a separately guarded fallback and stock-audit source.
function removeLegacyPaidLookupToggle_() {
  if (P.getProperty('PAID_LOOKUP_ENABLED') !== null) {
    P.deleteProperty('PAID_LOOKUP_ENABLED');
    Logger.log('Removed obsolete PAID_LOOKUP_ENABLED property; product lookup is automatic on low-queue refill.');
  }
}

// --------------------------------------------------------- service account --
function getAccessToken_() {
  // Use the Google account that owns/runs this Apps Script project.
  // Blogger write access is tied to the signed-in account, not a public
  // service-account identity. The manifest must include the Blogger scope.
  var token = ScriptApp.getOAuthToken();
  if (!token) {
    throw new Error('No Apps Script OAuth token. Run createQueuePreviewDraft() and approve the requested Blogger permissions.');
  }
  return token;
}

function b64url_(str) {
  return Utilities.base64EncodeWebSafe(str).replace(/=+$/, '');
}
function b64urlBytes_(bytes) {
  // computeRsaSha256Signature returns a byte array
  var blob = Utilities.newBlob(bytes);
  return Utilities.base64EncodeWebSafe(blob.getBytes()).replace(/=+$/, '');
}

function bloggerCall_(method, path, payload, params) {
  var url = 'https://blogger.googleapis.com/v3' + path;
  if (params) {
    var qs = Object.keys(params).map(function (k) {
      return encodeURIComponent(k) + '=' + encodeURIComponent(params[k]);
    }).join('&');
    url += '?' + qs;
  }
  var options = {
    method: method,
    headers: { Authorization: 'Bearer ' + getAccessToken_() },
    muteHttpExceptions: true
  };
  if (payload) {
    options.contentType = 'application/json';
    options.payload = JSON.stringify(payload);
  }
  var res = UrlFetchApp.fetch(url, options);
  var code = res.getResponseCode();
  var text = res.getContentText();
  if (code < 200 || code >= 300) {
    if (code === 403) {
      throw new Error(
        'Blogger API 403: the Google account executing this Apps Script does not have permission to create or edit posts. ' +
        'This version uses the signed-in Apps Script account (not the old service account). ' +
        'Confirm that this same Google account owns the blog or is invited as an Author/Admin, accept the Blogger invitation, ' +
        'then run createQueuePreviewDraft() again. Google response: ' + text.slice(0, 300)
      );
    }
    throw new Error('Blogger API ' + code + ': ' + text.slice(0, 400));
  }
  return text ? JSON.parse(text) : {};
}

var AMAZON_ASSOCIATE_DISCLOSURE_ = 'As an Amazon Associate I earn from qualifying purchases.';
var AFFILIATE_LINK_DISCLOSURE_ = 'Disclosure: This article contains affiliate links. We may earn a commission if you purchase through these links, at no additional cost to you.';

function affiliateLinkDisclosureHtml_() {
  return '<p class="disclosure affiliate-link-disclosure" role="note" ' +
    'style="font-size:13px;line-height:1.5;color:#4a525e;background-color:#f6f8fa;' +
    'border-left:3px solid #2e8b27;padding:8px 11px;margin:18px 0 8px;">' +
    AFFILIATE_LINK_DISCLOSURE_ + '</p>';
}

var AMAZON_ASSOCIATE_TAG_ = 'hotr0e-20';

/** Returns true only for a specifically tagged Amazon.com /dp/ASIN product detail page. */
function hasHonestTroveAmazonLink_(html) {
  var value = String(html || '').replace(/&amp;|&#0*38;/gi, '&');
  var anchors = value.match(/<a\b[^>]*>/gi) || [];
  for (var i = 0; i < anchors.length; i++) {
    var match = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(anchors[i]);
    var href = String(match && (match[1] || match[2] || match[3]) || '').trim();
    var directProduct = /^https?:\/\/(?:www\.)?amazon\.com\/dp\/[A-Z0-9]{10}(?:[/?&#]|$)/i.test(href);
    if (directProduct && /[?&]tag=hotr0e-20(?:[&#]|$)/i.test(href)) return true;
  }
  return false;
}

/**
 * Never manufactures affiliate destinations. A post must arrive with a
 * specific product page URL already supplied by verified product metadata.
 */
function ensureAtLeastOneAmazonAffiliateLink_(title, html, labels) {
  var value = String(html || '');
  if (/https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)/i.test(value)) {
    throw new Error('Publishing blocked: Amazon search-result links are prohibited. Use a specific product detail page.');
  }
  if (!hasHonestTroveAmazonLink_(value)) {
    throw new Error('Publishing blocked: no tracked link to a specific Amazon product detail page was found.');
  }
  return value;
}

/**
 * Makes the required Amazon identification statement visible and adds a
 * link-level disclosure immediately before every renderer-owned Amazon CTA.
 * Safe to run repeatedly: an existing disclosure is not duplicated.
 */
function ensureAffiliateDisclosures_(html) {
  var value = String(html || '');
  var associateFound = false;

  value = value.replace(/<p\b[^>]*>[\s\S]*?<\/p\s*>/gi, function(block) {
    var plain = block.replace(/<[^>]+>/g, ' ').replace(/&nbsp;|&#160;/gi, ' ')
      .replace(/&amp;/gi, '&').toLowerCase();
    if (plain.indexOf('as an amazon associate') !== -1) {
      associateFound = true;
      return '<p><em>' + AMAZON_ASSOCIATE_DISCLOSURE_ + '</em></p>';
    }
    return block;
  });
  if (!associateFound) {
    value = '<p><em>' + AMAZON_ASSOCIATE_DISCLOSURE_ + '</em></p>\n' + value;
  }

  var groupCount = 0;
  value = value.replace(
    /<div\b(?=[^>]*\bclass\s*=\s*["'][^"']*\bamazon-cta-group\b[^"']*["'])[^>]*>/gi,
    function(tag, offset, full) {
      groupCount++;
      var before = full.slice(Math.max(0, offset - 700), offset);
      var alreadyAdjacent = /<p\b(?=[^>]*\bclass\s*=\s*["'][^"']*\baffiliate-link-disclosure\b[^"']*["'])[^>]*>[\s\S]*?<\/p\s*>\s*$/i.test(before);
      return alreadyAdjacent ? tag : affiliateLinkDisclosureHtml_() + tag;
    }
  );

  // Older layouts may not wrap buttons in amazon-cta-group. In that case,
  // put a disclosure immediately before each direct Amazon product anchor.
  if (groupCount === 0) {
    value = value.replace(
      /<a\b(?=[^>]*\bhref\s*=\s*["']https?:\/\/(?:www\.)?amazon\.com\/dp\/)[^>]*>/gi,
      function(tag, offset, full) {
        var before = full.slice(Math.max(0, offset - 700), offset);
        var alreadyAdjacent = /<p\b(?=[^>]*\bclass\s*=\s*["'][^"']*\baffiliate-link-disclosure\b[^"']*["'])[^>]*>[\s\S]*?<\/p\s*>\s*$/i.test(before);
        return alreadyAdjacent ? tag : affiliateLinkDisclosureHtml_() + tag;
      }
    );
  }
  return value;
}

function insertPost_(title, html, labels, editorialOnly) {
  var linkedHtml = ensureAtLeastOneAmazonAffiliateLink_(title, html, labels);
  var finalHtml = ensureAffiliateDisclosures_(linkedHtml);
  return bloggerCall_('POST', '/blogs/' + cfg('BLOG_ID') + '/posts',
    { title: title, content: finalHtml, labels: labels || [] });
}

function updatePost_(postId, title, html, labels) {
  var linkedHtml = ensureAtLeastOneAmazonAffiliateLink_(title, html, labels);
  return bloggerCall_('PUT', '/blogs/' + cfg('BLOG_ID') + '/posts/' + postId,
    { title: title, content: ensureAffiliateDisclosures_(linkedHtml), labels: labels || [] });
}

// ------------------------------------------------- links, related, hub page --
/** The blog's current address. Refresh from Blogger so a custom-domain change cannot leave stale links cached. */
function blogUrl_() {
  var cached = String(cfg('BLOG_URL') || '').replace(/\/+$/, '');
  try {
    var blog = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID'));
    var detected = String(blog.url || '').replace(/\/+$/, '');
    if (detected) {
      if (detected !== cached) P.setProperty('BLOG_URL', detected);
      return detected;
    }
  } catch (e) {
    Logger.log('blogUrl_ API refresh: ' + e);
  }
  return cached;
}

/**
 * The Python side writes relative links (/search/label/Kitchen, /p/categories.html)
 * because it cannot know the final blog address. This makes them absolute.
 * Blogger resolves relative hrefs against the dashboard, not the blog, so
 * skipping this step would produce dead links in every post.
 */
function absolutizeLinks_(html) {
  var base = blogUrl_();
  if (!base) return html;
  return String(html)
    .replace(/href="\/search\/label\//g, 'href="' + base + '/search/label/')
    .replace(/href="\/p\/categories\.html"/g, 'href="' + base + '/p/categories.html"');
}


/**
 * Final content guard for every Blogger post.
 * Remove embedded CSS/JS and unwrap all non-Amazon links.
 */
function sanitizePostHtml_(html, meta) {
  var value = String(html || '');
  var allowedSourceUrls = {};
  (meta && meta.research_sources || []).forEach(function (source) {
    var url = String(source && source.source_url || '').trim();
    if (/^https:\/\//i.test(url)) allowedSourceUrls[url] = true;
  });
  value = value.replace(/<style\b[^>]*>[\s\S]*?<\/style\s*>/gi, '');
  value = value.replace(/<script\b[^>]*>[\s\S]*?<\/script\s*>/gi, '');

  var firstTag = value.search(/<[a-z!/][^>]*>/i);
  if (firstTag > 0) {
    var prefix = value.slice(0, firstTag);
    if (/[{}]/.test(prefix) && /(?:^|})\s*[.#@][a-z_-]/i.test(prefix)) {
      value = value.slice(firstTag);
    }
  }

  value = value.replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, function(full, attrs, inner) {
    var match = String(attrs || '').match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i);
    if (!match) return inner || '';

    var href = String(match[1] || match[2] || match[3] || '')
      .replace(/&amp;/gi, '&')
      .replace(/&#0*38;/gi, '&')
      .replace(/&quot;/gi, '"')
      .trim();

    var hostMatch = href.match(/^https?:\/\/([^\/?#:]+)(?::\d+)?/i);
    var host = hostMatch ? hostMatch[1].toLowerCase() : '';
    if (host === 'amazon.com' || /\.amazon\.com$/.test(host) || host === 'amzn.to' || host === 'amzn.com' || host === 'link.amazon') {
      if (/^https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)/i.test(href)) return inner || '';
      return full;
    }
    var imageCredit = /\bdata-image-attribution\s*=\s*["']1["']/i.test(attrs || '');
    if (imageCredit && (host === 'commons.wikimedia.org' || host === 'creativecommons.org')) return full;
    var editorialSource = /\bdata-ht-source\s*=\s*["']1["']/i.test(attrs || '');
    if (editorialSource && allowedSourceUrls[href]) return full;
    if (isInternalBlogHref_(href)) return full;
    return inner || '';
  });

  return value.trim();
}

function isApprovedEditorialSourceHref_(href) {
  var value = String(href || '').trim();
  if (!/^https:\/\//i.test(value)) return false;
  var match = /^https:\/\/([^\/?#]+)/i.exec(value);
  var host = match ? match[1].toLowerCase().replace(/:\d+$/, '') : '';
  return host === 'rtings.com' || host === 'www.rtings.com' ||
    host === 'sony.com' || host === 'www.sony.com' ||
    host === 'lg.com' || host === 'www.lg.com' ||
    host === 'support.lg.com';
}

function isInternalBlogHref_(href) {
  var value = String(href || '').trim();
  if (!/^https?:\/\//i.test(value)) return false;
  var match = /^https?:\/\/([^\/?#]+)/i.exec(value);
  var host = match ? match[1].toLowerCase().replace(/:\d+$/, '') : '';
  var base = String(blogUrl_() || '').replace(/\/$/, '');
  var baseMatch = /^https?:\/\/([^\/?#]+)/i.exec(base);
  var ownHost = baseMatch ? baseMatch[1].toLowerCase() : '';
  return !!host && (host === ownHost || host === 'honesttrove.com' || host === 'www.honesttrove.com');
}

function clusterLabelFor_(meta) {
  return String(meta && meta.cluster_label || '').trim();
}

function clusterPostMatches_(post, meta) {
  if (!post || !meta) return false;
  var clusterLabel = clusterLabelFor_(meta);
  var labels = (post.labels || []).map(function (x) { return String(x).toLowerCase(); });
  if (clusterLabel && labels.indexOf(clusterLabel.toLowerCase()) !== -1) return true;

  var blob = (String(post.title || '') + ' ' + String(post.content || ''))
    .replace(/<[^>]*>/g, ' ').replace(/&nbsp;|&#160;/gi, ' ')
    .replace(/&amp;/gi, '&').toLowerCase();
  var clusterId = String(meta.cluster_id || '').toLowerCase();
  if (clusterId === 'tv-input-lag') {
    return /input\s+lag|input\s+delay|tv\s+latency|television\s+latency/i.test(blob) &&
      (/\btv\b|television|gaming/i.test(blob));
  }
  if (clusterId.indexOf('dr-dennis-gross') !== -1) return /dr\.?\s+dennis gross/i.test(blob);
  if (clusterId.indexOf('alastin') !== -1) return /\balastin\b/i.test(blob);

  var terms = (meta.cluster_terms || []).map(function (x) {
    return String(x || '').toLowerCase().trim();
  }).filter(function (x) { return x.length >= 4; });
  if (!terms.length) return false;
  var hits = 0;
  terms.forEach(function (term) { if (blob.indexOf(term) !== -1) hits++; });
  var niche = String(meta.niche || '').toLowerCase().trim();
  return hits >= 1 && (!niche || labels.indexOf(niche) !== -1 || blob.indexOf(niche) !== -1);
}

function clusterRelatedBlock_(meta, targets) {
  var label = clusterLabelFor_(meta);
  if (!label || !targets || !targets.length) return '';
  var list = targets.map(function (item) {
    if (!item || !item.url || !item.title || !isInternalBlogHref_(item.url)) return '';
    return '<li><a href="' + imageHtmlEscape_(item.url) + '">' +
      imageHtmlEscape_(item.title) + '</a></li>';
  }).filter(Boolean);
  if (!list.length) return '';
  return '<div class="related" data-related-cluster="' + imageHtmlEscape_(String(meta.cluster_id || '')) + '">' +
    '<h3>More guides about ' + imageHtmlEscape_(label) + '</h3><ul>' +
    list.join('') + '</ul></div>';
}

function appendClusterBlock_(html, block) {
  var value = String(html || '');
  value = value.replace(/<div\b(?=[^>]*\bdata-related-cluster=["'][^"']+["'])[^>]*>[\s\S]*?<\/div\s*>/gi, '');
  var placeholder = /<div\b[^>]*\bdata-related=["']1["'][^>]*>\s*<\/div>/i;
  if (!block) return value.replace(placeholder, '');
  if (placeholder.test(value)) return value.replace(placeholder, block);
  if (value.indexOf(block) !== -1) return value;
  var lastDiv = value.toLowerCase().lastIndexOf('</div>');
  if (lastDiv >= 0) return value.slice(0, lastDiv) + block + value.slice(lastDiv);
  return value + block;
}

/**
 * Add a small, highly relevant cluster link block after publication. It links
 * the new page to existing cluster pages and adds a reciprocal link from each
 * matching page back to the new one. No unrelated same-category links are used.
 */
function appendRelated_(post, meta, labels) {
  if (!post || !post.id || !meta || !meta.cluster_id || !clusterLabelFor_(meta)) return null;
  try {
    var live = listBlogPostsByStatus_('LIVE');
    var peers = live.filter(function (candidate) {
      return String(candidate.id) !== String(post.id) && candidate.url &&
        clusterPostMatches_(candidate, meta);
    }).slice(0, 5);

    var current = post;
    if (!current.content) {
      current = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id);
    }
    var outbound = clusterRelatedBlock_(meta, peers);
    var updatedHtml = appendClusterBlock_(String(current.content || ''), outbound);
    var newLabels = (labels || current.labels || []).slice();
    var clusterLabel = clusterLabelFor_(meta);
    if (newLabels.map(String).map(function (x) { return x.toLowerCase(); }).indexOf(clusterLabel.toLowerCase()) === -1) {
      newLabels.push(clusterLabel);
    }
    if (updatedHtml !== String(current.content || '') ||
        JSON.stringify(newLabels) !== JSON.stringify(current.labels || [])) {
      bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id,
        { content: updatedHtml, labels: newLabels });
    }

    var reverseBlock = clusterRelatedBlock_(meta, [{ title: post.title, url: post.url }]);
    peers.forEach(function (peer) {
      try {
        var before = String(peer.content || '');
        if (before.indexOf(String(post.url)) !== -1) return;
        var after = appendClusterBlock_(before, reverseBlock);
        var peerLabels = (peer.labels || []).slice();
        if (peerLabels.map(String).map(function (x) { return x.toLowerCase(); }).indexOf(clusterLabel.toLowerCase()) === -1) {
          peerLabels.push(clusterLabel);
        }
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + peer.id,
          { content: after, labels: peerLabels });
        Logger.log('CLUSTER LINK ADDED: ' + peer.title + ' -> ' + post.title);
        Utilities.sleep(250);
      } catch (peerError) {
        Logger.log('RECIPROCAL CLUSTER LINK FAILED: ' + peer.title + ' | ' + String(peerError).slice(0, 200));
      }
    });
    Logger.log('CLUSTER LINKS: ' + post.title + ' -> ' + peers.length + ' related page(s); cluster=' + clusterLabel);
    return { linked: peers.length, cluster: clusterLabel };
  } catch (err) {
    Logger.log('CLUSTER LINKING FAILED (publication remains intact): ' + String(err).slice(0, 300));
    return null;
  }
}

/**
 * Publish (or refresh) the "Browse all categories" page.
 * It is a Blogger PAGE, not a post: pages never count toward the posting rate,
 * so this cannot contribute to a spam-pattern signal.
 */
function syncCategoryPage() {
  var categoryEnabled = String(cfg('CATEGORIES_ENABLED', 'true')).toLowerCase() !== 'false';
  if (!categoryEnabled) {
    Logger.log('Category hub sync skipped: CATEGORIES_ENABLED=false.');
    return null;
  }

  var blogId = String(cfg('BLOG_ID') || '').trim();
  if (!blogId) throw new Error('Cannot sync category page: BLOG_ID is missing.');

  var rawBase = String(cfg('RAW_BASE') || '');
  while (rawBase.charAt(rawBase.length - 1) === '/') rawBase = rawBase.slice(0, -1);
  var rawUrl = rawBase + '/content/categories/index.html';
  var response = UrlFetchApp.fetch(rawUrl, { muteHttpExceptions: true });
  if (response.getResponseCode() !== 200) {
    throw new Error('Category hub HTML not found in GitHub (HTTP ' + response.getResponseCode() + '). Run queue generation first.');
  }

  var html = response.getContentText();
  html = absolutizeLinks_(html);
  var title = 'Categories';
  var pages = (bloggerCall_('GET', '/blogs/' + blogId + '/pages', { maxResults: 150 }) || {}).items || [];
  var existing = pages.filter(function(page) {
    return String(page.title || '').trim().toLowerCase() === title.toLowerCase();
  })[0] || null;

  if (existing && existing.id) {
    if (String(existing.content || '') === html) {
      Logger.log('Category page is already up to date: ' + title);
      return existing;
    }
    var updated = bloggerCall_('PUT', '/blogs/' + blogId + '/pages/' + existing.id, {
      title: title,
      content: html
    });
    Logger.log('CATEGORY PAGE UPDATED: ' + title + ' -> ' + String(updated.url || 'Blogger page'));
    return updated;
  }

  var created = bloggerCall_('POST', '/blogs/' + blogId + '/pages', {
    title: title,
    content: html
  });
  Logger.log('CATEGORY PAGE CREATED: ' + title + ' -> ' + String(created.url || 'Blogger page'));
  return created;
}

/**
 * One-time cleanup for legacy pages created by the old category-hub workflow.
 * Deletes only the exact generated title and completely empty untitled pages.
 */
function cleanupGeneratedCategoryPages() {
  var blogId = cfg('BLOG_ID');
  var pages = (bloggerCall_('GET', '/blogs/' + blogId + '/pages',
    { maxResults: 150 }).items) || [];
  var deleted = 0;
  pages.forEach(function(page) {
    var title = String(page.title || '').trim().toLowerCase();
    var content = String(page.content || '').replace(/<[^>]*>/g, '').trim();
    var isGeneratedHub = title === 'browse all categories';
    var isEmptyUntitled = !title && !content;
    if (!page.id || (!isGeneratedHub && !isEmptyUntitled)) return;
    bloggerCall_('DELETE', '/blogs/' + blogId + '/pages/' + page.id);
    deleted++;
    Logger.log('Deleted legacy generated page: ' + (page.title || '(empty page)'));
  });
  Logger.log('Legacy category/empty page cleanup complete. Deleted=' + deleted);
  return deleted;
}

// ------------------------------------------------------------- queue state --
function getPublished_() {
  var raw = P.getProperty('PUBLISHED') || '[]';
  try { return JSON.parse(raw); } catch (e) { return []; }
}
function setPublished_(arr) {
  P.setProperty('PUBLISHED', JSON.stringify(arr.slice(-500)));
}
function isPublished_(slug) {
  return getPublished_().some(function (p) { return p.slug === slug; });
}

function isDraftedSlug_(slug) {
  return parseJsonArrayProperty_('BLOG_DRAFT_SLUGS').some(function (value) {
    return String(value) === String(slug);
  });
}

function reserveDraftSlug_(slug) {
  if (!slug) return;
  var list = parseJsonArrayProperty_('BLOG_DRAFT_SLUGS').map(String);
  if (list.indexOf(String(slug)) === -1) list.push(String(slug));
  P.setProperty('BLOG_DRAFT_SLUGS', JSON.stringify(list.slice(-500)));
}

/** True only when every item has a verified, tracked Amazon product detail page. */
var AMAZON_STOCK_MAX_AGE_SECONDS = 24 * 60 * 60;
var AMAZON_STOCK_ALLOWED = { IN_STOCK: true, INSTOCK: true, INSTOCKSCARCE: true };

function productItemStockReady_(item) {
  if (!item) return false;
  var source = String(item.stock_source || '').toLowerCase();
  var status = String(item.availability_type || '').toUpperCase();
  // Automated checks remain preferred. A user-pasted Amazon product page is
  // accepted only when it explicitly showed IN_STOCK and was manually marked
  // verified in the repair manifest; the same 24-hour freshness limit applies.
  var automatedEvidence = source === 'serpapi' || source === 'apify' || source === 'creators_api';
  var verifiedUserPage = source === 'user_amazon_page' && item.manual_verified === true;
  if (!automatedEvidence && !verifiedUserPage) return false;
  var checkedAt = Number(item.stock_checked_at || 0);
  var age = Math.floor(Date.now() / 1000) - checkedAt;
  return !!AMAZON_STOCK_ALLOWED[status] &&
    checkedAt > 0 &&
    age >= 0 &&
    age <= AMAZON_STOCK_MAX_AGE_SECONDS;
}

/** Enforce the current commission and price policy for newly generated articles.
 * Legacy queue entries are grandfathered; the new policy applies only to metadata
 * explicitly marked with selection_policy_version=1.
 */
function productSelectionReady_(meta) {
  var version = Number(meta && meta.selection_policy_version || 0);
  if (version < 1) return true;
  var items = (meta && meta.items) || [];
  if (!items.length) return false;
  var minPrice = 50;
  var minCommission = 3;
  var maxAge = 24 * 60 * 60;
  var now = Math.floor(Date.now() / 1000);
  return items.every(function (item) {
    if (!item) return false;
    if (item.manual_verified === true) return true;
    if (Number(item.commission_rate_percent || 0) < minCommission) return false;
    if (item.selection_override === true) return true;
    var price = Number(item.price_usd || 0);
    var checkedAt = Number(item.price_checked_at || 0);
    var age = now - checkedAt;
    var source = String(item.price_source || '').toLowerCase();
    return price > minPrice &&
      checkedAt > 0 &&
      age >= 0 &&
      age <= maxAge &&
      (source === 'serpapi' || source === 'apify');
  });
}

function amazonAffiliateUrlReady_(url, item) {
  var value = String(url || '').trim();
  var asin = String(item && item.asin || '').trim();
  var canonical = 'https://www.amazon.com/dp/' + asin + '?tag=';
  if (value.indexOf(canonical) === 0) return true;
  // Amazon-owned link.amazon short links are accepted only for manually
  // verified catalogue items; the ASIN remains separately checked above.
  return !!(item && item.manual_verified === true &&
    /^https:\/\/link\.amazon\/[A-Za-z0-9]{6,16}$/i.test(value));
}

/** A product link is eligible only with fresh stock and selection-policy evidence. */
function productLinksReady_(meta) {
  if (!meta || meta.product_links_verified !== true) return false;
  var items = meta.items || [];
  if (!items.length || !productSelectionReady_(meta)) return false;
  var seenAsins = {};
  var seenParents = {};
  return items.every(function (item) {
    if (!item ||
        item.asin_verified !== true ||
        !/^[A-Z0-9]{10}$/.test(String(item.asin || '')) ||
        !productItemStockReady_(item) ||
        !amazonAffiliateUrlReady_(item.url, item)) {
      return false;
    }
    var asin = String(item.asin).toUpperCase();
    var parent = String(item.parent_asin || asin).toUpperCase();
    if (seenAsins[asin] || seenParents[parent]) return false;
    seenAsins[asin] = true;
    seenParents[parent] = true;
    return true;
  });
}

/**
 * Require the new CTA-only layout before previewing or publishing.
 * Each verified Amazon product must have exactly two renderer-owned green
 * buttons (mid-article and final CTA). All other anchors and naked URLs fail.
 */
function isEditorialQueueArticle_(meta) {
  // Disabled by the mandatory product-specific affiliate-link policy.
  // Editorial drafts cannot publish until they carry a verified product ASIN,
  // a direct Amazon product URL and fresh availability evidence.
  return false;
}

function queuePostReady_(meta) {
  return !!meta &&
    meta.quality_status === 'READY' &&
    meta.review_required !== true &&
    meta.publishable !== false &&
    productLinksReady_(meta);
}

/**
 * Strip only hero figures with an explicit, permitted licence and verify the
 * actual image host and attribution links. Never allow arbitrary <img> URLs.
 */
function removePermittedHeroFigures_(html) {
  var valid = true;
  var count = 0;
  var value = String(html || '').replace(/<figure\b([^>]*)>([\s\S]*?)<\/figure\s*>/gi,
    function(full, attrs, inner) {
      var rightsMatch = /\bdata-image-rights\s*=\s*(?:"([^"]*)"|'([^']*)')/i.exec(attrs || '');
      var licenseMatch = /\bdata-image-license\s*=\s*(?:"([^"]*)"|'([^']*)')/i.exec(attrs || '');
      var rights = String(rightsMatch && (rightsMatch[1] || rightsMatch[2]) || '').trim();
      var license = String(licenseMatch && (licenseMatch[1] || licenseMatch[2]) || '').trim();
      var images = inner.match(/<img\b[^>]*>/gi) || [];
      var svgs = inner.match(/<svg\b[^>]*>[\s\S]*?<\/svg\s*>/gi) || [];
      var permitted = false;
      if (rights === 'Original Honest Trove artwork' && license === 'Original artwork') {
        permitted = images.length === 0 && svgs.length > 0;
      } else if (rights === 'StockCake CC0' && license === 'CC0-1.0' &&
          images.length > 0 && !/<a\b|data-image-attribution|img-credit/i.test(inner)) {
        permitted = images.every(function(tag) {
          var srcMatch = /\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(tag);
          var src = String(srcMatch && (srcMatch[1] || srcMatch[2] || srcMatch[3]) || '').replace(/&amp;/gi, '&');
          return /^https:\/\/images\.stockcake\.com\//i.test(src);
        });
      }
      if (!permitted) {
        valid = false;
        return full;
      }
      count++;
      return ' ';
    }
  );
  if (/<figure\b/i.test(value)) valid = false;
  return { html: value, valid: valid, count: count };
}

function editorialArticleLayoutReady_(html, meta) {
  if (!isEditorialQueueArticle_(meta)) return false;
  var value = String(html || '');
  if (/table\s+of\s+contents|class=["'][^"']*\btoc\b|aria-label=["']table of contents/i.test(value)) return false;
  if (/amazon-cta|data-owner=["']renderer["']|amazon\.com\/dp\//i.test(value)) return false;

  var heroCheck = removePermittedHeroFigures_(value);
  if (!heroCheck.valid || !heroCheck.count) return false;
  value = heroCheck.html;
  if (/<img\b/i.test(value)) return false;

  var valid = true;
  value.replace(/<a\b([^>]*)>/gi, function (tag, attrs) {
    var hrefMatch = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs || '');
    var href = hrefMatch ? String(hrefMatch[1] || hrefMatch[2] || hrefMatch[3] || '').replace(/&amp;/gi, '&') : '';
    var markedSource = /\bdata-ht-source\s*=\s*["']1["']/i.test(attrs || '');
    var allowedAffiliateSearch = /^https:\/\/www\.amazon\.com\/s\?k=[^&]+&tag=hotr0e-20$/i.test(href);
    if (!isInternalBlogHref_(href) &&
        !(markedSource && isApprovedEditorialSourceHref_(href)) &&
        !allowedAffiliateSearch) valid = false;
    return tag;
  });
  if (!valid) return false;

  var textOnly = value
    .replace(/<a\b[^>]*>[\s\S]*?<\/a\s*>/gi, ' ')
    .replace(/<svg\b[^>]*>[\s\S]*?<\/svg\s*>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;|&#160;/gi, ' ');
  if (/(?:https?:\/\/|www\.)\S+/i.test(textOnly)) return false;
  var words = textOnly.match(/[A-Za-z0-9][A-Za-z0-9'’-]*/g) || [];
  return words.length >= 550 && /<h2\b/i.test(value);
}

function amazonButtonLayoutReady_(html, meta) {
  var value = String(html || '');
  var items = (meta && meta.items) || [];
  if (!items.length) return false;
  if (isEditorialQueueArticle_(meta)) return false;
  if (/table\s+of\s+contents|class=["'][^"']*\btoc\b|aria-label=["']table of contents/i.test(value)) return false;

  var heroCheck = removePermittedHeroFigures_(value);
  if (!heroCheck.valid) return false;
  value = heroCheck.html;
  if (/<img\b/i.test(value)) return false;
  var withoutAnchors = value.replace(/<a\b[^>]*>[\s\S]*?<\/a\s*>/gi, '');
  withoutAnchors = withoutAnchors.replace(/<svg\b[^>]*>[\s\S]*?<\/svg\s*>/gi, '');
  if (/(?:https?:\/\/|www\.)\S+/i.test(withoutAnchors)) return false;

  var expected = {};
  items.forEach(function (item) {
    var url = String(item && item.url || '').replace(/&amp;/gi, '&').trim();
    if (!url || !amazonAffiliateUrlReady_(url, item)) return;
    expected[url] = 0;
  });
  if (Object.keys(expected).length !== items.length) return false;

  var allAnchors = value.match(/<a\b[^>]*>/gi) || [];
  var anchors = [];
  for (var j = 0; j < allAnchors.length; j++) {
    var imageAttrs = allAnchors[j];
    if (/\bdata-image-attribution\s*=\s*["']1["']/i.test(imageAttrs)) {
      var imageHrefMatch = imageAttrs.match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i);
      var imageHref = imageHrefMatch ? String(imageHrefMatch[1] || imageHrefMatch[2] || imageHrefMatch[3] || '').replace(/&amp;/gi, '&') : '';
      var imageHostMatch = /^https?:\/\/([^\/?#]+)/i.exec(imageHref);
      var imageHost = imageHostMatch ? imageHostMatch[1].toLowerCase().replace(/:\d+$/, '') : '';
      if (imageHost !== 'commons.wikimedia.org' && imageHost !== 'creativecommons.org') return false;
      continue;
    }
    if (/\bdata-ht-source\s*=\s*["']1["']/i.test(imageAttrs)) {
      var sourceHrefMatch = imageAttrs.match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i);
      var sourceHref = sourceHrefMatch ? String(sourceHrefMatch[1] || sourceHrefMatch[2] || sourceHrefMatch[3] || '').replace(/&amp;/gi, '&').trim() : '';
      var allowedSources = {};
      (meta && meta.research_sources || []).forEach(function (source) {
        var allowedUrl = String(source && source.source_url || '').trim();
        if (allowedUrl) allowedSources[allowedUrl] = true;
      });
      if (!/^https:\/\//i.test(sourceHref) || !allowedSources[sourceHref]) return false;
      continue;
    }
    anchors.push(allAnchors[j]);
  }
  if (anchors.length !== items.length * 2) return false;
  for (var i = 0; i < anchors.length; i++) {
    var attrs = anchors[i];
    var hrefMatch = attrs.match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i);
    var classMatch = attrs.match(/\bclass\s*=\s*["']([^"']*)["']/i);
    var ownerMatch = attrs.match(/\bdata-owner\s*=\s*["']renderer["']/i);
    if (!hrefMatch || !classMatch || !ownerMatch) return false;
    var classes = String(classMatch[1] || '').split(/\s+/);
    if (classes.indexOf('amazon-cta') === -1) return false;
    var href = String(hrefMatch[1] || hrefMatch[2] || hrefMatch[3] || '')
      .replace(/&amp;/gi, '&').trim();
    if (!Object.prototype.hasOwnProperty.call(expected, href)) return false;
    expected[href]++;
  }
  return items.every(function (item) {
    var url = String(item.url || '').replace(/&amp;/gi, '&').trim();
    return expected[url] === 2;
  });
}
function countPublishedToday_() {
  var today = Utilities.formatDate(new Date(), cfg('TZ'), 'yyyy-MM-dd');
  return getPublished_().filter(function (p) { return (p.ts || '').indexOf(today) === 0; }).length;
}
function lastPublishTime_() {
  var list = getPublished_();
  return list.length ? new Date(list[list.length - 1].ts).getTime() : 0;
}

/** Classify an article as manual only when every linked product came from the user's ASIN catalogue. */
function isManualArticle_(meta) {
  var items = (meta && meta.items) || [];
  return items.length > 0 && items.every(function (item) {
    return item && item.manual_verified === true;
  });
}

/** Count today's manually curated publications, including legacy rows by queue metadata. */
function countPublishedManualToday_(queuePosts) {
  var today = Utilities.formatDate(new Date(), cfg('TZ'), 'yyyy-MM-dd');
  var bySlug = {};
  (queuePosts || []).forEach(function (meta) {
    if (meta && meta.slug) bySlug[String(meta.slug)] = meta;
  });
  return getPublished_().filter(function (post) {
    if (!post || String(post.ts || '').indexOf(today) !== 0) return false;
    if (post.manual_verified === true) return true;
    if (post.manual_verified === false) return false;
    return isManualArticle_(bySlug[String(post.slug || '')]);
  }).length;
}


function parseJsonArrayProperty_(name) {
  try {
    var value = JSON.parse(P.getProperty(name) || '[]');
    return Array.isArray(value) ? value : [];
  } catch (e) {
    Logger.log('Invalid JSON in Script Property ' + name);
    return [];
  }
}

/** Build the ASIN/parent-ASIN reservation set for products already on the blog. */
function reservedProductSets_(queuePosts) {
  var usedAsins = {};
  var usedParents = {};
  parseJsonArrayProperty_('BLOG_EXTERNAL_ASINS').forEach(function (asin) {
    asin = String(asin || '').toUpperCase();
    if (/^[A-Z0-9]{10}$/.test(asin)) usedAsins[asin] = true;
  });
  parseJsonArrayProperty_('BLOG_EXTERNAL_PARENT_ASINS').forEach(function (asin) {
    asin = String(asin || '').toUpperCase();
    if (/^[A-Z0-9]{10}$/.test(asin)) usedParents[asin] = true;
  });

  var reservedSlugs = {};
  parseJsonArrayProperty_('BLOG_RESERVED_SLUGS').forEach(function (slug) {
    reservedSlugs[String(slug)] = true;
  });
  getPublished_().forEach(function (post) {
    if (post && post.slug) reservedSlugs[String(post.slug)] = true;
  });
  (queuePosts || []).forEach(function (meta) {
    if (!meta || !reservedSlugs[String(meta.slug || '')]) return;
    (meta.items || []).forEach(function (item) {
      var asin = String(item && item.asin || '').toUpperCase();
      var parent = String(item && item.parent_asin || asin).toUpperCase();
      if (/^[A-Z0-9]{10}$/.test(asin)) usedAsins[asin] = true;
      if (/^[A-Z0-9]{10}$/.test(parent)) usedParents[parent] = true;
    });
  });
  return { asins: usedAsins, parents: usedParents };
}

function articleUsesReservedProducts_(meta, reserved) {
  var localAsins = {};
  var localParents = {};
  var items = (meta && meta.items) || [];
  for (var i = 0; i < items.length; i++) {
    var item = items[i] || {};
    var asin = String(item.asin || '').toUpperCase();
    var parent = String(item.parent_asin || asin).toUpperCase();
    if (!asin || !parent) return true;
    if (reserved.asins[asin] || reserved.parents[parent] ||
        localAsins[asin] || localParents[parent]) return true;
    localAsins[asin] = true;
    localParents[parent] = true;
  }
  return false;
}

function reserveArticleProducts_(meta, reserved) {
  (meta.items || []).forEach(function (item) {
    var asin = String(item && item.asin || '').toUpperCase();
    var parent = String(item && item.parent_asin || asin).toUpperCase();
    if (/^[A-Z0-9]{10}$/.test(asin)) reserved.asins[asin] = true;
    if (/^[A-Z0-9]{10}$/.test(parent)) reserved.parents[parent] = true;
  });
}

// ---------------------------------------------------------- circuit breaker --
function breakerOpen_() {
  var until = Number(P.getProperty('BREAKER_UNTIL') || 0);
  if (until && new Date().getTime() < until) {
    var mins = Math.round((until - new Date().getTime()) / 60000);
    Logger.log('Circuit breaker OPEN - ' + mins + ' min remaining. Last error: ' + (P.getProperty('LAST_ERROR') || ''));
    return true;
  }
  return false;
}
function recordFailure_(err) {
  var n = Number(P.getProperty('FAIL_COUNT') || 0) + 1;
  P.setProperty('FAIL_COUNT', String(n));
  P.setProperty('LAST_ERROR', String(err).slice(0, 400));
  if (n >= 3) {
    P.setProperty('BREAKER_UNTIL', String(new Date().getTime() + 24 * 3600 * 1000));
    notify_('AutoBlog stopped itself',
      'After 3 consecutive failures the publisher paused for 24 hours to protect your Blogger account.\n\n' +
      'Last error:\n' + String(err).slice(0, 800) + '\n\n' +
      'Fix the cause, then clear FAIL_COUNT / BREAKER_UNTIL in Script Properties (or run resetBreaker()).');
  }
}
function recordSuccess_() {
  P.setProperty('FAIL_COUNT', '0');
  P.deleteProperty('BREAKER_UNTIL');
  P.deleteProperty('LAST_ERROR');
}
function resetBreaker() {
  P.setProperty('FAIL_COUNT', '0');
  P.deleteProperty('BREAKER_UNTIL');
  P.deleteProperty('LAST_ERROR');
  Logger.log('Breaker reset.');
}

// ------------------------------------------------------------------- notify --
function notify_(subject, body) {
  var to = String(cfg('NOTIFY_EMAIL') || '').trim();
  if (!to) {
    try {
      to = String(Session.getEffectiveUser().getEmail() || Session.getActiveUser().getEmail() || '').trim();
    } catch (identityError) {
      Logger.log('Could not resolve the executing Google account for email notification: ' + identityError);
    }
  }
  if (!to) {
    Logger.log('Notification skipped: set NOTIFY_EMAIL in Script Properties; executing account email was unavailable.');
    return;
  }
  try {
    MailApp.sendEmail(to, '[Honest Trove] ' + subject, body);
    Logger.log('Email notification sent to the configured/executing account: ' + to);
  } catch (e) {
    Logger.log('notify failed: ' + e);
  }
}

// ------------------------------------------------------------------ fetching --
function fetchJson_(url) {
  var res = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) throw new Error('HTTP ' + res.getResponseCode() + ' for ' + url);
  return JSON.parse(res.getContentText());
}
function fetchText_(url) {
  var res = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) throw new Error('HTTP ' + res.getResponseCode() + ' for ' + url);
  return res.getContentText();
}

// ==================================================== THE MAIN ENTRY POINT ===
/**
 * Triggered every hour. Publishes when the hour matches POST_HOURS.
 */
function publishScheduled() {
  if (String(cfg('AUTOMATION_ENABLED', 'false')).toLowerCase() !== 'true') {
    Logger.log('Scheduled publishing is paused: AUTOMATION_ENABLED is not true.');
    return;
  }
  var tz = cfg('TZ');
  var now = new Date();
  var hour = Number(Utilities.formatDate(now, tz, 'H'));
  var hours = String(cfg('POST_HOURS')).split(',').map(function (h) { return Number(String(h).trim()); });

  Logger.log(Utilities.formatDate(now, tz, 'yyyy-MM-dd HH:mm') + ' ' + tz + ' | posting hours: ' + hours.join(','));

  if (hours.indexOf(hour) === -1) { Logger.log('Not a posting hour - exiting.'); return; }
  if (breakerOpen_()) return;

  // random delay inside the hour -> no machine-perfect timestamps
  var jitterMax = Math.min(Number(cfg('JITTER_MAX') || 240), 240);
  var jitter = Math.floor(Math.random() * jitterMax);
  Logger.log('Humanising delay: sleeping ' + jitter + 's');
  Utilities.sleep(jitter * 1000);

  try {
    publishNext_(1);
  } catch (err) {
    recordFailure_(err);
    Logger.log('FAILED: ' + err);
    notify_('publish failed', String(err).slice(0, 800));
  }
}

function publishNext_(howMany) {
  if (String(cfg('AUTOMATION_ENABLED', 'false')).toLowerCase() !== 'true') {
    Logger.log('Publishing is HARD PAUSED: AUTOMATION_ENABLED is not true.');
    return 0;
  }
  var maxPerDay = Math.max(1, Math.min(12, Number(cfg('MAX_PER_DAY') || 12)));
  var alreadyToday = countPublishedToday_();
  if (alreadyToday >= maxPerDay) { Logger.log('Daily cap reached (' + alreadyToday + '/' + maxPerDay + ').'); return 0; }

  var minGap = Number(cfg('MIN_GAP_HOURS') || 1.9) * 3600 * 1000;
  if (lastPublishTime_() && (new Date().getTime() - lastPublishTime_()) < minGap) {
    Logger.log('Too soon after the last post - skipping.');
    return 0;
  }

  var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
  var posts = index.posts || [];
  var manualPerDay = Math.max(0, Math.min(maxPerDay, Number(cfg('MANUAL_PER_DAY') || 4)));
  var manualAlreadyToday = countPublishedManualToday_(posts);
  var manualTargetForNext = Math.min(
    manualPerDay,
    Math.ceil((alreadyToday + 1) * manualPerDay / maxPerDay)
  );
  var preferManual = manualAlreadyToday < manualTargetForNext;

  // Decide the fallback stream now, but do not infer availability from metadata alone.
  // A candidate is only truly eligible after the same stock, reservation, CTA-layout,
  // duplicate-title and duplicate-content checks used by the publish loop below.
  var fallbackIsManual = !preferManual;
  var manualCapAllowsFallback = !fallbackIsManual || manualAlreadyToday < manualPerDay;
  var publishPasses = [preferManual];
  if (manualCapAllowsFallback) publishPasses.push(fallbackIsManual);

  Logger.log(
    'Daily mix: total=' + alreadyToday + '/' + maxPerDay +
    ', manual=' + manualAlreadyToday + '/' + manualPerDay +
    ', next selected type=' + (preferManual ? 'MANUAL' : 'REGULAR')
  );

  // Keep selection priority within each type. Pinned articles remain first.
  posts.sort(function (a, b) {
    var aPinned = a && a.publish_next === true ? 1 : 0;
    var bPinned = b && b.publish_next === true ? 1 : 0;
    if (aPinned !== bPinned) return bPinned - aPinned;
    var aPreferred = isManualArticle_(a) === preferManual ? 0 : 1;
    var bPreferred = isManualArticle_(b) === preferManual ? 0 : 1;
    if (aPreferred !== bPreferred) return aPreferred - bPreferred;
    return Number(b && b.selection_priority || 0) - Number(a && a.selection_priority || 0);
  });
  Logger.log('Queue size: ' + posts.length);

  var reserved = reservedProductSets_(posts);
  // Fail closed on any existing article collision, including Blogger drafts.
  var existingBloggerPosts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var existingTitleKeys = {};
  existingBloggerPosts.forEach(function (post) {
    var key = normalizedArticleTitleKey_(post.title || '');
    if (key) existingTitleKeys[key] = true;
  });
  var done = 0;
  for (var passIndex = 0; passIndex < publishPasses.length && done < howMany; passIndex++) {
    var passManual = publishPasses[passIndex];
    if (passIndex > 0) {
      Logger.log(
        'No post passed all checks in the preferred ' +
        (preferManual ? 'MANUAL' : 'REGULAR') +
        ' stream; trying ' + (passManual ? 'MANUAL' : 'REGULAR') +
        ' fallback after stock, reservation, CTA-layout and duplicate checks.'
      );
    }
    for (var i = 0; i < posts.length && done < howMany; i++) {
    var meta = posts[i];
    if (!meta || !meta.slug || isPublished_(meta.slug)) continue;
    if (isDraftedSlug_(meta.slug)) {
      Logger.log('Skipping article: it already exists as a Blogger draft: ' + meta.slug);
      continue;
    }
    if (meta.review_required === true) {
      Logger.log('Skipping article pending editorial review: ' + meta.slug);
      continue;
    }
    if (meta.quality_status !== 'READY' || meta.publishable === false) {
      Logger.log('Skipping article: content-quality audit is not READY: ' + meta.slug +
        ' | ' + String(meta.quality_flags || []).slice(0, 300));
      continue;
    }
    if (isManualArticle_(meta) !== passManual && meta.publish_next !== true) {
      Logger.log('Skipping article to preserve the daily manual/regular mix: ' + meta.slug);
      continue;
    }
    if (meta.publish_next === true) {
      Logger.log('PINNED NEXT ARTICLE: publishing ahead of the normal manual/regular mix: ' + meta.slug);
    }
    var editorialOnly = isEditorialQueueArticle_(meta);
    if (!editorialOnly && !productLinksReady_(meta)) {
      Logger.log('Skipping article: fresh Amazon in-stock verification is missing or expired: ' + meta.slug);
      continue;
    }
    if (articleUsesReservedProducts_(meta, reserved)) {
      Logger.log('Skipping article: one or more Amazon products are already used by another live/scheduled/published article: ' + meta.slug);
      continue;
    }
    if (Number(meta.layout_version || 0) < 4) {
      Logger.log('Skipping legacy article layout (v4 required): ' + meta.slug);
      continue;
    }
    if (countPublishedToday_() >= maxPerDay) break;

    var html = fetchText_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/' + meta.html_file);
    var layoutReady = editorialOnly
      ? editorialArticleLayoutReady_(html, meta)
      : amazonButtonLayoutReady_(html, meta);
    if (!layoutReady) {
      Logger.log('Skipping article: ' + (editorialOnly
        ? 'editorial layout/link validation failed: '
        : 'Amazon CTA button layout is missing or contains other links: ') + meta.slug);
      continue;
    }
    var titleKey = normalizedArticleTitleKey_(meta.title || '');
    if ((titleKey && existingTitleKeys[titleKey]) ||
        isDuplicateArticleContent_(html, meta.title, existingBloggerPosts)) {
      Logger.log('Skipping duplicate article: matching title/body already exists in Blogger: ' + meta.title);
      continue;
    }
    if (String(cfg('AUTOMATION_ENABLED', 'false')).toLowerCase() !== 'true') {
      Logger.log('Publishing stopped immediately before Blogger insert: AUTOMATION_ENABLED is not true.');
      return done;
    }
    var labels = (meta.labels || []).filter(Boolean);

    html = sanitizePostHtml_(html, meta);
    var post = insertPost_(meta.title, html, labels, editorialOnly);
    appendRelated_(post, meta, labels);
    var manualArticle = isManualArticle_(meta);

    // bonuses - never allowed to break the publish itself
    var published = getPublished_();
    published.push({
      slug: meta.slug,
      post_id: post.id,
      url: post.url,
      title: meta.title,
      niche: meta.niche || '',
      category: meta.category_label || '',
      ts: Utilities.formatDate(new Date(), cfg('TZ'), 'yyyy-MM-dd HH:mm:ss'),
      words: meta.words || 0,
      source: meta.source || '',
      manual_verified: manualArticle
    });
    setPublished_(published);
    reserveArticleProducts_(meta, reserved);
    existingBloggerPosts.push({ title: meta.title, content: html, status: 'LIVE' });
    if (titleKey) existingTitleKeys[titleKey] = true;
    recordSuccess_();
    done++;
    Logger.log('PUBLISHED (' + (manualArticle ? 'MANUAL' : 'REGULAR') + '): ' + meta.title + ' -> ' + post.url);
    notifyOnSuccess_(meta, post);
    if (done < howMany) Utilities.sleep(20000 + Math.floor(Math.random() * 40000));
    }
  }

  if (done === 0) {
    Logger.log('Nothing eligible to publish in the required daily mix slot.');
    if (posts.length === 0) notify_('queue is empty', 'The GitHub queue has no articles. Check the generate-daily workflow.');
  }
  return done;
}
function notifyOnSuccess_(meta, post) {
  if (String(cfg('NOTIFY_ON_SUCCESS', 'true')).toLowerCase() === 'false') return;
  var url = String(post && post.url || '').trim();
  if (!url) {
    Logger.log('Publication notification skipped: Blogger did not return a permalink.');
    return;
  }
  var publishedAt = Utilities.formatDate(new Date(), cfg('TZ'), 'yyyy-MM-dd HH:mm:ss');
  var body = 'Your Honest Trove article has been published successfully.\n\n' +
    'Title: ' + String(meta && meta.title || '') + '\n' +
    'Published: ' + publishedAt + ' (' + cfg('TZ') + ')\n' +
    'Blogger URL: ' + url + '\n\n' +
    'ASIN: ' + String(meta && meta.items && meta.items[0] && meta.items[0].asin || '');
  notify_('article published: ' + String(meta && meta.title || ''), body);
}

// ---------------------------------------------------------------- utilities --
/** Installs the publishing trigger and the automatic queue-refill checker. */
function installTrigger() {
  var requiredHandlers = {
    publishScheduled: function () {
      ScriptApp.newTrigger('publishScheduled').timeBased().everyHours(1).create();
    },
    refillQueueIfLow: function () {
      ScriptApp.newTrigger('refillQueueIfLow').timeBased().everyHours(4).create();
    },
    syncPublishedProductLinks: function () {
      ScriptApp.newTrigger('syncPublishedProductLinks').timeBased().everyHours(4).create();
    }
  };
  var managedHandlers = {
    publishScheduled: true,
    refillQueueIfLow: true,
    auditAmazonProducts: true,
    syncPublishedProductLinks: true,
    applyPublishedArticleEnhancement: true,
    applyPublishedArticleImageUpdate: true
  };
  var existing = ScriptApp.getProjectTriggers();
  if (String(cfg('AUTOMATION_ENABLED', 'false')).toLowerCase() !== 'true') {
    existing.forEach(function (trigger) {
      if (managedHandlers[trigger.getHandlerFunction()]) ScriptApp.deleteTrigger(trigger);
    });
    Logger.log('Automation remains DISABLED. Set Script Property AUTOMATION_ENABLED=true only after the Blogger draft is approved.');
    return;
  }

  // Remove only the obsolete paid audit trigger. Preserve valid publisher,
  // refill and sync triggers so repeated runs cannot create duplicates.
  existing.forEach(function (trigger) {
    if (trigger.getHandlerFunction() === 'auditAmazonProducts') {
      ScriptApp.deleteTrigger(trigger);
    }
  });

  var present = {};
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    present[trigger.getHandlerFunction()] = true;
  });
  Object.keys(requiredHandlers).forEach(function (handler) {
    if (!present[handler]) {
      requiredHandlers[handler]();
      Logger.log('Created missing trigger: ' + handler);
    } else {
      Logger.log('Existing trigger preserved: ' + handler);
    }
  });

  var verified = {};
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    var handler = trigger.getHandlerFunction();
    verified[handler] = (verified[handler] || 0) + 1;
  });
  ['publishScheduled', 'refillQueueIfLow', 'syncPublishedProductLinks'].forEach(function (handler) {
    Logger.log('Verified trigger ' + handler + ': ' + (verified[handler] || 0));
  });
  var missing = ['publishScheduled', 'refillQueueIfLow', 'syncPublishedProductLinks']
    .filter(function (handler) { return !verified[handler]; });
  if (missing.length) {
    throw new Error('Required triggers were not registered: ' + missing.join(', ') +
      '. Check the executing Google account and Apps Script trigger quota.');
  }
  Logger.log('Posting hours: ' + cfg('POST_HOURS') + ' (' + cfg('TZ') + ')');
  Logger.log('Automatic paid stock audit is paused; no Apify workflow will be dispatched.');
}

/**
 * Automatically dispatches the GitHub refill workflow when fewer than
 * REFILL_MIN_PENDING unpublished, approved v4 articles remain.
 *
 * Requires the verified Script Property GITHUB_PAT with a fine-grained GitHub token
 * that has Actions: Read and write on the Honest Trove automation repository.
 */
function refillQueueIfLow() {
  if (String(cfg('AUTOMATION_ENABLED', 'false')).toLowerCase() !== 'true') {
    Logger.log('Automatic queue refill is paused: AUTOMATION_ENABLED is not true.');
    return;
  }
  removeLegacyPaidLookupToggle_();
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Refill check skipped: another script execution holds the lock.');
    return;
  }

  try {
    var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
    var posts = index.posts || [];
    var pendingPosts = posts.filter(function (p) {
      return p && p.slug &&
        Number(p.layout_version || 0) >= 4 &&
        p.review_required !== true &&
        productLinksReady_(p) &&
        !isPublished_(p.slug);
    });
    var pending = pendingPosts.length;
    var pendingManual = pendingPosts.filter(isManualArticle_).length;
    var pendingRegular = pending - pendingManual;

    var threshold = Math.max(1, Number(cfg('REFILL_MIN_PENDING', '24')));
    var manualThreshold = Math.max(1, Number(cfg('REFILL_MIN_MANUAL', '8')));
    var regularThreshold = Math.max(1, Number(cfg('REFILL_MIN_REGULAR', '16')));
    var refillCount = Math.max(1, Math.min(12, Number(cfg('REFILL_COUNT', '12'))));
    Logger.log(
      'Automatic refill check: total=' + pending + '/' + threshold +
      ', manual=' + pendingManual + '/' + manualThreshold +
      ', regular=' + pendingRegular + '/' + regularThreshold
    );

    if (pending >= threshold &&
        pendingManual >= manualThreshold &&
        pendingRegular >= regularThreshold) {
      Logger.log('Queue is healthy in both article streams. No refill needed.');
      return;
    }
    Logger.log('Refill required: total or one article stream is below its safety buffer.');

    var cooldownMs = Math.max(1, Number(cfg('REFILL_COOLDOWN_HOURS', '12'))) * 3600 * 1000;
    var lastDispatch = Number(P.getProperty('REFILL_LAST_DISPATCH_MS') || 0);
    var remainingMs = cooldownMs - (Date.now() - lastDispatch);
    if (lastDispatch && remainingMs > 0) {
      Logger.log('Refill cooldown active for another ' + Math.ceil(remainingMs / 60000) + ' minutes.');
      return;
    }

    var token = getGitHubPAT_();
    if (!token) {
      Logger.log('GITHUB_PAT is missing. Add the verified fine-grained token under Script Properties.');
      return;
    }

    var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
    var url = 'https://api.github.com/repos/' + repo +
      '/actions/workflows/refill-queue.yml/dispatches';
    var response = UrlFetchApp.fetch(url, {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: 'Bearer ' + token,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28'
      },
      payload: JSON.stringify({
        ref: 'main',
        inputs: {
          count: String(refillCount),
          mode: 'auto',
          // Refill uses SerpApi first. Apify is a separately guarded fallback;
          // the GitHub spend variables must also allow each paid provider.
          allow_paid_lookup: true,
          focus: 'mixed'
        }
      }),
      muteHttpExceptions: true
    });

    var status = response.getResponseCode();
    if (status !== 204) {
      throw new Error('GitHub workflow dispatch failed (' + status + '): ' +
        response.getContentText().slice(0, 500));
    }

    P.setProperty('REFILL_LAST_DISPATCH_MS', String(Date.now()));
    Logger.log('REFILL DISPATCHED: GitHub will generate up to ' + refillCount + ' new articles.');
  } catch (err) {
    Logger.log('AUTOMATIC REFILL ERROR: ' + err);
    notify_('Honest Trove automatic refill failed', String(err).slice(0, 800));
  } finally {
    lock.releaseLock();
  }
}

/**
 * Start a dedicated generation run for the 29 user-supplied, manually verified
 * products. This bypasses the normal queue-refill cooldown, disables paid
 * Amazon lookups, and only writes new articles into the GitHub queue.
 * It does not publish to Blogger or change existing triggers.
 */
function startManualProductGeneration() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Manual product generation was not started: another script execution is active.');
    return;
  }

  try {
    var token = getGitHubPAT_();
    var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
    var headers = {
      Authorization: 'Bearer ' + token,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28'
    };

    // Prevent duplicate dispatches while a refill workflow is already running.
    var runsResponse = UrlFetchApp.fetch(
      'https://api.github.com/repos/' + repo + '/actions/runs?branch=main&per_page=20',
      { method: 'get', headers: headers, muteHttpExceptions: true }
    );
    var runsCode = runsResponse.getResponseCode();
    if (runsCode !== 200) {
      throw new Error('Could not check active GitHub workflows (HTTP ' + runsCode + '): ' +
        runsResponse.getContentText().slice(0, 300));
    }

    var runsData = JSON.parse(runsResponse.getContentText() || '{}');
    var runs = runsData.workflow_runs || [];
    var activeRun = runs.some(function (run) {
      var workflowPath = String(run.path || '').toLowerCase();
      return workflowPath.indexOf('refill-queue.yml') !== -1 &&
        run.event === 'workflow_dispatch' &&
        (run.status === 'queued' || run.status === 'in_progress');
    });
    if (activeRun) {
      Logger.log('Manual product generation was not dispatched: refill-queue.yml is already queued or running.');
      return;
    }

    var url = 'https://api.github.com/repos/' + repo +
      '/actions/workflows/refill-queue.yml/dispatches';
    var response = UrlFetchApp.fetch(url, {
      method: 'post',
      contentType: 'application/json',
      headers: headers,
      payload: JSON.stringify({
        ref: 'main',
        inputs: {
          count: '6',
          mode: 'auto',
          allow_paid_lookup: false,
          focus: 'manual_products'
        }
      }),
      muteHttpExceptions: true
    });

    var statusCode = response.getResponseCode();
    if (statusCode !== 204) {
      throw new Error('Manual product generation dispatch failed (HTTP ' + statusCode + '): ' +
        response.getContentText().slice(0, 500));
    }

    Logger.log('MANUAL PRODUCT GENERATION DISPATCHED: up to 6 articles.');
    Logger.log('Source: data/products.csv | manual_verified=true | 10% commission as supplied.');
    Logger.log('Automated Amazon lookups: DISABLED (SerpApi and Apify).');
    Logger.log('Blogger publishing: NOT requested; articles will be added to the GitHub queue only.');
  } catch (err) {
    Logger.log('MANUAL PRODUCT GENERATION FAILED: ' + err);
  } finally {
    lock.releaseLock();
  }
}

/** Connectivity + permission check (run once after setup). */
function testConnection() {
  try {
    var blog = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID'));
    Logger.log('OK  blog name : ' + blog.name);
    Logger.log('OK  blog url  : ' + blog.url);
    Logger.log('OK  account   : using the Google account currently running this Apps Script');
    var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
    Logger.log('OK  queue     : ' + (index.count || 0) + ' articles waiting');
    Logger.log('OK  published : ' + getPublished_().length + ' so far');
    Logger.log('OK  blog url  : ' + (blogUrl_() || '(unknown)'));
    Logger.log('');
    Logger.log('Blogger connection and queue access are working.');
    Logger.log('Next safe step: run createQueuePreviewDraft() and inspect the draft in Blogger.');
    Logger.log('Do not run installTrigger() until the draft is approved and AUTOMATION_ENABLED is explicitly true.');
  } catch (err) {
    Logger.log('FAILED: ' + err);
    Logger.log('');
    Logger.log('Checklist:');
    Logger.log(' 1. The Google account currently running Apps Script must own the blog or be invited as Author/Admin');
    Logger.log(' 2. Blogger API v3 is enabled in that Google Cloud project');
    Logger.log(' 3. Accept any Blogger invitation sent to that Google account');
    Logger.log(' 4. BLOG_ID is correct (from the blog URL: blogger.com/blog/posts/1234567890)');
    Logger.log(' 5. RAW_BASE points at a PUBLIC repo raw URL, branch included');
  }
}



/**
 * Create a Blogger draft from the next pending article with the approved V4 layout.
 * Does not mark the item published, modify the queue or publish live.
 */
function createQueuePreviewDraft() {
  var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
  var state = fetchJson_(cfg('RAW_BASE') + '/state.json');
  var posts = index.posts || [];
  var generated = (state.generated || []).slice().sort(function (a, b) {
    return String(b.ts || '').localeCompare(String(a.ts || ''));
  });
  var blogPosts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var titles = {};
  blogPosts.forEach(function (post) {
    var key = normalizedArticleTitleKey_(post.title || '');
    if (key) titles[key] = true;
  });
  var reserved = {};
  parseJsonArrayProperty_('BLOG_DRAFT_SLUGS').forEach(function (slug) { reserved[String(slug)] = true; });

  var candidate = null;
  var candidateHtml = '';
  for (var i = 0; i < generated.length; i++) {
    var slug = generated[i] && generated[i].slug;
    if (!slug || isPublished_(slug) || reserved[String(slug)] || isDraftedSlug_(slug)) continue;
    var item = posts.filter(function (p) { return p && p.slug === slug; })[0];
    if (!item || item.review_required === true ||
        !queuePostReady_(item) || Number(item.layout_version || 0) < 4) continue;
    var titleKey = normalizedArticleTitleKey_(item.title || '');
    if (titleKey && titles[titleKey]) {
      Logger.log('Skipping duplicate Blogger title: ' + item.title);
      continue;
    }
    var html = fetchText_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/' + item.html_file);
    var itemEditorial = isEditorialQueueArticle_(item);
    if (!(itemEditorial ? editorialArticleLayoutReady_(html, item) : amazonButtonLayoutReady_(html, item))) continue;
    if (isDuplicateArticleContent_(html, item.title, blogPosts)) {
      Logger.log('Skipping duplicate Blogger article body: ' + item.title);
      continue;
    }
    candidate = item;
    candidateHtml = html;
    break;
  }

  if (!candidate) {
    throw new Error('No new, unique, approved article with fresh verified Amazon links is available for preview.');
  }
  var candidateEditorial = isEditorialQueueArticle_(candidate);
  var html = sanitizePostHtml_(candidateEditorial ? candidateHtml : ensureAffiliateDisclosures_(candidateHtml));
  var draft = bloggerCall_('POST', '/blogs/' + cfg('BLOG_ID') + '/posts',
    { title: candidate.title, content: html, labels: (candidate.labels || []).filter(Boolean) },
    { isDraft: true });
  if (!draft || !draft.id) throw new Error('Blogger did not return a draft ID.');

  reserveDraftSlug_(candidate.slug);
  Logger.log('DRAFT CREATED: ' + candidate.title);
  Logger.log('DRAFT SLUG: ' + candidate.slug);
  Logger.log('DRAFT ID: ' + draft.id);
  Logger.log('DRAFT URL: ' + (draft.url || 'Open Blogger > Posts > Drafts'));
  Logger.log('Queue slug reserved to prevent second publication.');
  return { title: candidate.title, slug: candidate.slug, draftId: String(draft.id), url: draft.url || '' };
}
/** Publish immediately regardless of the hour (for testing). */
function publishNow() {
  if (breakerOpen_()) return;
  try { publishNext_(1); }
  catch (err) { recordFailure_(err); Logger.log('FAILED: ' + err); }
}

/**
 * After the GitHub product-link backfill succeeds, patch already-published
 * Blogger posts so their old Amazon search URLs become direct /dp/ASIN pages.
 * This only touches posts whose every product has a verified ASIN.
 */
function listBlogPostsByStatus_(status) {
  var posts = [];
  var pageToken = '';
  var guard = 0;
  do {
    var params = { status: String(status || '').toLowerCase(), fetchBodies: true, maxResults: 500, view: 'ADMIN' };
    if (pageToken) params.pageToken = pageToken;
    var page = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID') + '/posts', null, params);
    (page.items || []).forEach(function (post) {
      post._easyLifeStatus = String(status || '').toUpperCase();
      posts.push(post);
    });
    pageToken = page.nextPageToken || '';
    guard++;
  } while (pageToken && guard < 20);
  return posts;
}


/**
 * Amazon Creators API image refresh.
 *
 * Product image links are Product Advertising Content. The Associates license
 * permits storing an image link for up to 24 hours only. This worker refreshes
 * marked Blogger images every 6 hours and hides expired image links if a refresh
 * fails. It never stores downloaded image bytes or caches image URLs.
 *
 * Required Script Properties (copy values locally from GitHub Actions Secrets):
 *   AMAZON_CREATORS_CLIENT_ID
 *   AMAZON_CREATORS_CLIENT_SECRET
 * Optional:
 *   AMAZON_CREATORS_CREDENTIAL_VERSION = 3.1 (North America)
 *   AMAZON_IMAGE_REFRESH_ENABLED = true (set by installer)
 */
var AMAZON_IMAGE_MAX_LINK_AGE_SECONDS_ = 23 * 60 * 60;
var AMAZON_IMAGE_REFRESH_INTERVAL_HOURS_ = 6;


/**
 * Conservative compliance pause for Amazon Product Advertising Content
 * while mobile-site eligibility is confirmed or written approval is obtained.
 *
 * This removes ONLY figures/images inserted by our Amazon image worker
 * (data-ht-amazon-image="true"). It preserves editorial images, article text,
 * existing CTA buttons and direct Special Links. Publishing stays paused.
 */
var AMAZON_IMAGE_CONTENT_POLICY_PAUSED_PROPERTY_ = 'AMAZON_IMAGE_CONTENT_POLICY_PAUSED';
var AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_ = 'AMAZON_IMAGE_POLICY_CLEANUP_STATE';
var AMAZON_IMAGE_POLICY_CLEANUP_BATCH_SIZE_ = 8;

function removeMarkedAmazonProductImageMarkup_(html) {
  var value = String(html || '');
  var removed = 0;

  value = value.replace(/<figure\b[^>]*>[\s\S]*?<\/figure\s*>/gi, function (figure) {
    if (!/\bdata-ht-amazon-image=["']true["']/i.test(figure)) return figure;
    removed++;
    return '';
  });

  value = value.replace(/<a\b[^>]*>\s*<img\b(?=[^>]*\bdata-ht-amazon-image=["']true["'])[^>]*>\s*<\/a\s*>/gi, function () {
    removed++;
    return '';
  });

  value = value.replace(/<img\b(?=[^>]*\bdata-ht-amazon-image=["']true["'])[^>]*>/gi, function () {
    removed++;
    return '';
  });

  return { html: value, removed: removed };
}

function scheduleAmazonImagePolicyCleanupBatch_() {
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === 'applyAmazonImagePolicyCleanupBatch') {
      ScriptApp.deleteTrigger(trigger);
    }
  });
  ScriptApp.newTrigger('applyAmazonImagePolicyCleanupBatch')
    .timeBased()
    .after(60 * 1000)
    .create();
}

/**
 * Start a one-time, safe removal of marked Amazon product images from LIVE
 * posts. Keeps the exact CTA/Special Link markup and non-Amazon editorial art.
 * Also disables and removes the six-hour Amazon image refresh trigger.
 */
function pauseAmazonProductImagesForMobilePolicyReview() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) {
    throw new Error('Amazon image policy pause skipped: another execution is active.');
  }
  try {
    P.setProperty(AMAZON_IMAGE_CONTENT_POLICY_PAUSED_PROPERTY_, 'true');
    P.setProperty('AMAZON_IMAGE_REFRESH_ENABLED', 'false');

    var pausedHandlers = {
      refreshAmazonProductImages: true,
      applyAmazonProductImageInsertionBatch: true
    };
    ScriptApp.getProjectTriggers().forEach(function (trigger) {
      if (pausedHandlers[trigger.getHandlerFunction()]) ScriptApp.deleteTrigger(trigger);
    });

    var currentRaw = P.getProperty(AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_) || '';
    if (currentRaw) {
      var current = JSON.parse(currentRaw);
      if (current.status === 'RUNNING') {
        Logger.log('Amazon image policy cleanup is already running; its continuation trigger is preserved.');
        return current;
      }
    }
    ScriptApp.getProjectTriggers().forEach(function (trigger) {
      if (trigger.getHandlerFunction() === 'applyAmazonImagePolicyCleanupBatch') {
        ScriptApp.deleteTrigger(trigger);
      }
    });

    var posts = listBlogPostsByStatus_('LIVE');
    var postIds = posts.filter(function (post) {
      return /\bdata-ht-amazon-image=["']true["']/i.test(String(post.content || ''));
    }).map(function (post) { return String(post.id); });

    var state = {
      status: postIds.length ? 'RUNNING' : 'COMPLETE',
      postIds: postIds,
      cursor: 0,
      totalPosts: postIds.length,
      postsProcessed: 0,
      postsChanged: 0,
      markedImagesRemoved: 0,
      startedAt: new Date().toISOString(),
      amazonImageContentPaused: true,
      publishingEnabled: String(P.getProperty('AUTOMATION_ENABLED')) === 'true',
      contentWritesPaused: String(P.getProperty('CONTENT_WRITES_PAUSED')) === 'true'
    };
    if (!postIds.length) state.completedAt = new Date().toISOString();
    P.setProperty(AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_, JSON.stringify(state));

    Logger.log('AMAZON PRODUCT ADVERTISING IMAGE CONTENT PAUSED');
    Logger.log('Six-hour refresh trigger removed; future insertion is blocked.');
    Logger.log('Eligible LIVE posts with marked Amazon images: ' + postIds.length);
    Logger.log('Publishing remains disabled: AUTOMATION_ENABLED=' + String(P.getProperty('AUTOMATION_ENABLED')));
    Logger.log('General content pause remains: CONTENT_WRITES_PAUSED=' + String(P.getProperty('CONTENT_WRITES_PAUSED')));

    if (!postIds.length) {
      Logger.log('No marked Amazon images found. No Blogger posts changed.');
      return state;
    }

    scheduleAmazonImagePolicyCleanupBatch_();
    Logger.log('First cleanup batch is scheduled to start in about one minute.');
    return state;
  } finally {
    lock.releaseLock();
  }
}

/** Remove marked Amazon image figures in bounded batches; preserve all other HTML. */
function applyAmazonImagePolicyCleanupBatch() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) {
    throw new Error('Amazon image policy cleanup batch skipped: another execution is active.');
  }
  var state = null;
  try {
    var raw = P.getProperty(AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_) || '';
    if (!raw) throw new Error('No Amazon image policy cleanup job exists.');
    state = JSON.parse(raw);
    if (state.status !== 'RUNNING') return state;

    var start = Number(state.cursor || 0);
    var end = Math.min(start + AMAZON_IMAGE_POLICY_CLEANUP_BATCH_SIZE_, state.postIds.length);
    var changed = 0;
    var removed = 0;
    var processed = 0;

    for (var i = start; i < end; i++) {
      var postId = String(state.postIds[i]);
      var post = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID') + '/posts/' + postId);
      var original = String(post.content || '');
      var result = removeMarkedAmazonProductImageMarkup_(original);
      processed++;

      if (result.removed > 0 && result.html !== original) {
        bloggerCall_('PUT', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          title: post.title,
          content: result.html,
          labels: post.labels || []
        });
        changed++;
        removed += result.removed;
        Logger.log('Removed marked Amazon product image markup: ' + post.id + ' | images=' + result.removed);
      }
    }

    state.cursor = end;
    state.postsProcessed = Number(state.postsProcessed || 0) + processed;
    state.postsChanged = Number(state.postsChanged || 0) + changed;
    state.markedImagesRemoved = Number(state.markedImagesRemoved || 0) + removed;
    state.lastBatchAt = new Date().toISOString();

    if (state.cursor >= state.totalPosts) {
      state.status = 'COMPLETE';
      state.completedAt = new Date().toISOString();
      delete state.postIds;
      ScriptApp.getProjectTriggers().forEach(function (trigger) {
        if (trigger.getHandlerFunction() === 'applyAmazonImagePolicyCleanupBatch') {
          ScriptApp.deleteTrigger(trigger);
        }
      });
      Logger.log('AMAZON IMAGE POLICY CLEANUP COMPLETE');
    } else {
      scheduleAmazonImagePolicyCleanupBatch_();
      Logger.log('Amazon image policy cleanup progress: ' + state.cursor + '/' + state.totalPosts);
    }

    P.setProperty(AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_, JSON.stringify(state));
    Logger.log('Posts changed in batch: ' + changed);
    Logger.log('Marked Amazon image figures removed in batch: ' + removed);
    Logger.log('Amazon image content remains paused: true');
    Logger.log('Publishing remains disabled: AUTOMATION_ENABLED=' + String(P.getProperty('AUTOMATION_ENABLED')));
    Logger.log('General content pause remains: CONTENT_WRITES_PAUSED=' + String(P.getProperty('CONTENT_WRITES_PAUSED')));
    return state;

  } catch (err) {
    if (state) {
      state.status = 'ERROR';
      state.lastError = String(err && err.message || err).slice(0, 700);
      state.failedAt = new Date().toISOString();
      P.setProperty(AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_, JSON.stringify(state));
    }
    ScriptApp.getProjectTriggers().forEach(function (trigger) {
      if (trigger.getHandlerFunction() === 'applyAmazonImagePolicyCleanupBatch') {
        ScriptApp.deleteTrigger(trigger);
      }
    });
    throw err;
  } finally {
    lock.releaseLock();
  }
}

function getAmazonImagePolicyCleanupStatus() {
  var raw = P.getProperty(AMAZON_IMAGE_POLICY_CLEANUP_STATE_PROPERTY_) || '';
  if (!raw) {
    Logger.log('No Amazon image policy cleanup job has been started.');
    return { status: 'NOT_STARTED' };
  }
  var state = JSON.parse(raw);
  delete state.postIds;
  Logger.log('AMAZON IMAGE POLICY CLEANUP STATUS: ' + JSON.stringify(state));
  return state;
}

var AMAZON_CREATORS_BATCH_SIZE_ = 10;

function amazonCreatorsToken_() {
  var clientId = String(P.getProperty('AMAZON_CREATORS_CLIENT_ID') || '').trim();
  var clientSecret = String(P.getProperty('AMAZON_CREATORS_CLIENT_SECRET') || '').trim();
  var version = String(P.getProperty('AMAZON_CREATORS_CREDENTIAL_VERSION') || '3.1').trim();
  var endpoints = {
    '3.1': 'https://api.amazon.com/auth/o2/token',
    '3.2': 'https://api.amazon.co.uk/auth/o2/token',
    '3.3': 'https://api.amazon.co.jp/auth/o2/token'
  };
  if (!clientId || !clientSecret) {
    throw new Error('Add AMAZON_CREATORS_CLIENT_ID and AMAZON_CREATORS_CLIENT_SECRET to Apps Script Script Properties.');
  }
  if (!endpoints[version]) {
    throw new Error('AMAZON_CREATORS_CREDENTIAL_VERSION must be 3.1, 3.2, or 3.3.');
  }

  var cached = CacheService.getScriptCache().get('AMAZON_CREATORS_ACCESS_TOKEN');
  if (cached) return cached;

  var response = UrlFetchApp.fetch(endpoints[version], {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify({
      grant_type: 'client_credentials',
      client_id: clientId,
      client_secret: clientSecret,
      scope: 'creatorsapi::default'
    }),
    muteHttpExceptions: true
  });
  var code = response.getResponseCode();
  var body = response.getContentText();
  if (code < 200 || code >= 300) {
    throw new Error('Amazon Creators API OAuth HTTP ' + code + ': ' + body.slice(0, 350));
  }
  var data = JSON.parse(body || '{}');
  var token = String(data.access_token || '');
  if (!token) throw new Error('Amazon Creators API OAuth returned no access token.');
  var ttl = Math.max(60, Math.min(3500, Number(data.expires_in || 3600) - 60));
  CacheService.getScriptCache().put('AMAZON_CREATORS_ACCESS_TOKEN', token, ttl);
  return token;
}

function amazonCreatorsPrimaryImages_(asins) {
  var unique = [];
  var seen = {};
  (asins || []).forEach(function (value) {
    var asin = String(value || '').trim().toUpperCase();
    if (/^[A-Z0-9]{10}$/.test(asin) && !seen[asin]) {
      seen[asin] = true;
      unique.push(asin);
    }
  });
  if (!unique.length) return {};

  var token = amazonCreatorsToken_();
  var marketplace = String(P.getProperty('AMAZON_MARKETPLACE') || 'www.amazon.com').trim();
  var partnerTag = String(P.getProperty('AMAZON_PARTNER_TAG') || AMAZON_ASSOCIATE_TAG_).trim();
  var result = {};
  for (var start = 0; start < unique.length; start += AMAZON_CREATORS_BATCH_SIZE_) {
    var batch = unique.slice(start, start + AMAZON_CREATORS_BATCH_SIZE_);
    var payload = {
      itemIds: batch,
      itemIdType: 'ASIN',
      partnerTag: partnerTag,
      marketplace: marketplace,
      condition: 'New',
      resources: ['images.primary.large', 'itemInfo.title']
    };
    var response = UrlFetchApp.fetch('https://creatorsapi.amazon/catalog/v1/getItems', {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: 'Bearer ' + token,
        Accept: 'application/json',
        'x-marketplace': marketplace,
        'User-Agent': 'HonestTroveAmazonImageRefresh/1.0'
      },
      payload: JSON.stringify(payload),
      muteHttpExceptions: true
    });
    var code = response.getResponseCode();
    var body = response.getContentText();
    if (code < 200 || code >= 300) {
      throw new Error('Amazon Creators API image GetItems HTTP ' + code + ': ' + body.slice(0, 350));
    }
    var data = JSON.parse(body || '{}');
    var container = data.itemResults || data.itemsResult || {};
    (container.items || []).forEach(function (item) {
      var asin = String(item.asin || '').trim().toUpperCase();
      var primary = item.images && item.images.primary && item.images.primary.large;
      var imageUrl = primary && String(primary.url || '').trim();
      if (!asin || batch.indexOf(asin) === -1 || !/^https:\/\//i.test(imageUrl || '')) return;
      result[asin] = {
        url: imageUrl,
        width: Number(primary.width || 0),
        height: Number(primary.height || 0),
        title: String((item.itemInfo && item.itemInfo.title && item.itemInfo.title.displayValue) || '')
      };
    });
    if (start + AMAZON_CREATORS_BATCH_SIZE_ < unique.length) Utilities.sleep(1100);
  }
  return result;
}

function amazonImageSetHtmlAttr_(tag, name, value) {
  var escaped = String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;');
  var re = new RegExp("\\s+" + name + "\\s*=\\s*(?:\\x22[^\\x22]*\\x22|\\x27[^\\x27]*\\x27|[^\\s>]+)", "i");
  if (re.test(tag)) return tag.replace(re, ' ' + name + '="' + escaped + '"');
  return tag.replace(/\s*\/?\s*>$/, function (ending) {
    return ' ' + name + '="' + escaped + '"' + ending;
  });
}

function amazonImageFetchTime_(tag) {
  var match = /\bdata-ht-amazon-image-fetched-at=["'](\d+)["']/i.exec(tag);
  return match ? Number(match[1]) : 0;
}

function amazonImageRemoveHtmlAttr_(tag, name) {
  var pattern = '\\s+' + name + '\\s*=\\s*(?:"[^"]*"|\\x27[^\\x27]*\\x27|[^\\s>]+)';
  return String(tag || '').replace(new RegExp(pattern, 'ig'), '');
}

function refreshAmazonImageTag_(tag, image, fetchedAt) {
  var updated = amazonImageSetHtmlAttr_(tag, 'src', image.url);
  updated = amazonImageSetHtmlAttr_(updated, 'data-ht-amazon-image-fetched-at', fetchedAt);
  updated = amazonImageSetHtmlAttr_(updated, 'data-ht-amazon-image-expired', 'false');
  var asinMatch = /data-amazon-image-asin=["']([A-Z0-9]{10})["']/i.exec(updated);
  updated = amazonImageSetHtmlAttr_(updated, 'alt', 'Amazon product image for ASIN ' + String(asinMatch ? asinMatch[1] : ''));
  updated = amazonImageSetHtmlAttr_(updated, 'style', 'display:block;max-width:100%;height:auto;');
  // Do not persist Creators API product titles or image dimensions in Blogger HTML.
  updated = amazonImageRemoveHtmlAttr_(updated, 'width');
  updated = amazonImageRemoveHtmlAttr_(updated, 'height');
  return updated;
}
function hideExpiredAmazonImageTag_(tag) {
  var updated = tag.replace(/\s+src\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/i, '');
  updated = amazonImageSetHtmlAttr_(updated, 'data-ht-amazon-image-expired', 'true');
  updated = amazonImageSetHtmlAttr_(updated, 'alt', 'Amazon product image temporarily unavailable; use the product link for current details.');
  return amazonImageSetHtmlAttr_(updated, 'style', 'display:none;');
}

/**
 * Refreshes only img elements explicitly marked data-ht-amazon-image="true".
 * Other editorial content, product links, titles, labels and canonical URLs
 * are untouched. This narrow image refresh may run while publishing remains
 * hard-paused; it does not publish or enhance articles.
 */
function refreshAmazonProductImages() {
  if (String(P.getProperty(AMAZON_IMAGE_CONTENT_POLICY_PAUSED_PROPERTY_) || '').toLowerCase() === 'true') {
    Logger.log('Amazon Product Advertising images are paused for mobile-policy review. No API calls or Blogger changes.');
    return { enabled: false, policy_paused: true, posts_changed: 0 };
  }
  if (String(P.getProperty('AMAZON_IMAGE_REFRESH_ENABLED') || '').toLowerCase() !== 'true') {
    Logger.log('Amazon image refresh is disabled. No Blogger posts changed.');
    return { enabled: false, posts_changed: 0 };
  }
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) {
    throw new Error('Amazon image refresh skipped: another script execution is active.');
  }
  try {
    var posts = listBlogPostsByStatus_('LIVE');
    var asinSet = {};
    posts.forEach(function (post) {
      var html = String(post.content || '');
      var tags = html.match(/<img\b[^>]*>/gi) || [];
      tags.forEach(function (tag) {
        if (!/\bdata-ht-amazon-image=["']true["']/i.test(tag)) return;
        var m = /\bdata-amazon-image-asin=["']([A-Z0-9]{10})["']/i.exec(tag);
        if (m) asinSet[m[1].toUpperCase()] = true;
      });
    });
    var asins = Object.keys(asinSet);
    if (!asins.length) {
      Logger.log('No Amazon product image markers found. No Blogger posts changed.');
      return { enabled: true, asins: 0, posts_changed: 0 };
    }

    var images = {};
    var fetchError = '';
    try {
      images = amazonCreatorsPrimaryImages_(asins);
    } catch (e) {
      fetchError = String(e && e.message || e);
      Logger.log('Amazon image refresh request failed: ' + fetchError.slice(0, 500));
    }

    var now = Math.floor(Date.now() / 1000);
    var postsChanged = 0;
    var imagesUpdated = 0;
    var expiredImagesHidden = 0;

    posts.forEach(function (post) {
      var originalHtml = String(post.content || '');
      var changedInPost = false;
      var updatedHtml = originalHtml.replace(/<img\b[^>]*>/gi, function (tag) {
        if (!/\bdata-ht-amazon-image=["']true["']/i.test(tag)) return tag;
        var m = /\bdata-amazon-image-asin=["']([A-Z0-9]{10})["']/i.exec(tag);
        if (!m) return tag;
        var asin = m[1].toUpperCase();
        var image = images[asin];
        if (image && image.url) {
          imagesUpdated++;
          changedInPost = true;
          return refreshAmazonImageTag_(tag, image, now);
        }
        var previousFetch = amazonImageFetchTime_(tag);
        if (previousFetch && now - previousFetch >= AMAZON_IMAGE_MAX_LINK_AGE_SECONDS_) {
          expiredImagesHidden++;
          changedInPost = true;
          return hideExpiredAmazonImageTag_(tag);
        }
        return tag;
      });

      if (changedInPost && updatedHtml !== originalHtml) {
        bloggerCall_('PUT', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          title: post.title,
          content: updatedHtml,
          labels: post.labels || []
        });
        postsChanged++;
        Logger.log('Amazon product image refreshed/expired: ' + post.id + ' | ' + post.title);
      }
    });

    Logger.log('AMAZON PRODUCT IMAGE REFRESH COMPLETE');
    Logger.log('Unique ASINs: ' + asins.length);
    Logger.log('Image URLs refreshed: ' + imagesUpdated);
    Logger.log('Expired image URLs hidden: ' + expiredImagesHidden);
    Logger.log('Blogger posts changed: ' + postsChanged);
    Logger.log('Publishing remains paused: AUTOMATION_ENABLED=' + String(P.getProperty('AUTOMATION_ENABLED')));
    if (fetchError) Logger.log('Image API warning: ' + fetchError.slice(0, 300));
    return {
      enabled: true,
      asins: asins.length,
      images_updated: imagesUpdated,
      expired_images_hidden: expiredImagesHidden,
      posts_changed: postsChanged,
      api_error: fetchError ? fetchError.slice(0, 300) : ''
    };
  } finally {
    lock.releaseLock();
  }
}



/**
 * One-time, image-only backfill for existing LIVE posts.
 *
 * It derives ASINs only from the site's own direct, tagged Amazon /dp/ links,
 * retrieves the matching primary image from Creators API, and inserts a
 * clickable image using the same exact Special Link. It does not create or
 * replace product links, publish posts, or alter article text.
 *
 * Work is chunked into small one-minute batches to stay below Apps Script
 * execution limits. The existing six-hour refresh worker then refreshes the
 * marked image URLs before Amazon's 24-hour link limit.
 */
var AMAZON_IMAGE_INSERTION_BATCH_SIZE_ = 8;
var AMAZON_IMAGE_INSERTION_STATE_PROPERTY_ = 'AMAZON_IMAGE_INSERTION_STATE';

function amazonImageLinkedProducts_(html) {
  var found = {};
  var anchors = String(html || '').match(/<a\b[^>]*>/gi) || [];
  anchors.forEach(function (anchor) {
    var match = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(anchor);
    if (!match) return;
    var href = String(match[1] || match[2] || match[3] || '')
      .replace(/&amp;/gi, '&')
      .replace(/&#0*38;/gi, '&')
      .trim();
    var product = href.match(/^https?:\/\/(?:www\.)?amazon\.com\/dp\/([A-Z0-9]{10})(?:[/?#]|$)/i);
    if (!product || !/[?&]tag=hotr0e-20(?:[&#]|$)/i.test(href)) return;
    var asin = product[1].toUpperCase();
    if (!found[asin]) found[asin] = href;
  });
  return found;
}

function amazonImageMarkedProducts_(html) {
  var found = {};
  var tags = String(html || '').match(/<img\b[^>]*>/gi) || [];
  tags.forEach(function (tag) {
    if (!/\bdata-ht-amazon-image=["']true["']/i.test(tag)) return;
    var match = /\bdata-amazon-image-asin=["']([A-Z0-9]{10})["']/i.exec(tag);
    if (match) found[match[1].toUpperCase()] = true;
  });
  return found;
}

function amazonImageEscapeAttribute_(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function amazonProductImageFigure_(asin, href, image, fetchedAt) {
  if (!image || String(image.url || '').indexOf('https://') !== 0) return '';
  var safeAsin = String(asin || '').toUpperCase();
  if (!/^[A-Z0-9]{10}$/.test(safeAsin)) return '';
  var safeHref = amazonImageEscapeAttribute_(href);
  var safeUrl = amazonImageEscapeAttribute_(image.url);
  // Do not persist the Product Advertising Content title or image dimensions.
  var safeAlt = 'Amazon product image for ASIN ' + safeAsin;
  return '<figure class="ht-amazon-product-image" style="margin:18px auto;text-align:center;">' +
    '<a href="' + safeHref + '" target="_blank" rel="nofollow sponsored noopener" ' +
    'aria-label="View the linked product on Amazon">' +
    '<img data-ht-amazon-image="true" data-amazon-image-asin="' + safeAsin + '"' +
    ' data-ht-amazon-image-fetched-at="' + Number(fetchedAt) + '"' +
    ' data-ht-amazon-image-expired="false" src="' + safeUrl + '"' +
    ' alt="' + safeAlt + '" loading="lazy" decoding="async"' +
    ' style="display:block;max-width:100%;max-height:360px;width:auto;height:auto;margin:0 auto;">' +
    '</a></figure>' + '\n';
}
function insertAmazonProductImageBeforeLink_(html, asin, href, image, fetchedAt) {
  var source = String(html || '');
  if (amazonImageMarkedProducts_(source)[asin]) return source;
  var markup = amazonProductImageFigure_(asin, href, image, fetchedAt);
  if (!markup) return source;

  var output = '';
  var cursor = 0;
  var inserted = false;
  var re = /<a\b[^>]*>/gi;
  var match;
  while ((match = re.exec(source)) !== null) {
    output += source.slice(cursor, match.index);
    var tag = match[0];
    if (!inserted) {
      var hrefMatch = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(tag);
      var currentHref = String(hrefMatch && (hrefMatch[1] || hrefMatch[2] || hrefMatch[3]) || '')
        .replace(/&amp;/gi, '&')
        .replace(/&#0*38;/gi, '&');
      var currentProduct = currentHref.match(/^https?:\/\/(?:www\.)?amazon\.com\/dp\/([A-Z0-9]{10})(?:[/?#]|$)/i);
      if (currentProduct && currentProduct[1].toUpperCase() === asin &&
          /[?&]tag=hotr0e-20(?:[&#]|$)/i.test(currentHref)) {
        output += markup;
        inserted = true;
      }
    }
    output += tag;
    cursor = re.lastIndex;
  }
  output += source.slice(cursor);
  return inserted ? output : source;
}

function scheduleAmazonProductImageInsertionBatch_() {
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === 'applyAmazonProductImageInsertionBatch') {
      ScriptApp.deleteTrigger(trigger);
    }
  });
  ScriptApp.newTrigger('applyAmazonProductImageInsertionBatch')
    .timeBased()
    .after(60 * 1000)
    .create();
}

/**
 * Start the one-time image insertion job. Only LIVE posts with direct
 * hotr0e-20 /dp/ links are eligible. The existing content pause remains intact.
 */
function startAmazonProductImageInsertion() {
  if (String(P.getProperty(AMAZON_IMAGE_CONTENT_POLICY_PAUSED_PROPERTY_) || '').toLowerCase() === 'true') {
    throw new Error('Amazon Product Advertising images are paused pending mobile-policy review or written approval.');
  }
  if (String(P.getProperty('AMAZON_IMAGE_REFRESH_ENABLED') || '').toLowerCase() !== 'true') {
    throw new Error('Amazon image refresh is not enabled. Install the six-hour refresh trigger first.');
  }
  var existingRaw = P.getProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_) || '';
  if (existingRaw) {
    var existing = JSON.parse(existingRaw);
    if (existing.status === 'RUNNING') {
      throw new Error('Amazon product image insertion is already running. Use getAmazonProductImageInsertionStatus().');
    }
    if (existing.status === 'ERROR') {
      throw new Error('A previous insertion job stopped with an error. Inspect status, then use resumeAmazonProductImageInsertion().');
    }
  }

  amazonCreatorsToken_();
  var posts = listBlogPostsByStatus_('LIVE');
  var postIds = [];
  posts.forEach(function (post) {
    var html = String(post.content || '');
    var linked = amazonImageLinkedProducts_(html);
    var marked = amazonImageMarkedProducts_(html);
    var needsImage = Object.keys(linked).some(function (asin) { return !marked[asin]; });
    if (needsImage && post.id) postIds.push(String(post.id));
  });

  var state = {
    status: postIds.length ? 'RUNNING' : 'COMPLETE',
    postIds: postIds,
    cursor: 0,
    totalPosts: postIds.length,
    postsProcessed: 0,
    postsChanged: 0,
    imagesAdded: 0,
    productsWithoutImage: 0,
    startedAt: new Date().toISOString(),
    contentWritesPaused: String(P.getProperty('CONTENT_WRITES_PAUSED')) === 'true',
    publishingEnabled: String(P.getProperty('AUTOMATION_ENABLED')) === 'true'
  };
  if (!postIds.length) state.completedAt = new Date().toISOString();
  P.setProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_, JSON.stringify(state));

  Logger.log('AMAZON IMAGE INSERTION STARTED');
  Logger.log('Eligible LIVE posts: ' + postIds.length);
  Logger.log('Publishing remains ' + (state.publishingEnabled ? 'enabled' : 'disabled') +
    '; CONTENT_WRITES_PAUSED=' + String(state.contentWritesPaused));

  if (!postIds.length) {
    Logger.log('No eligible unmarked Amazon product links found. No Blogger posts changed.');
    return state;
  }

  scheduleAmazonProductImageInsertionBatch_();
  return applyAmazonProductImageInsertionBatch();
}

/** Process one bounded batch; a one-minute trigger continues until complete. */
function applyAmazonProductImageInsertionBatch() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) throw new Error('Amazon image insertion batch skipped: another execution is active.');
  var state = null;
  try {
    var raw = P.getProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_) || '';
    if (!raw) throw new Error('No Amazon image insertion job exists. Run startAmazonProductImageInsertion() first.');
    state = JSON.parse(raw);
    if (state.status !== 'RUNNING') {
      Logger.log('Amazon image insertion is not running. Status=' + state.status);
      return state;
    }

    var start = Number(state.cursor || 0);
    var end = Math.min(start + AMAZON_IMAGE_INSERTION_BATCH_SIZE_, state.postIds.length);
    var rows = [];
    var requestedAsins = {};
    for (var i = start; i < end; i++) {
      var postId = String(state.postIds[i]);
      var post = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID') + '/posts/' + postId);
      var html = String(post.content || '');
      var linked = amazonImageLinkedProducts_(html);
      var marked = amazonImageMarkedProducts_(html);
      var missing = Object.keys(linked).filter(function (asin) { return !marked[asin]; });
      missing.forEach(function (asin) { requestedAsins[asin] = true; });
      rows.push({post:post, html:html, linked:linked, missing:missing});
    }

    var asins = Object.keys(requestedAsins);
    var images = asins.length ? amazonCreatorsPrimaryImages_(asins) : {};
    var fetchedAt = Math.floor(Date.now() / 1000);
    var changedThisBatch = 0;
    var imagesThisBatch = 0;
    var noImageThisBatch = 0;

    rows.forEach(function (row) {
      var updated = row.html;
      row.missing.forEach(function (asin) {
        var image = images[asin];
        if (!image || !image.url) {
          noImageThisBatch++;
          return;
        }
        var next = insertAmazonProductImageBeforeLink_(
          updated, asin, row.linked[asin], image, fetchedAt
        );
        if (next !== updated) {
          updated = next;
          imagesThisBatch++;
        }
      });

      if (updated !== row.html) {
        bloggerCall_('PUT', '/blogs/' + cfg('BLOG_ID') + '/posts/' + row.post.id, {
          title: row.post.title,
          content: updated,
          labels: row.post.labels || []
        });
        changedThisBatch++;
        Logger.log('Amazon product image inserted: ' + row.post.id + ' | ' + row.post.title);
      }
    });

    state.cursor = end;
    state.postsProcessed = Number(state.postsProcessed || 0) + rows.length;
    state.postsChanged = Number(state.postsChanged || 0) + changedThisBatch;
    state.imagesAdded = Number(state.imagesAdded || 0) + imagesThisBatch;
    state.productsWithoutImage = Number(state.productsWithoutImage || 0) + noImageThisBatch;
    state.lastBatchAt = new Date().toISOString();

    if (state.cursor >= state.totalPosts) {
      state.status = 'COMPLETE';
      state.completedAt = new Date().toISOString();
      delete state.postIds;
      ScriptApp.getProjectTriggers().forEach(function (trigger) {
        if (trigger.getHandlerFunction() === 'applyAmazonProductImageInsertionBatch') {
          ScriptApp.deleteTrigger(trigger);
        }
      });
      Logger.log('AMAZON IMAGE INSERTION COMPLETE');
    } else {
      scheduleAmazonProductImageInsertionBatch_();
      Logger.log('Amazon image insertion progress: ' + state.cursor + '/' + state.totalPosts);
    }

    P.setProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_, JSON.stringify(state));
    Logger.log('Posts changed this batch: ' + changedThisBatch);
    Logger.log('Images added this batch: ' + imagesThisBatch);
    Logger.log('Products without returned image this batch: ' + noImageThisBatch);
    Logger.log('Publishing remains paused: AUTOMATION_ENABLED=' + String(P.getProperty('AUTOMATION_ENABLED')));
    Logger.log('Content writes pause remains: CONTENT_WRITES_PAUSED=' + String(P.getProperty('CONTENT_WRITES_PAUSED')));
    return state;

  } catch (err) {
    if (state) {
      state.status = 'ERROR';
      state.lastError = String(err && err.message || err).slice(0, 700);
      state.failedAt = new Date().toISOString();
      P.setProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_, JSON.stringify(state));
    }
    ScriptApp.getProjectTriggers().forEach(function (trigger) {
      if (trigger.getHandlerFunction() === 'applyAmazonProductImageInsertionBatch') {
        ScriptApp.deleteTrigger(trigger);
      }
    });
    throw err;
  } finally {
    lock.releaseLock();
  }
}

function resumeAmazonProductImageInsertion() {
  var raw = P.getProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_) || '';
  if (!raw) throw new Error('No saved Amazon image insertion job exists.');
  var state = JSON.parse(raw);
  if (state.status !== 'ERROR') {
    throw new Error('Only a job in ERROR status can be resumed. Current status=' + state.status);
  }
  state.status = 'RUNNING';
  delete state.lastError;
  delete state.failedAt;
  P.setProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_, JSON.stringify(state));
  scheduleAmazonProductImageInsertionBatch_();
  return applyAmazonProductImageInsertionBatch();
}

function getAmazonProductImageInsertionStatus() {
  var raw = P.getProperty(AMAZON_IMAGE_INSERTION_STATE_PROPERTY_) || '';
  if (!raw) {
    Logger.log('No Amazon product image insertion job has been started.');
    return {status:'NOT_STARTED'};
  }
  var state = JSON.parse(raw);
  delete state.postIds;
  Logger.log('AMAZON PRODUCT IMAGE INSERTION STATUS: ' + JSON.stringify(state));
  return state;
}

/** Install a six-hour image-link refresh trigger without re-enabling publishing. */
function installAmazonProductImageRefreshTrigger() {
  if (String(P.getProperty(AMAZON_IMAGE_CONTENT_POLICY_PAUSED_PROPERTY_) || '').toLowerCase() === 'true') {
    throw new Error('Amazon Product Advertising images remain paused pending mobile-policy review or written approval.');
  }
  var clientId = String(P.getProperty('AMAZON_CREATORS_CLIENT_ID') || '').trim();
  var clientSecret = String(P.getProperty('AMAZON_CREATORS_CLIENT_SECRET') || '').trim();
  if (!clientId || !clientSecret) {
    throw new Error('Add AMAZON_CREATORS_CLIENT_ID and AMAZON_CREATORS_CLIENT_SECRET to Script Properties first.');
  }
  // Validate credentials before creating a recurring trigger.
  amazonCreatorsToken_();
  P.setProperty('AMAZON_IMAGE_REFRESH_ENABLED', 'true');
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === 'refreshAmazonProductImages') ScriptApp.deleteTrigger(trigger);
  });
  ScriptApp.newTrigger('refreshAmazonProductImages')
    .timeBased()
    .everyHours(AMAZON_IMAGE_REFRESH_INTERVAL_HOURS_)
    .create();
  var result = refreshAmazonProductImages();
  if (result.api_error) {
    ScriptApp.getProjectTriggers().forEach(function (trigger) {
      if (trigger.getHandlerFunction() === 'refreshAmazonProductImages') ScriptApp.deleteTrigger(trigger);
    });
    P.setProperty('AMAZON_IMAGE_REFRESH_ENABLED', 'false');
    throw new Error('Amazon image refresh was not installed because the first API refresh failed: ' + result.api_error);
  }
  Logger.log('Amazon product-image refresh trigger installed: every ' + AMAZON_IMAGE_REFRESH_INTERVAL_HOURS_ + ' hours.');
  Logger.log('AUTOMATION_ENABLED remains ' + String(P.getProperty('AUTOMATION_ENABLED')));
  Logger.log('CONTENT_WRITES_PAUSED remains ' + String(P.getProperty('CONTENT_WRITES_PAUSED')));
  return result;
}

function removeAmazonProductImageRefreshTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === 'refreshAmazonProductImages') ScriptApp.deleteTrigger(trigger);
  });
  P.setProperty('AMAZON_IMAGE_REFRESH_ENABLED', 'false');
  Logger.log('Amazon product-image refresh trigger removed and disabled.');
}

/**
 * EXPORT ONLY: back up the actual LIVE Blogger posts for the authority rebuild.
 * No Blogger post is edited, deleted, unpublished, or republished.
 * The hard pause is activated before the export starts.
 */
function exportLivePostsForAuthorityRebuild() {
  pauseAllContentAutomation();

  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) {
    throw new Error('Could not obtain the script lock for the LIVE export. No Blogger content was changed.');
  }
  try {
    var posts = listBlogPostsByStatus_('LIVE');
    if (!posts.length) {
      Logger.log('No LIVE Blogger posts were returned. No export files were created.');
      return { total: 0, parts: 0 };
    }

    var batchId = 'ht-live-export-' +
      Utilities.formatDate(new Date(), 'UTC', 'yyyyMMdd-HHmmss') + '-' +
      Utilities.getUuid().replace(/-/g, '').slice(0, 8);
    var partSize = 5;
    var partPaths = [];
    var postIndex = {};

    for (var start = 0; start < posts.length; start += partSize) {
      var partNumber = Math.floor(start / partSize) + 1;
      var exportRows = posts.slice(start, start + partSize).map(function (post) {
        var content = String(post.content || '');
        var amazonLinks = enhancementAnchorHrefs_(content)
          .filter(enhancementIsAmazonHref_)
          .map(function (href) {
            var normalized = String(href || '').replace(/&amp;/gi, '&');
            var match = /\/([A-Z0-9]{10})(?:[/?#]|$)/i.exec(normalized);
            return { href: normalized, asin: match ? match[1].toUpperCase() : '' };
          });
        var row = {
          post_id: String(post.id || ''),
          status: 'LIVE',
          title: String(post.title || ''),
          url: String(post.url || ''),
          published: String(post.published || ''),
          updated: String(post.updated || ''),
          labels: (post.labels || []).map(function (label) { return String(label); }),
          original_sha256: enhancementSha256_(content),
          amazon_links: amazonLinks,
          content: content
        };
        postIndex[row.post_id] = {
          title: row.title,
          url: row.url,
          original_sha256: row.original_sha256,
          amazon_asins: amazonLinks.map(function (link) { return link.asin; }).filter(Boolean)
        };
        return row;
      });

      var path = 'content/authority-rebuild/live-export/' +
        batchId + '.part-' + ('000' + partNumber).slice(-3) + '.json';
      enhancementGitHubPutJson_(path, {
        schema_version: 1,
        batch_id: batchId,
        part: partNumber,
        total_parts: Math.ceil(posts.length / partSize),
        exported_at: new Date().toISOString(),
        source: 'Blogger API LIVE posts',
        posts: exportRows
      }, 'backup: LIVE Blogger export for Honest Trove authority rebuild ' + batchId);
      partPaths.push(path);
      Utilities.sleep(250);
      Logger.log('LIVE export part saved: ' + partNumber + ' | posts=' + exportRows.length);
    }

    var manifestPath = 'content/authority-rebuild/live-export/' + batchId + '.manifest.json';
    var manifest = {
      schema_version: 1,
      batch_id: batchId,
      exported_at: new Date().toISOString(),
      scope: 'LIVE_ONLY',
      total_posts: posts.length,
      total_parts: partPaths.length,
      part_paths: partPaths,
      posts: postIndex,
      safety: {
        automation_enabled: false,
        content_writes_paused: true,
        blogger_posts_modified: false
      }
    };
    enhancementGitHubPutJson_(manifestPath, manifest,
      'backup: LIVE Blogger export manifest for Honest Trove authority rebuild ' + batchId);

    P.setProperty('AUTHORITY_REBUILD_EXPORT_BATCH_ID', batchId);
    P.setProperty('AUTHORITY_REBUILD_EXPORT_MANIFEST', manifestPath);
    Logger.log('LIVE BLOGGER EXPORT COMPLETE');
    Logger.log('Batch ID: ' + batchId);
    Logger.log('LIVE posts exported: ' + posts.length);
    Logger.log('Parts: ' + partPaths.length);
    Logger.log('Manifest: ' + manifestPath);
    Logger.log('Blogger posts changed: 0');
    return {
      batch_id: batchId,
      total_posts: posts.length,
      parts: partPaths.length,
      manifest_path: manifestPath
    };
  } finally {
    lock.releaseLock();
  }
}

/**
 * Refresh the Blogger title cache and the current custom-domain URL from
 * Blogger itself. Does not create, edit, delete, or publish any blog post.
 */
/**
 * Retag every Amazon US product link in existing LIVE, SCHEDULED and DRAFT posts.
 * Safe to repeat. Only amazon.com product detail links are changed.
 */
function retagBloggerAmazonLinks() {
  var oldTag = 'ezylifehub-20';
  var newTag = 'hotr0e-20';
  var posts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var updatedPosts = 0;
  var updatedLinks = 0;
  var errors = 0;
  var titles = {};

  posts.forEach(function (post) {
    var title = String(post.title || '').trim();
    if (title) titles[title] = true;
    if (!post || !post.id) return;

    var before = String(post.content || '');
    var changedLinks = 0;
    var after = before.replace(
      /\bhref\s*=\s*(["'])(https?:\/\/(?:www\.)?amazon\.com\/(?:dp|gp\/product)\/[A-Z0-9]{10}[^"']*)\1/gi,
      function (full, quote, rawUrl) {
        var url = String(rawUrl || '').replace(/&amp;/gi, '&');
        var queryTag = /([?&]tag=)[^&#]*/i;
        var nextUrl;
        if (queryTag.test(url)) {
          nextUrl = url.replace(queryTag, '$1' + newTag);
        } else {
          nextUrl = url + (url.indexOf('?') >= 0 ? '&' : '?') + 'tag=' + newTag;
        }
        if (nextUrl === url) return full;
        changedLinks++;
        return 'href=' + quote + nextUrl.replace(/&/g, '&amp;') + quote;
      }
    );

    if (changedLinks && after !== before) {
      try {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          content: after
        });
        updatedPosts++;
        updatedLinks += changedLinks;
        Logger.log('RETAGGED ' + changedLinks + ' Amazon link(s): ' + title);
        Utilities.sleep(350);
      } catch (err) {
        errors++;
        Logger.log('RETAG FAILED: ' + title + ' | ' + String(err).slice(0, 300));
      }
    }
  });

  P.setProperty('BLOGGER_TITLES', JSON.stringify(Object.keys(titles)));
  var blog = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID'));
  var currentUrl = String(blog.url || '').replace(/\/+$/, '');
  if (currentUrl) P.setProperty('BLOG_URL', currentUrl);

  Logger.log(
    'Honest Trove Amazon tag migration: old=' + oldTag + ', new=' + newTag +
    ', posts updated=' + updatedPosts + ', links updated=' + updatedLinks +
    ', errors=' + errors + ', titles refreshed=' + Object.keys(titles).length
  );
  Logger.log('Current Blogger URL: ' + currentUrl);
  return {
    postsUpdated: updatedPosts,
    linksUpdated: updatedLinks,
    errors: errors,
    titleCount: Object.keys(titles).length,
    blogUrl: currentUrl
  };
}


/**
 * Backfill a relevant, tagged Amazon affiliate link into every existing Blogger
 * post (LIVE, SCHEDULED and DRAFT). Safe to repeat; posts with the current tag
 * are left intact.
 *
 * Run once after updating this Code.gs in the Apps Script project.
 */
/**
 * Remove Amazon search-results affiliate URLs from LIVE, SCHEDULED and DRAFT
 * posts. Existing specific product links and the rest of the article are kept.
 */
function removeAmazonSearchAffiliateLinksFromAllPosts() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('Amazon search-link cleanup skipped: another execution is running.');
  try {
    var posts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    var updatedPosts = 0;
    var removedLinks = 0;
    var postsWithProductLink = 0;
    var postsWithoutProductLink = 0;
    var errors = 0;

    posts.forEach(function(post) {
      if (!post || !post.id) return;
      var before = String(post.content || '');
      var after = before.replace(
        /<div\b[^>]*class=["'][^"']*\bht-related-amazon-products\b[^"']*["'][^>]*>[\s\S]*?<\/div\s*>/gi,
        function(block) {
          if (!/https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)/i.test(block)) return block;
          var anchors = block.match(/<a\b[^>]*href=["']https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)[^"']*["'][^>]*>/gi) || [];
          removedLinks += anchors.length;
          return '';
        }
      );
      after = after.replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, function(full, attrs, inner) {
        var match = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs || '');
        var href = String(match && (match[1] || match[2] || match[3]) || '').replace(/&amp;/gi, '&');
        if (/^https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)/i.test(href)) {
          removedLinks++;
          return inner || '';
        }
        return full;
      });

      if (hasHonestTroveAmazonLink_(after)) postsWithProductLink++;
      else postsWithoutProductLink++;

      if (after === before) return;
      try {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, { content: after });
        updatedPosts++;
        Logger.log('AMAZON SEARCH LINK REMOVED: ' + post.title + ' | ' + post._easyLifeStatus);
        Utilities.sleep(250);
      } catch (err) {
        errors++;
        Logger.log('AMAZON SEARCH LINK CLEANUP FAILED: ' + post.title + ' | ' + String(err).slice(0, 300));
      }
    });

    var result = {
      scanned: posts.length,
      updatedPosts: updatedPosts,
      searchLinksRemoved: removedLinks,
      postsWithSpecificProductLink: postsWithProductLink,
      postsWithoutSpecificProductLink: postsWithoutProductLink,
      errors: errors,
      finished: new Date().toISOString()
    };
    Logger.log('AMAZON SEARCH LINK CLEANUP FINISHED: ' + JSON.stringify(result));
    Logger.log('No replacement was guessed. Posts without a specific product ASIN remain flagged for product matching.');
    return result;
  } finally {
    lock.releaseLock();
  }
}

/**
 * Backwards-compatible name. It now only removes prohibited search links;
 * it never inserts search URLs or invents product destinations.
 */
function applyAffiliateLinksToAllExistingPosts() {
  Logger.log('Automatic search-link insertion is disabled. Running search-link cleanup only.');
  return removeAmazonSearchAffiliateLinksFromAllPosts();
}

function refreshBloggerTitlesOnly() {
  var posts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var titleSet = {};
  posts.forEach(function (post) {
    var title = String(post.title || '').trim();
    if (title) titleSet[title] = true;
  });

  var titles = Object.keys(titleSet);
  P.setProperty('BLOGGER_TITLES', JSON.stringify(titles));

  var blog = bloggerCall_('GET', '/blogs/' + cfg('BLOG_ID'));
  var currentUrl = String(blog.url || '').replace(/\/+$/, '');
  if (currentUrl) P.setProperty('BLOG_URL', currentUrl);

  Logger.log('Blogger title cache refreshed: ' + titles.length + ' unique titles.');
  Logger.log('Current Blogger name: ' + String(blog.name || '(not returned)'));
  Logger.log('Current Blogger URL: ' + (currentUrl || '(not returned)'));
  Logger.log('No Blogger posts were modified.');
  return { titleCount: titles.length, blogName: blog.name || '', blogUrl: currentUrl };
}

function normalizedArticleTitleKey_(title) {
  return String(title || '').replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;|&#160;/gi, ' ').replace(/&amp;/gi, ' and ')
    .toLowerCase().replace(/[^a-z0-9]+/g, ' ').replace(/\s+/g, ' ').trim();
}

function articleShingles_(html) {
  var value = String(html || '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script\s*>/gi, ' ')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style\s*>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;|&#160;/gi, ' ').replace(/&amp;/gi, ' and ')
    .replace(/&quot;|&#34;/gi, ' ').replace(/&#39;|&apos;/gi, ' ')
    .toLowerCase().replace(/[^a-z0-9]+/g, ' ').replace(/\s+/g, ' ').trim();
  var words = value ? value.split(' ') : [];
  if (words.length < 180) return null;
  var set = {};
  for (var i = 0; i <= words.length - 5; i++) set[words.slice(i, i + 5).join(' ')] = true;
  return { set: set, size: Object.keys(set).length, words: words.length };
}

function duplicateArticleSimilarity_(contentA, contentB) {
  var a = articleShingles_(contentA);
  var b = articleShingles_(contentB);
  if (!a || !b || Math.min(a.size, b.size) < 100) return null;
  var intersection = 0;
  Object.keys(a.set).forEach(function (key) { if (b.set[key]) intersection++; });
  var union = a.size + b.size - intersection;
  return {
    jaccard: union ? intersection / union : 0,
    containment: intersection / Math.min(a.size, b.size),
    wordsA: a.words,
    wordsB: b.words
  };
}

function isDuplicateArticleContent_(content, title, posts) {
  var key = normalizedArticleTitleKey_(title);
  return (posts || []).some(function (post) {
    var score = duplicateArticleSimilarity_(content, post.content || post.summary || '');
    if (!score) return false;
    var sameTitle = key && key === normalizedArticleTitleKey_(post.title || '');
    return (score.jaccard >= 0.95 && score.containment >= 0.97) ||
      (sameTitle && score.jaccard >= 0.82 && score.containment >= 0.92);
  });
}

function duplicateBloggerPosts_() {
  var posts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var rank = { LIVE: 0, SCHEDULED: 1, DRAFT: 2 };
  posts.sort(function (a, b) {
    var ar = rank[String(a._easyLifeStatus || '').toUpperCase()];
    var br = rank[String(b._easyLifeStatus || '').toUpperCase()];
    if (ar !== br) return ar - br;
    return String(a.published || a.updated || '').localeCompare(String(b.published || b.updated || ''));
  });

  var keepers = [];
  var duplicates = [];
  posts.forEach(function (post) {
    var key = normalizedArticleTitleKey_(post.title || '');
    var found = null;
    for (var i = 0; i < keepers.length; i++) {
      var keep = keepers[i];
      var score = duplicateArticleSimilarity_(
        post.content || post.summary || '', keep.content || keep.summary || ''
      );
      if (!score) continue;
      var sameTitle = key && key === normalizedArticleTitleKey_(keep.title || '');
      if ((score.jaccard >= 0.95 && score.containment >= 0.97) ||
          (sameTitle && score.jaccard >= 0.82 && score.containment >= 0.92)) {
        found = { post: keep, score: score };
        break;
      }
    }
    if (found) duplicates.push({ duplicate: post, keep: found.post, score: found.score });
    else keepers.push(post);
  });
  return duplicates;
}

/** Read-only scan; inspect its log before running cleanupDuplicateArticles(). */
function previewDuplicateArticles() {
  var rows = duplicateBloggerPosts_();
  Logger.log('Duplicate scan finished. Candidate duplicate posts=' + rows.length);
  rows.forEach(function (row, i) {
    Logger.log(
      (i + 1) + '. status=' + row.duplicate._easyLifeStatus +
      ' | duplicate=' + row.duplicate.title + ' | postId=' + row.duplicate.id +
      ' | keepPostId=' + row.keep.id +
      ' | similarity=' + row.score.jaccard.toFixed(3) +
      ' | containment=' + row.score.containment.toFixed(3)
    );
  });
  return rows.map(function (row) {
    return {
      duplicatePostId: String(row.duplicate.id),
      duplicateTitle: String(row.duplicate.title || ''),
      duplicateStatus: String(row.duplicate._easyLifeStatus || ''),
      keepPostId: String(row.keep.id),
      keepTitle: String(row.keep.title || ''),
      similarity: row.score.jaccard
    };
  });
}

/** Deletes only highly-confident duplicates identified by the same conservative detector. */
function cleanupDuplicateArticles() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('Duplicate cleanup skipped: another script execution is running.');
  try {
    var rows = duplicateBloggerPosts_();
    var deleted = 0;
    rows.forEach(function (row) {
      bloggerCall_('DELETE', '/blogs/' + cfg('BLOG_ID') + '/posts/' + row.duplicate.id);
      deleted++;
      Logger.log('Deleted duplicate postId=' + row.duplicate.id + ' | kept postId=' + row.keep.id +
        ' | title=' + row.duplicate.title);
      Utilities.sleep(400);
    });
    Logger.log('Duplicate cleanup complete. Deleted=' + deleted);
    return deleted;
  } finally {
    lock.releaseLock();
  }
}

function extractAmazonAsins_(html) {
  var found = {};
  var anchors = String(html || '').match(/<a\b[^>]*>/gi) || [];
  anchors.forEach(function (anchor) {
    var href = anchor.match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')/i);
    if (!href) return;
    var url = String(href[1] || href[2] || '').replace(/&amp;/gi, '&');
    var asin = url.match(/https?:\/\/(?:www\.)?amazon\.com\/dp\/([A-Z0-9]{10})(?:[/?&#]|$)/i);
    if (asin) found[asin[1].toUpperCase()] = true;
  });
  return Object.keys(found);
}

function amazonLinkAsin_(anchorAttrs) {
  var href = String(anchorAttrs || '').match(/\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')/i);
  if (!href) return '';
  var url = String(href[1] || href[2] || '').replace(/&amp;/gi, '&');
  var match = url.match(/https?:\/\/(?:www\.)?amazon\.com\/(?:dp|gp\/product)\/([A-Z0-9]{10})(?:[/?&#]|$)/i);
  return match ? match[1].toUpperCase() : '';
}

function replaceAmazonAnchorAsin_(anchorAttrs, newAsin) {
  var asin = String(newAsin || '').trim().toUpperCase();
  if (!/^[A-Z0-9]{10}$/.test(asin)) return String(anchorAttrs || '');
  var newUrl = 'https://www.amazon.com/dp/' + asin + '?tag=' + encodeURIComponent(AMAZON_ASSOCIATE_TAG_);
  var replaced = false;
  var attrs = String(anchorAttrs || '').replace(
    /\bhref\s*=\s*(["'])(.*?)\1/i,
    function (full, quote) {
      replaced = true;
      return 'href=' + quote + newUrl + quote;
    }
  );
  return replaced ? attrs : String(anchorAttrs || '');
}

function amazonStockEvidenceFresh_(stock, now) {
  if (!stock) return false;
  var source = String(stock.stock_source || '').toLowerCase();
  if (['creators_api', 'serpapi', 'apify'].indexOf(source) === -1 &&
      !(source === 'manual' && stock.manual_verified === true)) return false;
  var checkedAt = Number(stock.stock_checked_at || 0);
  return checkedAt > 0 && checkedAt <= now &&
    (now - checkedAt) <= AMAZON_STOCK_MAX_AGE_SECONDS;
}

function amazonStockStatusExplicitlyBad_(status) {
  return [
    'OUT_OF_STOCK', 'OUTOFSTOCK', 'UNAVAILABLE',
    'AVAILABLEDATE', 'AVAILABLE_DATE', 'LEADTIME',
    'PREORDER', 'ITEM_NOT_FOUND'
  ].indexOf(String(status || '').toUpperCase()) !== -1;
}

function disableAmazonLinksForAsins_(html, disallowed) {
  return String(html || '').replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, function (full, attrs, inner) {
    var asin = amazonLinkAsin_(attrs);
    if (!asin || !disallowed[asin]) return full;
    return '<span class="amazon-unavailable">' + inner + '</span>';
  });
}

function postSlugMaps_(indexPosts) {
  var byTitle = {};
  var duplicateTitles = {};
  var byPostId = {};
  (indexPosts || []).forEach(function (meta) {
    var key = String(meta.title || '').trim().toLowerCase();
    if (!key) return;
    if (Object.prototype.hasOwnProperty.call(byTitle, key)) duplicateTitles[key] = true;
    else byTitle[key] = meta.slug;
  });
  Object.keys(duplicateTitles).forEach(function (key) { byTitle[key] = ''; });
  getPublished_().forEach(function (post) {
    if (post && post.post_id && post.slug) byPostId[String(post.post_id)] = post.slug;
  });
  return { byTitle: byTitle, byPostId: byPostId };
}

/**
 * Reads all LIVE and SCHEDULED Blogger posts, reserves their existing products,
 * then starts the GitHub audit. Queue-managed posts are prioritised by their
 * Blogger slug; unmanaged posts become external ASIN reservations.
 */
function auditAmazonProducts() {
  Logger.log('Amazon stock audit is paused: Apify stock verification is unavailable/disabled. No GitHub workflow was dispatched.');
  return;
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Amazon stock audit skipped: another script execution is running.');
    return;
  }
  try {
    var token = getGitHubPAT_();
    if (!token) throw new Error('GITHUB_PAT is missing; cannot dispatch the product audit workflow.');

    var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
    var queuePosts = index.posts || [];
    var maps = postSlugMaps_(queuePosts);
    var blogPosts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    var statusRank = { LIVE: 0, SCHEDULED: 1, DRAFT: 2 };
    blogPosts.sort(function (a, b) {
      var statusA = statusRank[String(a._easyLifeStatus || '').toUpperCase()];
      var statusB = statusRank[String(b._easyLifeStatus || '').toUpperCase()];
      if (statusA !== statusB) return statusA - statusB;
      return String(a.published || a.updated || '').localeCompare(String(b.published || b.updated || ''));
    });
    var externalAsins = {};
    var managedSlugs = [];
    var managedSeen = {};
    var liveCount = 0;
    var scheduledCount = 0;
    var draftCount = 0;
    var bloggerTitles = {};

    blogPosts.forEach(function (post) {
      var status = String(post._easyLifeStatus || post.status || '').toUpperCase();
      if (status === 'SCHEDULED') scheduledCount++;
      else if (status === 'DRAFT') draftCount++;
      else liveCount++;
      var title = String(post.title || '').trim();
      if (title) bloggerTitles[title] = true;
      var slug = maps.byPostId[String(post.id)] ||
        maps.byTitle[String(post.title || '').trim().toLowerCase()] || '';
      if (slug) {
        if (!managedSeen[slug]) {
          managedSeen[slug] = true;
          managedSlugs.push(slug);
        }
      } else {
        extractAmazonAsins_(post.content || '').forEach(function (asin) {
          externalAsins[asin] = true;
        });
      }
    });

    var reservedExternal = Object.keys(externalAsins).sort();
    var reservedManaged = managedSlugs;
    P.setProperty('BLOG_EXTERNAL_ASINS', JSON.stringify(reservedExternal));
    P.setProperty('BLOG_RESERVED_SLUGS', JSON.stringify(reservedManaged));
    P.setProperty('BLOGGER_TITLES', JSON.stringify(Object.keys(bloggerTitles)));

    var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
    var url = 'https://api.github.com/repos/' + repo +
      '/actions/workflows/backfill-product-links.yml/dispatches';
    var response = UrlFetchApp.fetch(url, {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: 'Bearer ' + token,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28'
      },
      payload: JSON.stringify({
        ref: 'main',
        inputs: {
          allow_paid_lookup: false,
          external_asins: JSON.stringify(reservedExternal),
          published_slugs: JSON.stringify(reservedManaged),
          blogger_titles: JSON.stringify(Object.keys(bloggerTitles))
        }
      }),
      muteHttpExceptions: true
    });
    var httpStatus = response.getResponseCode();
    if (httpStatus !== 204) {
      throw new Error('Amazon product audit dispatch failed (' + httpStatus + '): ' +
        response.getContentText().slice(0, 500));
    }
    P.setProperty('AMAZON_AUDIT_LAST_DISPATCH_MS', String(Date.now()));
    Logger.log(
      'Amazon audit dispatched. Blogger posts: live=' + liveCount +
      ', scheduled=' + scheduledCount +
      ', drafts=' + draftCount +
      ', queue-managed=' + reservedManaged.length +
      ', external ASIN reservations=' + reservedExternal.length +
      ', Blogger titles=' + Object.keys(bloggerTitles).length
    );
  } finally {
    lock.releaseLock();
  }
}

/**
 * One-time (and safe to repeat) migration for existing affiliate posts.
 * Covers LIVE, SCHEDULED, and DRAFT Blogger posts without changing article copy,
 * product destinations, labels, or publication dates.
 */
function syncAffiliateDisclosures() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Affiliate disclosure sync skipped: another execution is running.');
    return;
  }
  try {
    var posts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    var updated = 0;
    var checked = 0;
    var noAmazonLinks = 0;
    var errors = 0;

    posts.forEach(function(post) {
      if (!post || !post.id) return;
      var current = String(post.content || '');
      if (!/amazon\.com/i.test(current)) {
        noAmazonLinks++;
        return;
      }
      checked++;
      var revised = ensureAffiliateDisclosures_(current);
      if (revised === current) return;
      try {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          content: revised
        });
        updated++;
        Logger.log('DISCLOSURE UPDATED: ' + post.title + ' | ' + post._easyLifeStatus);
        Utilities.sleep(350);
      } catch (err) {
        errors++;
        Logger.log('DISCLOSURE UPDATE FAILED: ' + post.title + ' | ' + err);
      }
    });

    Logger.log(
      'Affiliate disclosure migration complete. Checked=' + checked +
      ', updated=' + updated + ', already current=' + (checked - updated - errors) +
      ', no Amazon links=' + noAmazonLinks + ', errors=' + errors
    );
    return { checked: checked, updated: updated, noAmazonLinks: noAmazonLinks, errors: errors };
  } finally {
    lock.releaseLock();
  }
}

/**
 * Sync audited queue HTML to existing live/scheduled Blogger posts, and disable
 * any unmanaged Amazon link that is out of stock, stale, or duplicated.
 */
function syncPublishedProductLinks() {
  if (String(P.getProperty('CONTENT_WRITES_PAUSED') || 'false').toLowerCase() === 'true') {
    Logger.log('Product-link sync is paused: CONTENT_WRITES_PAUSED is true.');
    return;
  }
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Product-link sync skipped: another execution is running.');
    return;
  }
  try {
    try {
      syncCategoryPage();
    } catch (categoryError) {
      Logger.log('CATEGORY PAGE SYNC FAILED (product-link sync continues): ' + String(categoryError).slice(0, 300));
    }
    var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
    var audit;
    try {
      audit = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/product-audit.json');
    } catch (auditErr) {
      Logger.log('Product-link sync skipped: stock audit has not completed yet.');
      return;
    }
    var stockByAsin = audit.stock_by_asin || {};
    var manualVerifiedAsins = {};
    var bySlug = {};
    (index.posts || []).forEach(function (meta) {
      if (!meta || !meta.slug) return;
      bySlug[meta.slug] = meta;
      // A newly generated item may be newer than the last site-wide audit.
      // Only a fresh, explicitly sourced Creators API, SerpApi, or Apify stock check is valid until it expires.
      (meta.items || []).forEach(function (item) {
        var asin = String(item && item.asin || '').toUpperCase();
        var checkedAt = Number(item && item.stock_checked_at || 0);
        var stockSource = String(item && item.stock_source || '').toLowerCase();
        var existing = stockByAsin[asin];
        if (/^[A-Z0-9]{10}$/.test(asin) && item.manual_verified === true && stockSource === 'manual') {
          manualVerifiedAsins[asin] = true;
          // Preserve a newer official Amazon audit over old manual evidence.
          if (!existing || checkedAt > Number(existing.stock_checked_at || 0) ||
              String(existing.stock_source || '').toLowerCase() === 'manual') {
            stockByAsin[asin] = {
              parent_asin: String(item.parent_asin || asin).toUpperCase(),
              availability_type: String(item.availability_type || 'IN_STOCK').toUpperCase(),
              stock_checked_at: checkedAt,
              stock_source: 'manual',
              manual_verified: true
            };
          }
        } else if (/^[A-Z0-9]{10}$/.test(asin) && (stockSource === 'apify' || stockSource === 'serpapi' || stockSource === 'creators_api') &&
            checkedAt > Number(existing && existing.stock_checked_at || 0)) {
          stockByAsin[asin] = {
            parent_asin: String(item.parent_asin || asin).toUpperCase(),
            availability_type: String(item.availability_type || 'UNKNOWN').toUpperCase(),
            stock_checked_at: checkedAt,
            stock_source: stockSource,
            replacement_asin: String(existing && existing.replacement_asin || ''),
            replacement_title: String(existing && existing.replacement_title || '')
          };
        }
      });
    });
    var maps = postSlugMaps_(index.posts || []);
    var blogPosts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    var statusRank = { LIVE: 0, SCHEDULED: 1, DRAFT: 2 };
    blogPosts.sort(function (a, b) {
      var statusA = statusRank[String(a._easyLifeStatus || a.status || '').toUpperCase()];
      var statusB = statusRank[String(b._easyLifeStatus || b.status || '').toUpperCase()];
      if (statusA !== statusB) return statusA - statusB;
      return String(a.published || a.updated || '').localeCompare(String(b.published || b.updated || ''));
    });

    var usedAsins = {};
    var usedParents = {};
    var updated = 0;
    var blockedLinks = 0;
    var skipped = 0;
    var now = Math.floor(Date.now() / 1000);

    blogPosts.forEach(function (post) {
      if (!post || !post.id) return;
      var slug = maps.byPostId[String(post.id)] ||
        maps.byTitle[String(post.title || '').trim().toLowerCase()] || '';
      var meta = slug ? bySlug[slug] : null;
      var rawPostContent = String(post.content || '');
      var originalContent = sanitizePostHtml_(rawPostContent, meta);
      var hasEditorialEnhancement =
        rawPostContent.indexOf('<!-- honest-trove-enhancement:v1 -->') !== -1 ||
        rawPostContent.indexOf('<!-- honest-trove-product-health:v1 -->') !== -1;
      // Once an article has been editorially enhanced, Blogger becomes the
      // source of truth for its body. Queue HTML is older and must never
      // overwrite the added editorial sections during a later stock sync.
      var html = hasEditorialEnhancement
        ? rawPostContent
        : (meta && meta.html_file
          ? fetchText_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/' + meta.html_file)
          : rawPostContent);
      // Keep healthy Amazon links. Only explicit, recent Amazon evidence can
      // deactivate an unavailable/deleted ASIN; API/network uncertainty is fail-open.
      var preservedLinks = 0;
      var blockedLinksForPost = 0;
      var replacedLinksForPost = 0;
      html = html.replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, function (full, attrs, inner) {
        var asin = amazonLinkAsin_(attrs);
        if (!asin) return full;
        preservedLinks++;
        var stock = stockByAsin[asin];
        var parent = String(stock && stock.parent_asin || asin).toUpperCase();
        var status = String(stock && stock.availability_type || '').toUpperCase();
        var fresh = amazonStockEvidenceFresh_(stock, now);

        if (fresh && amazonStockStatusExplicitlyBad_(status)) {
          var replacementAsin = String(stock.replacement_asin || '').trim().toUpperCase();
          var replacement = replacementAsin ? stockByAsin[replacementAsin] : null;
          var replacementStatus = String(replacement && replacement.availability_type || '').toUpperCase();
          var replacementFresh = amazonStockEvidenceFresh_(replacement, now);
          if (/^[A-Z0-9]{10}$/.test(replacementAsin) &&
              replacementAsin !== asin &&
              replacementFresh &&
              AMAZON_STOCK_ALLOWED[replacementStatus]) {
            replacedLinksForPost++;
            usedAsins[replacementAsin] = true;
            usedParents[String(replacement.parent_asin || replacementAsin).toUpperCase()] = true;
            Logger.log('REPLACED UNAVAILABLE AMAZON ASIN: ' + asin + ' -> ' + replacementAsin +
              ' | ' + post.title);
            return '<a' + replaceAmazonAnchorAsin_(attrs, replacementAsin) + '>' + inner + '</a>';
          }

          blockedLinksForPost++;
          blockedLinks++;
          Logger.log('BLOCKED AMAZON LINK: ' + asin + ' | ' + status + ' | ' + post.title);
          return '<span class="amazon-product-unavailable" data-amazon-unavailable-asin="' +
            asin + '">' + inner + ' <em>(currently unavailable at Amazon)</em></span>';
        }

        // Reserve only a currently verified, available product. Unknown,
        // stale, or missing API results never change link clickability.
        if (AMAZON_STOCK_ALLOWED[status] && fresh) {
          usedAsins[asin] = true;
          usedParents[parent] = true;
        }
        return full;
      });
      if (preservedLinks) {
        Logger.log(
          'AMAZON LINK HEALTH: ' + post.title +
          ' | checked anchors=' + preservedLinks +
          ' | replaced=' + replacedLinksForPost +
          ' | blocked=' + blockedLinksForPost
        );
      }
      if (blockedLinksForPost || replacedLinksForPost) {
        html = '<!-- honest-trove-product-health:v1 -->\n' + html;
      }

      html = ensureAffiliateDisclosures_(html);
      html = sanitizePostHtml_(html, meta);
      if (html !== originalContent) {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          content: html
        });
        updated++;
        Logger.log('SYNCED STOCK-SAFE LINKS: ' + post.title + ' (' + String(post.status || '') + ')');
        Utilities.sleep(500);
      } else {
        // Even if content did not change, this post reserves its products for later articles.
      }
    });

    var externalProducts = audit.external_products || {};
    var externalAsins = [];
    var externalParents = [];
    Object.keys(externalProducts).forEach(function (asin) {
      externalAsins.push(asin);
      var parent = String(externalProducts[asin].parent_asin || asin).toUpperCase();
      externalParents.push(parent);
    });
    P.setProperty('BLOG_EXTERNAL_ASINS', JSON.stringify(externalAsins));
    P.setProperty('BLOG_EXTERNAL_PARENT_ASINS', JSON.stringify(externalParents));
    P.setProperty('AMAZON_AUDIT_LAST_SYNC_MS', String(Date.now()));
    Logger.log(
      'Stock-safe product sync complete. Updated posts=' + updated +
      ', disabled links=' + blockedLinks + ', skipped=' + skipped
    );
  } finally {
    lock.releaseLock();
  }
}


/**
 * Published-content enhancement bridge.
 * Exports every LIVE Blogger post to a backed-up GitHub input file, dispatches
 * the AI enhancement workflow, then safely applies the completed HTML in
 * small batches. Only post.content is patched; title, labels, status and dates
 * are never sent in the update request.
 */
function enhancementGitHubToken_() {
  return getGitHubPAT_();
}

function enhancementGitHubRequest_(method, path, payload, allowNotFound) {
  var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
  var url = 'https://api.github.com/repos/' + repo + '/' + String(path || '').replace(/^\/+/, '');
  var options = {
    method: method,
    headers: {
      Authorization: 'Bearer ' + enhancementGitHubToken_(),
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28'
    },
    muteHttpExceptions: true
  };
  if (payload) {
    options.contentType = 'application/json';
    options.payload = JSON.stringify(payload);
  }
  var response = UrlFetchApp.fetch(url, options);
  var code = response.getResponseCode();
  var body = response.getContentText();
  if (allowNotFound && code === 404) return null;
  if (code === 403) {
    throw new Error('GitHub API 403 for ' + path +
      ': GITHUB_PAT in Apps Script needs Contents: Read and write and Actions: Read and write permissions on ' +
      repo + '. ' + body.slice(0, 300));
  }
  if (code < 200 || code >= 300) {
    throw new Error('GitHub API ' + code + ' for ' + path + ': ' + body.slice(0, 500));
  }
  return body ? JSON.parse(body) : {};
}


/**
 * Diagnose the exact GitHub identity and repository visibility of the token
 * stored in Apps Script. This function never logs or returns the token value.
 */
function diagnoseGitHubEnhancementToken() {
  var keyName = githubPatPropertyName_();
  if (!keyName) {
    Logger.log('GITHUB PAT PROPERTY: MISSING');
    Logger.log('Legacy GITHUB_ACTIONS_TOKEN/GITHUB_TOKEN values are ignored.');
    return { ok: false, reason: 'GITHUB_PAT_missing' };
  }

  var token = getGitHubPAT_();
  var headers = {
    Authorization: 'Bearer ' + token,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28'
  };

  Logger.log('TOKEN PROPERTY: GITHUB_PAT');
  Logger.log('TOKEN LENGTH: ' + token.length);
  Logger.log('TOKEN FINGERPRINT: ' + githubPATFingerprint_(token));

  var userResponse = UrlFetchApp.fetch('https://api.github.com/user', {
    method: 'get', headers: headers, muteHttpExceptions: true
  });
  var userCode = userResponse.getResponseCode();
  Logger.log('GITHUB AUTHENTICATION: HTTP ' + userCode);
  if (userCode !== 200) {
    Logger.log('GitHub rejected GITHUB_PAT. No repository or workflow changes were made.');
    Logger.log('GitHub response: ' + userResponse.getContentText().slice(0, 250));
    return { ok: false, reason: 'authentication_failed', status: userCode, property: keyName };
  }

  var user = JSON.parse(userResponse.getContentText() || '{}');
  var login = String(user.login || '');
  Logger.log('AUTHENTICATED ACCOUNT: ' + (login || '(not returned)'));

  var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
  var repoResponse = UrlFetchApp.fetch('https://api.github.com/repos/' + repo, {
    method: 'get', headers: headers, muteHttpExceptions: true
  });
  var repoCode = repoResponse.getResponseCode();
  Logger.log('REPOSITORY ACCESS: HTTP ' + repoCode);
  if (repoCode !== 200) {
    Logger.log('Check that the PAT resource owner is thrustcart-web and easylifehub is selected.');
    Logger.log('GitHub response: ' + repoResponse.getContentText().slice(0, 250));
    return { ok: false, reason: 'repository_not_accessible', status: repoCode, property: keyName, login: login };
  }

  var contentsResponse = UrlFetchApp.fetch(
    'https://api.github.com/repos/' + repo + '/contents/README_AR.md?ref=main',
    { method: 'get', headers: headers, muteHttpExceptions: true }
  );
  var contentsCode = contentsResponse.getResponseCode();
  Logger.log('CONTENTS READ TEST: HTTP ' + contentsCode);

  var workflowResponse = UrlFetchApp.fetch(
    'https://api.github.com/repos/' + repo + '/actions/workflows/enhance-published-articles.yml',
    { method: 'get', headers: headers, muteHttpExceptions: true }
  );
  var workflowCode = workflowResponse.getResponseCode();
  Logger.log('ACTIONS WORKFLOW READ TEST: HTTP ' + workflowCode);
  Logger.log('Required fine-grained PAT permissions: Contents=Read and write; Actions=Read and write.');
  Logger.log('GET tests do not independently prove write permission; a future approved dispatch/write confirms that.');

  var ok = login.toLowerCase() === 'thrustcart-web' &&
    repoCode === 200 && contentsCode === 200 && workflowCode === 200;
  Logger.log('DIAGNOSTIC RESULT: ' + (ok ? 'PASS' : 'CHECK ACCOUNT/REPOSITORY/PERMISSIONS'));

  return {
    ok: ok,
    property: keyName,
    login: login,
    repository: repo,
    repositoryStatus: repoCode,
    contentsReadStatus: contentsCode,
    actionsReadStatus: workflowCode
  };
}

function inspectGitHubPATStatus() {
  if (!githubPatPropertyName_()) {
    Logger.log('GITHUB PAT PROPERTY: MISSING');
    Logger.log('Legacy GITHUB_ACTIONS_TOKEN/GITHUB_TOKEN values are ignored.');
    return { ok: false, reason: 'GITHUB_PAT_missing' };
  }
  return diagnoseGitHubEnhancementToken();
}


function enhancementGitHubPutJson_(path, value, message) {
  var encodedPath = String(path).split('/').map(encodeURIComponent).join('/');
  var existing = enhancementGitHubRequest_('get', 'contents/' + encodedPath + '?ref=main', null, true);
  var textValue = JSON.stringify(value);
  var content = Utilities.base64Encode(Utilities.newBlob(textValue, 'application/json').getBytes());
  var payload = {
    message: message,
    content: content,
    branch: 'main'
  };
  if (existing && existing.sha) payload.sha = existing.sha;
  return enhancementGitHubRequest_('put', 'contents/' + encodedPath, payload, false);
}

function enhancementGitHubGetJson_(path) {
  // Read the public raw file directly so large multi-article results are not
  // subject to the GitHub Contents API's base64 response-size limit.
  var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
  var rawPath = String(path).split('/').map(encodeURIComponent).join('/');
  var url = 'https://raw.githubusercontent.com/' + repo + '/main/' + rawPath;
  var response = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  var code = response.getResponseCode();
  if (code < 200 || code >= 300) {
    throw new Error('GitHub enhancement output is not ready (' + code + '): ' + path);
  }
  return JSON.parse(response.getContentText());
}

function enhancementSha256_(value) {
  var bytes = Utilities.computeDigest(
    Utilities.DigestAlgorithm.SHA_256,
    String(value || ''),
    Utilities.Charset.UTF_8
  );
  return bytes.map(function (byte) {
    var unsigned = byte < 0 ? byte + 256 : byte;
    return ('0' + unsigned.toString(16)).slice(-2);
  }).join('');
}

function enhancementAnchorHrefs_(html) {
  var hrefs = [];
  String(html || '').replace(/<a\b([^>]*)>/gi, function (tag, attrs) {
    var match = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs || '');
    if (match) {
      for (var i = 1; i <= 3; i++) {
        if (match[i] !== undefined) {
          hrefs.push(String(match[i]));
          break;
        }
      }
    }
    return tag;
  });
  return hrefs;
}

function enhancementIsAmazonHref_(href) {
  var value = String(href || '').replace(/&amp;/gi, '&').trim();
  var match = /^https?:\/\/([^\/?#]+)/i.exec(value);
  if (!match) return false;
  var host = match[1].toLowerCase().replace(/:\d+$/, '');
  return host === 'amazon.com' || host.endsWith('.amazon.com') ||
    host === 'amzn.to' || host === 'amzn.com';
}

function enhancementSameAmazonLinks_(before, after) {
  var first = enhancementAnchorHrefs_(before).filter(enhancementIsAmazonHref_);
  var secondAmazon = enhancementAnchorHrefs_(after).filter(enhancementIsAmazonHref_);
  if (first.length !== secondAmazon.length) return false;
  for (var i = 0; i < first.length; i++) {
    if (first[i] !== secondAmazon[i]) return false;
  }

  // Commons/Creative Commons links are permitted only when explicitly marked
  // as image-license attribution by the renderer.
  var allAnchorsAreAllowed = true;
  String(after || '').replace(/<a\b([^>]*)>/gi, function (tag, attrs) {
    var match = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs || '');
    var href = match ? String(match[1] || match[2] || match[3] || '').replace(/&amp;/gi, '&') : '';
    if (enhancementIsAmazonHref_(href)) return tag;
    var marked = /\bdata-image-attribution\s*=\s*["']1["']/i.test(attrs || '');
    var hostMatch = /^https?:\/\/([^\/?#]+)/i.exec(href);
    var host = hostMatch ? hostMatch[1].toLowerCase().replace(/:\d+$/, '') : '';
    var markedSource = /\bdata-ht-source\s*=\s*["']1["']/i.test(attrs || '');
    if (!(marked && (host === 'commons.wikimedia.org' || host === 'creativecommons.org')) &&
        !(markedSource && isApprovedEditorialSourceHref_(href)) &&
        !isInternalBlogHref_(href)) {
      allAnchorsAreAllowed = false;
    }
    return tag;
  });
  return allAnchorsAreAllowed;
}

/**
 * START: capture all currently published Blogger posts and queue an AI job.
 * Run this once. The full original HTML is backed up in the GitHub job input.
 */
function startPublishedArticleEnhancement() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Enhancement start skipped: another Apps Script execution is running.');
    return;
  }
  try {
    var activeBatch = String(P.getProperty('PUBLISHED_ENHANCEMENT_BATCH_ID') || '').trim();
    if (activeBatch) {
      throw new Error('An enhancement batch is already active: ' + activeBatch +
        '. Apply its output or finish it before starting another batch.');
    }

    var posts = listBlogPostsByStatus_('LIVE');
    if (!posts.length) {
      Logger.log('No LIVE Blogger posts found. Nothing to enhance.');
      return;
    }

    var batchId = 'ht-enhance-' + Utilities.formatDate(new Date(), 'UTC', 'yyyyMMdd-HHmmss') +
      '-' + Utilities.getUuid().replace(/-/g, '').slice(0, 8);
    var exportPosts = posts.map(function (post) {
      return {
        id: String(post.id || ''),
        title: String(post.title || ''),
        status: 'LIVE',
        published: String(post.published || ''),
        updated: String(post.updated || ''),
        content: String(post.content || '')
      };
    }).filter(function (post) { return post.id && post.content; });

    if (!exportPosts.length) throw new Error('LIVE Blogger posts were found, but none had readable HTML content.');

    var input = {
      schema_version: 1,
      batch_id: batchId,
      blog_id: String(cfg('BLOG_ID')),
      blog_url: blogUrl_(),
      created_at: new Date().toISOString(),
      scope: 'LIVE_ONLY',
      rules: {
        preserve_existing_html_structure: true,
        preserve_amazon_hrefs_exactly: true,
        remove_non_amazon_anchor_links: true,
        append_only_editorial_enhancement: true
      },
      posts: exportPosts
    };
    var inputPath = 'content/enhancement/jobs/' + batchId + '.input.json';
    enhancementGitHubPutJson_(inputPath, input,
      'backup: export LIVE Blogger posts for enhancement ' + batchId);

    var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
    var dispatchUrl = 'https://api.github.com/repos/' + repo +
      '/actions/workflows/enhance-published-articles.yml/dispatches';
    var dispatch = UrlFetchApp.fetch(dispatchUrl, {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: 'Bearer ' + enhancementGitHubToken_(),
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28'
      },
      payload: JSON.stringify({ ref: 'main', inputs: { batch_id: batchId } }),
      muteHttpExceptions: true
    });
    var status = dispatch.getResponseCode();
    if (status !== 204) {
      throw new Error('Enhancement workflow dispatch failed (' + status + '): ' +
        dispatch.getContentText().slice(0, 500) +
        '. The original backup remains at ' + inputPath);
    }

    P.setProperty('PUBLISHED_ENHANCEMENT_BATCH_ID', batchId);
    P.setProperty('PUBLISHED_ENHANCEMENT_APPLY_INDEX', '0');
    P.setProperty('PUBLISHED_ENHANCEMENT_EXPECTED', String(exportPosts.length));
    P.setProperty('PUBLISHED_ENHANCEMENT_APPLIED', '0');
    P.setProperty('PUBLISHED_ENHANCEMENT_SKIPPED', '0');
    P.setProperty('PUBLISHED_ENHANCEMENT_ERRORS', '0');
    Logger.log('PUBLISHED ARTICLE ENHANCEMENT DISPATCHED');
    Logger.log('Batch ID: ' + batchId);
    Logger.log('LIVE posts exported: ' + exportPosts.length);
    Logger.log('Original HTML backup: ' + inputPath);
    Logger.log('Next: wait for the GitHub workflow to finish successfully, then run applyPublishedArticleEnhancement().');
    return { batchId: batchId, posts: exportPosts.length, inputPath: inputPath };
  } finally {
    lock.releaseLock();
  }
}

/**
 * APPLY: update at most five LIVE posts per execution. Additional one-time
 * triggers continue automatically until all results have been checked.
 */
function applyPublishedArticleEnhancement() {
  if (String(P.getProperty('CONTENT_WRITES_PAUSED') || 'false').toLowerCase() === 'true') {
    Logger.log('Published-article enhancement is paused: CONTENT_WRITES_PAUSED is true.');
    return;
  }
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Enhancement apply skipped: another execution holds the script lock.');
    return;
  }
  try {
    var batchId = String(P.getProperty('PUBLISHED_ENHANCEMENT_BATCH_ID') || '').trim();
    if (!batchId) {
      Logger.log('No active published-article enhancement batch.');
      return;
    }

    var outputPath = 'content/enhancement/jobs/' + batchId + '.output.json';
    var output;
    try {
      output = enhancementGitHubGetJson_(outputPath);
    } catch (readError) {
      Logger.log('Enhancement output is not available yet. Confirm the GitHub workflow succeeded, then run this function again. ' +
        String(readError).slice(0, 350));
      return;
    }
    if (String(output.batch_id || '') !== batchId || !Array.isArray(output.results)) {
      throw new Error('Enhancement output batch ID or result structure is invalid.');
    }

    var livePosts = listBlogPostsByStatus_('LIVE');
    var liveById = {};
    livePosts.forEach(function (post) { liveById[String(post.id)] = post; });

    var results = output.results;
    var expectedResults = Number(P.getProperty('PUBLISHED_ENHANCEMENT_EXPECTED') || 0);
    if (expectedResults && results.length !== expectedResults) {
      throw new Error('Enhancement result count mismatch: expected=' + expectedResults +
        ', received=' + results.length + '. No Blogger posts were changed by this execution.');
    }
    var start = Math.max(0, Number(P.getProperty('PUBLISHED_ENHANCEMENT_APPLY_INDEX') || 0));
    var end = Math.min(results.length, start + 5);
    var applied = Number(P.getProperty('PUBLISHED_ENHANCEMENT_APPLIED') || 0);
    var skipped = Number(P.getProperty('PUBLISHED_ENHANCEMENT_SKIPPED') || 0);
    var errors = Number(P.getProperty('PUBLISHED_ENHANCEMENT_ERRORS') || 0);

    for (var i = start; i < end; i++) {
      var item = results[i] || {};
      if (item.status !== 'enhanced') {
        skipped++;
        Logger.log('ENHANCEMENT SKIPPED: ' + (item.title || item.post_id || 'unknown') +
          ' | status=' + String(item.status || 'missing') +
          (item.error ? ' | ' + String(item.error).slice(0, 180) : ''));
        continue;
      }

      var postId = String(item.post_id || '');
      var currentPost = liveById[postId];
      if (!currentPost) {
        skipped++;
        Logger.log('ENHANCEMENT SKIPPED: post is no longer LIVE or cannot be found | ' + postId);
        continue;
      }

      var currentHtml = String(currentPost.content || '');
      var revisedHtml = String(item.content || '');
      if (!item.original_sha256 || enhancementSha256_(currentHtml) !== String(item.original_sha256)) {
        skipped++;
        Logger.log('ENHANCEMENT CONFLICT: article changed after export; left untouched | ' + currentPost.title);
        continue;
      }
      if (revisedHtml.indexOf('<!-- honest-trove-enhancement:v1 -->') === -1 ||
          !enhancementSameAmazonLinks_(currentHtml, revisedHtml)) {
        skipped++;
        Logger.log('ENHANCEMENT VALIDATION FAILED: structure/link safety check did not pass | ' + currentPost.title);
        continue;
      }

      try {
        // Content-only PATCH: keep Blogger's original title, labels and dates.
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + postId, {
          content: revisedHtml
        });
        applied++;
        Logger.log('ENHANCED LIVE ARTICLE: ' + currentPost.title +
          ' | added words=' + Number(item.added_words || 0) +
          ' | provider=' + String(item.provider || 'unknown'));
        Utilities.sleep(350);
      } catch (patchError) {
        errors++;
        Logger.log('ENHANCEMENT UPDATE FAILED: ' + currentPost.title + ' | ' +
          String(patchError).slice(0, 250));
      }
    }

    P.setProperty('PUBLISHED_ENHANCEMENT_APPLY_INDEX', String(end));
    P.setProperty('PUBLISHED_ENHANCEMENT_APPLIED', String(applied));
    P.setProperty('PUBLISHED_ENHANCEMENT_SKIPPED', String(skipped));
    P.setProperty('PUBLISHED_ENHANCEMENT_ERRORS', String(errors));

    if (end < results.length) {
      ScriptApp.getProjectTriggers().forEach(function (trigger) {
        if (trigger.getHandlerFunction() === 'applyPublishedArticleEnhancement') {
          ScriptApp.deleteTrigger(trigger);
        }
      });
      ScriptApp.newTrigger('applyPublishedArticleEnhancement').timeBased().after(60 * 1000).create();
      Logger.log('Enhancement progress: ' + end + '/' + results.length +
        ' checked. The next batch of up to five posts is scheduled automatically.');
    } else {
      Logger.log('PUBLISHED ARTICLE ENHANCEMENT FINISHED');
      Logger.log('Results: total=' + results.length + ', applied=' + applied +
        ', skipped=' + skipped + ', errors=' + errors);
      Logger.log('Backup retained in GitHub: content/enhancement/jobs/' + batchId + '.input.json');
      P.setProperty('PUBLISHED_ENHANCEMENT_LAST_DONE_BATCH_ID', batchId);
      P.deleteProperty('PUBLISHED_ENHANCEMENT_BATCH_ID');
      P.deleteProperty('PUBLISHED_ENHANCEMENT_APPLY_INDEX');
      ScriptApp.getProjectTriggers().forEach(function (trigger) {
        if (trigger.getHandlerFunction() === 'applyPublishedArticleEnhancement') {
          ScriptApp.deleteTrigger(trigger);
        }
      });
    }
    return { checked: end, total: results.length, applied: applied, skipped: skipped, errors: errors };
  } finally {
    lock.releaseLock();
  }
}

/**
 * Roll back the last enhancement batch using its original HTML backup.
 * It only restores posts that still contain this enhancement marker.
 */
function rollbackLastPublishedArticleEnhancement() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Enhancement rollback skipped: another execution holds the script lock.');
    return;
  }
  try {
    var batchId = String(
      P.getProperty('PUBLISHED_ENHANCEMENT_BATCH_ID') ||
      P.getProperty('PUBLISHED_ENHANCEMENT_LAST_DONE_BATCH_ID') || ''
    ).trim();
    if (!batchId) throw new Error('No enhancement batch is available for rollback.');

    var inputPath = 'content/enhancement/jobs/' + batchId + '.input.json';
    var outputPath = 'content/enhancement/jobs/' + batchId + '.output.json';
    var input = enhancementGitHubGetJson_(inputPath);
    var output = enhancementGitHubGetJson_(outputPath);
    var originals = {};
    (input.posts || []).forEach(function (post) {
      originals[String(post.id)] = String(post.content || '');
    });
    var resultById = {};
    (output.results || []).forEach(function (item) {
      resultById[String(item.post_id)] = item;
    });
    var live = listBlogPostsByStatus_('LIVE');
    var restored = 0;
    var skipped = 0;
    var errors = 0;
    live.forEach(function (post) {
      var postId = String(post.id);
      var originalHtml = originals[postId];
      var result = resultById[postId] || {};
      var currentHtml = String(post.content || '');
      if (!originalHtml || result.status !== 'enhanced' ||
          currentHtml.indexOf('<!-- honest-trove-enhancement:v1 -->') === -1) return;
      // Do not roll back an article that someone edited after the enhancement.
      if (!result.enhanced_sha256 || enhancementSha256_(currentHtml) !== String(result.enhanced_sha256)) {
        skipped++;
        Logger.log('ROLLBACK SKIPPED: article changed after enhancement | ' + post.title);
        return;
      }
      try {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + postId, {
          content: sanitizePostHtml_(originalHtml)
        });
        restored++;
        Logger.log('RESTORED ORIGINAL ARTICLE: ' + post.title);
        Utilities.sleep(350);
      } catch (err) {
        errors++;
        Logger.log('ROLLBACK FAILED: ' + post.title + ' | ' + String(err).slice(0, 250));
      }
    });
    Logger.log('ENHANCEMENT ROLLBACK FINISHED: restored=' + restored +
      ', skipped=' + skipped + ', errors=' + errors + ', batch=' + batchId);
    P.setProperty('PUBLISHED_ENHANCEMENT_LAST_ROLLBACK_BATCH_ID', batchId);
    return { restored: restored, skipped: skipped, errors: errors, batchId: batchId };
  } finally {
    lock.releaseLock();
  }
}

/** Full status report. */
function status() {
  removeLegacyPaidLookupToggle_();
  var pub = getPublished_();
  Logger.log('=== AutoBlog status ===');
  Logger.log('Published total : ' + pub.length);
  Logger.log('Published today : ' + countPublishedToday_() + ' / ' + cfg('MAX_PER_DAY'));
  Logger.log('Failures        : ' + (P.getProperty('FAIL_COUNT') || '0'));
  Logger.log('Breaker         : ' + (breakerOpen_() ? 'OPEN (paused)' : 'closed'));
  Logger.log('Posting hours   : ' + cfg('POST_HOURS') + ' ' + cfg('TZ'));
  Logger.log('Automation      : ' + (String(cfg('AUTOMATION_ENABLED', 'false')).toLowerCase() === 'true' ? 'ENABLED' : 'DISABLED'));
  Logger.log('Product lookup  : SerpApi primary + guarded Apify fallback; Apify bulk stock audit');
  var triggers = ScriptApp.getProjectTriggers();
  Logger.log('Triggers        : ' + triggers.length);
  triggers.forEach(function (trigger) {
    Logger.log('  Trigger       : ' + trigger.getHandlerFunction() + ' | ' + trigger.getEventType());
  });
  try {
    var index = fetchJson_(cfg('RAW_BASE') + '/' + cfg('QUEUE_DIR') + '/index.json');
    var allPosts = index.posts || [];
    Logger.log('Manual published today: ' + countPublishedManualToday_(allPosts) + ' / ' + cfg('MANUAL_PER_DAY', '4'));
    var approvedPendingPosts = allPosts.filter(function (p) {
      return p && p.slug && Number(p.layout_version || 0) >= 4 &&
        p.review_required !== true && productLinksReady_(p) && !isPublished_(p.slug);
    });
    var pending = approvedPendingPosts.length;
    var pendingManual = approvedPendingPosts.filter(isManualArticle_).length;
    var pendingRegular = pending - pendingManual;
    Logger.log('Approved queue: total=' + pending + ', manual=' + pendingManual + ', regular=' + pendingRegular);
    var needsReview = allPosts.filter(function (p) {
      return p && p.slug && p.review_required === true && !isPublished_(p.slug);
    }).length;
    var legacy = allPosts.filter(function (p) {
      return p && Number(p.layout_version || 0) < 4 && !isPublished_(p.slug);
    }).length;
    Logger.log('Queue total     : ' + (index.count || 0));
    Logger.log('Queue pending v4: ' + pending);
    Logger.log('Legacy skipped  : ' + legacy);
    var days = Math.floor(pending / Math.max(1, Number(cfg('MAX_PER_DAY'))));
    Logger.log('Days of content : ~' + days);
  } catch (e) { Logger.log('Queue           : unreachable (' + e + ')'); }
  pub.slice(-5).forEach(function (p) { Logger.log('  last: ' + p.ts + ' | ' + p.title); });
}

/** One-off weekly email so you know it is alive (optional). */
function weeklyDigest() {
  var pub = getPublished_();
  var weekAgo = new Date().getTime() - 7 * 86400 * 1000;
  var recent = pub.filter(function (p) { return new Date(p.ts.replace(' ', 'T')).getTime() >= weekAgo; });
  var body = 'Published in the last 7 days: ' + recent.length + '\nTotal published: ' + pub.length + '\n\n';
  recent.forEach(function (p) { body += '- ' + p.ts + '  ' + p.title + '\n  ' + (p.url || '') + '\n'; });
  notify_('weekly digest', body);
}

/** Install the optional weekly digest trigger (Sunday 20:00). */
function installDigestTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'weeklyDigest') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('weeklyDigest').timeBased().onWeekDay(ScriptApp.WeekDay.SUNDAY).atHour(20).create();
  Logger.log('Weekly digest trigger installed.');
}



/**
 * Owner-only Amazon Creators API credential setup page.
 * Deploy the web app as Execute as Me / Only myself.
 * Credentials are validated before they are retained and are never logged.
 */
function amazonCredentialsSetupPage_() {
  var html = `<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Honest Trove - Amazon API Setup</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f6f8;padding:24px;color:#222}
main{max-width:520px;margin:30px auto;background:white;padding:25px;border-radius:12px}
input{box-sizing:border-box;width:100%;padding:13px;margin:9px 0 16px;border:1px solid #bbb;border-radius:7px;direction:ltr}
button{background:#246b39;color:white;border:0;padding:13px 20px;border-radius:7px;cursor:pointer}
button:disabled{opacity:.6}
#result{white-space:pre-wrap;line-height:1.7;margin-top:16px}
</style>
</head>
<body>
<main>
<h2>إعداد Amazon Creators API</h2>
<p>أدخل بيانات الاعتماد هنا. لن تظهر قيمها في سجل التنفيذ.</p>
<label>Client ID</label>
<input id="clientId" type="password" autocomplete="off" spellcheck="false">
<label>Client Secret</label>
<input id="clientSecret" type="password" autocomplete="off" spellcheck="false">
<button id="save" onclick="saveCredentials()">تحقق واحفظ</button>
<div id="result" role="status"></div>
</main>
<script>
function saveCredentials(){
  var id=document.getElementById('clientId').value;
  var secret=document.getElementById('clientSecret').value;
  var button=document.getElementById('save');
  var result=document.getElementById('result');
  if(!id.trim() || !secret.trim()){
    result.textContent='أدخل القيمتين أولاً.';
    return;
  }
  button.disabled=true;
  result.textContent='جارٍ التحقق من بيانات Amazon...';
  google.script.run
    .withSuccessHandler(function(r){
      result.textContent=r.message||'انتهى الاختبار.';
      result.style.color=r.ok?'#176b35':'#a12622';
      if(r.ok){
        document.getElementById('clientId').value='';
        document.getElementById('clientSecret').value='';
      }
      button.disabled=false;
    })
    .withFailureHandler(function(e){
      result.textContent='تعذر الحفظ: '+(e&&e.message?e.message:'خطأ غير معروف');
      result.style.color='#a12622';
      button.disabled=false;
    })
    .saveAmazonCreatorsCredentials(id,secret);
}
</script>
</body>
</html>`;
  return HtmlService.createHtmlOutput(html).setTitle('Honest Trove Amazon API Setup');
}

/** Validate Amazon credentials and store them without logging either secret. */
function saveAmazonCreatorsCredentials(clientIdInput, clientSecretInput) {
  var id = String(clientIdInput || '').trim();
  var secret = String(clientSecretInput || '').trim();
  if (!id || !secret) return {ok:false, message:'بيانات الاعتماد غير مكتملة.'};

  var props = PropertiesService.getScriptProperties();
  var oldId = props.getProperty('AMAZON_CREATORS_CLIENT_ID');
  var oldSecret = props.getProperty('AMAZON_CREATORS_CLIENT_SECRET');

  props.setProperties({
    AMAZON_CREATORS_CLIENT_ID: id,
    AMAZON_CREATORS_CLIENT_SECRET: secret
  }, false);
  CacheService.getScriptCache().remove('AMAZON_CREATORS_ACCESS_TOKEN');

  try {
    amazonCreatorsToken_();
    Logger.log('Amazon Creators API credentials validated and saved. Values were not logged.');
    return {ok:true, message:'تم التحقق من بيانات Amazon وحفظ الخاصيتين بنجاح.'};
  } catch (err) {
    if (oldId === null) props.deleteProperty('AMAZON_CREATORS_CLIENT_ID');
    else props.setProperty('AMAZON_CREATORS_CLIENT_ID', oldId);

    if (oldSecret === null) props.deleteProperty('AMAZON_CREATORS_CLIENT_SECRET');
    else props.setProperty('AMAZON_CREATORS_CLIENT_SECRET', oldSecret);

    CacheService.getScriptCache().remove('AMAZON_CREATORS_ACCESS_TOKEN');
    return {
      ok:false,
      message:'لم يتم اعتماد بيانات الاعتماد. ' +
        String(err && err.message || err).slice(0, 400)
    };
  }
}

/**
 * Temporary owner-only GitHub PAT setup page.
 * Deploy as Web App: Execute as Me; access Only myself. Remove after setup.
 */
function doGet(e) {
  if (e && e.parameter && e.parameter.page === 'amazon') {
    return amazonCredentialsSetupPage_();
  }
  var html = `<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Honest Trove - GitHub setup</title>
  <style>
    body{font-family:Arial,sans-serif;background:#f5f6f8;margin:0;padding:28px;color:#20242a}
    main{max-width:540px;margin:30px auto;background:#fff;padding:26px;border-radius:12px;box-shadow:0 3px 18px #00000012}
    input{box-sizing:border-box;width:100%;padding:13px;border:1px solid #bbb;border-radius:7px;font-size:15px;direction:ltr}
    button{margin-top:14px;padding:12px 18px;border:0;border-radius:7px;background:#245f37;color:white;font-size:15px;cursor:pointer}
    button:disabled{opacity:.6;cursor:wait}
    #result{margin-top:18px;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.7}
    .note{font-size:13px;color:#555;line-height:1.7}
  </style>
</head>
<body>
  <main>
    <h2>إعداد توكن GitHub لموقع Honest Trove</h2>
    <p>الصق Fine-grained PAT الجديد، ثم اضغط تحقق واحفظ.</p>
    <input id="pat" type="password" autocomplete="off" spellcheck="false" placeholder="github_pat_...">
    <button id="save" onclick="submitPAT()">تحقق واحفظ</button>
    <div id="result" role="status"></div>
    <p class="note">لا تشارك رابط هذه الصفحة. انشرها بصلاحية Only myself فقط، واحذف النشر بعد نجاح الحفظ.</p>
  </main>
  <script>
    function submitPAT(){
      var input=document.getElementById('pat');
      var button=document.getElementById('save');
      var result=document.getElementById('result');
      var value=input.value;
      if(!value.trim()){result.textContent='من فضلك الصق التوكن أولاً.';return;}
      button.disabled=true;
      result.textContent='جارٍ التحقق من GitHub...';
      google.script.run
        .withSuccessHandler(function(r){
          result.textContent=r.message||'انتهى الاختبار.';
          result.style.color=r.ok?'#176b35':'#a12622';
          if(r.ok) input.value='';
          button.disabled=false;
        })
        .withFailureHandler(function(e){
          result.textContent='تعذر إكمال الاختبار: '+(e&&e.message?e.message:'Unknown error');
          result.style.color='#a12622';
          button.disabled=false;
        })
        .verifyAndSaveGitHubPAT(value);
    }
  </script>
</body>
</html>`;
  return HtmlService.createHtmlOutput(html).setTitle('Honest Trove GitHub setup');
}

/** Verify the submitted PAT before saving it. Never log or return the secret. */
function verifyAndSaveGitHubPAT(input) {
  var token = String(input || '').trim();
  var length = token.length;
  var fingerprint = githubPATFingerprint_(token);

  function fail(message, status) {
    return {
      ok: false,
      message: message + '\nLength: ' + length + '\nSHA-256: ' + fingerprint +
        (status ? '\nGitHub HTTP: ' + status : '')
    };
  }

  if (!token || !/^(github_pat_|ghp_)/.test(token)) {
    return fail('صيغة التوكن غير صحيحة. لم يتم حفظ أي تغيير.');
  }

  var headers = {
    Authorization: 'Bearer ' + token,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28'
  };

  var userResponse = UrlFetchApp.fetch('https://api.github.com/user', {
    method: 'get', headers: headers, muteHttpExceptions: true
  });
  var userCode = userResponse.getResponseCode();
  if (userCode !== 200) {
    return fail('GitHub لم يقبل التوكن. لم يتم حفظه. قارن البصمة مع اختبار PowerShell.', userCode);
  }

  var user = JSON.parse(userResponse.getContentText() || '{}');
  var login = String(user.login || '');
  if (login.toLowerCase() !== 'thrustcart-web') {
    return fail('التوكن صالح لكنه تابع لحساب مختلف: ' + login + '. لم يتم حفظه.');
  }

  var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
  var repoResponse = UrlFetchApp.fetch('https://api.github.com/repos/' + repo, {
    method: 'get', headers: headers, muteHttpExceptions: true
  });
  if (repoResponse.getResponseCode() !== 200) {
    return fail('تمت المصادقة، لكن التوكن لا يستطيع الوصول إلى المستودع ' + repo + '. لم يتم حفظه.', repoResponse.getResponseCode());
  }

  var contentsResponse = UrlFetchApp.fetch(
    'https://api.github.com/repos/' + repo + '/contents/README_AR.md?ref=main',
    { method: 'get', headers: headers, muteHttpExceptions: true }
  );
  if (contentsResponse.getResponseCode() !== 200) {
    return fail('اختبار قراءة Contents لم ينجح. راجع صلاحية Contents: Read and write.', contentsResponse.getResponseCode());
  }

  var workflowResponse = UrlFetchApp.fetch(
    'https://api.github.com/repos/' + repo + '/actions/workflows/enhance-published-articles.yml',
    { method: 'get', headers: headers, muteHttpExceptions: true }
  );
  if (workflowResponse.getResponseCode() !== 200) {
    return fail('اختبار قراءة GitHub Actions لم ينجح. راجع صلاحية Actions: Read and write.', workflowResponse.getResponseCode());
  }

  P.setProperty(GITHUB_PAT_PROPERTY_, token);
  var saved = String(P.getProperty(GITHUB_PAT_PROPERTY_) || '').trim();
  if (saved !== token) {
    return fail('GitHub قبل التوكن، لكن التحقق من حفظه في Script Properties فشل.');
  }

  Logger.log('GITHUB_PAT verified and saved.');
  Logger.log('GitHub account: ' + login);
  Logger.log('Repository checks passed: ' + repo);
  Logger.log('Token length: ' + saved.length);

  return {
    ok: true,
    message: 'تم التحقق والحفظ بنجاح.\nالحساب: ' + login +
      '\nالمستودع: ' + repo +
      '\nاختبار Contents: PASS\nاختبار Actions: PASS\nتم الحفظ في GITHUB_PAT.'
  };
}



/* -------------------------------------------------------------------------
 * CC0 article images — StockCake verified direct-image integration.
 *
 * New and existing posts use direct StockCake preview URLs from its CC0 catalog.
 * No image is downloaded, re-uploaded, linked, or attributed.
 * ------------------------------------------------------------------------- */

function imageHtmlEscape_(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function imageMetaText_(value) {
  var text = String(value || '');
  text = text.replace(/<[^>]*>/g, ' ');
  text = text.replace(/&amp;/gi, '&').replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'").replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>').replace(/&#(d+);/g, function (full, n) {
      return String.fromCharCode(Number(n));
    });
  return text.replace(/\s+/g, ' ').trim();
}

function imageLicenseAllowed_(licenseName) {
  var value = String(licenseName || '').replace(/\s+/g, ' ').trim();
  if (!value || /\b(?:NC|NON.?COMMERCIAL|ND|NO.?DERIVATIVES)\b/i.test(value)) return false;
  return /^(?:CC0(?:\s|$)|Public\s+domain(?:\s|$)|Public\s+domain\s+mark(?:\s|$)|PDM(?:\s|$)|PD-[A-Z0-9-]+$)/i.test(value);
}

function imageQueryFromTitle_(title) {
  var value = String(title || '')
    .replace(/\bB0[A-Z0-9]{8}\b/gi, ' ')
    .replace(/\b(?:review|reviews|guide|buying|buyer|best|vs|comparison|worth|202[0-9])\b/gi, ' ')
    .replace(/[^A-Za-z0-9\s-]/g, ' ')
    .replace(/\s+/g, ' ').trim();
  var stop = {
    the: true, for: true, with: true, and: true, from: true, this: true,
    that: true, what: true, which: true, your: true, its: true, how: true,
    explained: true, honest: true, trove: true, product: true
  };
  var words = value.split(' ').filter(function (word) {
    return word && !stop[word.toLowerCase()] && word.length > 2;
  });
  return words.slice(0, 5).join(' ') || 'home lifestyle product';
}

function findLicensedCommonsImage_(title) {
  var query = imageQueryFromTitle_(title);
  var params = {
    action: 'query',
    generator: 'search',
    gsrsearch: query,
    gsrnamespace: '6',
    gsrlimit: '12',
    prop: 'imageinfo',
    iiprop: 'url|size|mime|extmetadata',
    iiurlwidth: '1200',
    format: 'json'
  };
  var queryParts = [];
  Object.keys(params).forEach(function (key) {
    queryParts.push(encodeURIComponent(key) + '=' + encodeURIComponent(params[key]));
  });
  var url = 'https://commons.wikimedia.org/w/api.php?' + queryParts.join('&');
  var response = UrlFetchApp.fetch(url, {
    method: 'get',
    headers: { 'User-Agent': 'HonestTrove/1.0 (https://www.honesttrove.com; licensed article imagery)' },
    muteHttpExceptions: true
  });
  if (response.getResponseCode() !== 200) {
    Logger.log('WIKIMEDIA IMAGE SEARCH FAILED: HTTP ' + response.getResponseCode() + ' | ' + query);
    return null;
  }

  var data = JSON.parse(response.getContentText() || '{}');
  var pages = data.query && data.query.pages ? data.query.pages : {};
  var pageList = Array.isArray(pages) ? pages : Object.keys(pages).map(function (key) { return pages[key]; });
  for (var i = 0; i < pageList.length; i++) {
    var page = pageList[i] || {};
    var info = (page.imageinfo || [])[0] || {};
    var mime = String(info.mime || '').toLowerCase();
    if (['image/jpeg', 'image/png', 'image/webp'].indexOf(mime) === -1) continue;
    if (Math.min(Number(info.width || 0), Number(info.height || 0)) < 400) continue;

    var meta = info.extmetadata || {};
    var license = imageMetaText_((meta.LicenseShortName || {}).value || '');
    var licenseUrl = imageMetaText_((meta.LicenseUrl || {}).value || '');
    if (!imageLicenseAllowed_(license)) continue;

    var imageUrl = String(info.thumburl || info.url || '');
    var pageUrl = String(info.descriptionurl || '');
    if (imageUrl.indexOf('https://upload.wikimedia.org/') !== 0 ||
        pageUrl.indexOf('https://commons.wikimedia.org/wiki/') !== 0) continue;

    return {
      image_url: imageUrl,
      page_url: pageUrl,
      license: license,
      license_url: licenseUrl,
      artist: imageMetaText_((meta.Artist || {}).value || (meta.Credit || {}).value || 'Unknown author'),
      description: imageMetaText_((meta.ImageDescription || {}).value || page.title || query),
      width: Number(info.width || 1200),
      height: Number(info.height || 800)
    };
  }
  return null;
}

function originalSvgHeroForTitle_(title) {
  var safeTitle = imageHtmlEscape_(title || 'Honest Trove Buying Guide');
  var plain = String(title || 'Honest Trove Buying Guide').replace(/[^A-Za-z0-9 ]/g, ' ').replace(/\s+/g, ' ').trim();
  var display = imageHtmlEscape_(plain.length > 54 ? plain.slice(0, 51) + '...' : plain);
  return '<figure class="hero hero-svg" data-image-rights="Original Honest Trove artwork" data-image-license="Original artwork">' +
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" width="1200" height="630" role="img" aria-label="' + safeTitle + '">' +
    '<defs><linearGradient id="ht-image-gradient" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#123b34"/><stop offset="100%" stop-color="#5b8d63"/></linearGradient></defs>' +
    '<rect width="1200" height="630" fill="url(#ht-image-gradient)"/>' +
    '<circle cx="1040" cy="110" r="180" fill="#ffffff" opacity=".07"/><circle cx="170" cy="510" r="220" fill="#ffffff" opacity=".06"/>' +
    '<text x="600" y="300" text-anchor="middle" font-family="Georgia,serif" font-size="48" font-weight="700" fill="#ffffff">' + display + '</text>' +
    '<text x="600" y="390" text-anchor="middle" font-family="Arial,sans-serif" font-size="23" letter-spacing="5" fill="#e8f2e8">HONEST TROVE BUYING GUIDE</text></svg></figure>';
}

function licensedCommonsHeroForTitle_(title) {
  var image = null;
  try {
    image = findLicensedCommonsImage_(title);
  } catch (err) {
    Logger.log('WIKIMEDIA IMAGE LOOKUP ERROR: ' + String(err).slice(0, 220));
  }
  if (!image) {
    Logger.log('No CC0/Public Domain Commons file; using original SVG | ' + title);
    return originalSvgHeroForTitle_(title);
  }

  var alt = imageHtmlEscape_(String(image.description || title).slice(0, 220));
  // Direct remote image URL: no download, upload, caption, source link, or attribution.
  return '<figure class="hero hero-licensed" data-image-rights="Wikimedia Commons" data-image-license="' +
    imageHtmlEscape_(image.license) + '"><img src="' + imageHtmlEscape_(image.image_url) + '" alt="' + alt +
    '" loading="lazy" width="' + Number(image.width || 1200) + '" height="' + Number(image.height || 800) +
    '" style="max-width:100%;height:auto;border-radius:14px;"/></figure>';
}

function hasLicensedHeroImage_(content) {
  var html = String(content || '');
  var figures = html.match(/<figure\b([^>]*)>[\s\S]*?<\/figure\s*>/gi) || [];
  for (var i = 0; i < figures.length; i++) {
    var figure = figures[i];
    var attrsMatch = /^<figure\b([^>]*)>/i.exec(figure);
    var attrs = attrsMatch ? attrsMatch[1] : '';
    if (!/\bclass\s*=\s*["'][^"']*\bhero(?:\s|["'])/i.test(attrs)) continue;
    var licenseMatch = /\bdata-image-license\s*=\s*["']([^"']*)["']/i.exec(attrs);
    var rightsMatch = /\bdata-image-rights\s*=\s*["']([^"']*)["']/i.exec(attrs);
    var license = String(licenseMatch ? licenseMatch[1] : '').trim();
    var rights = String(rightsMatch ? rightsMatch[1] : '').trim();
    if (/<a\b|data-image-attribution|img-credit/i.test(figure)) continue;
    if (rights === 'StockCake CC0' && license === 'CC0-1.0' &&
        /<img\b[^>]*src=["']https:\/\/images\.stockcake\.com\//i.test(figure)) return true;
  }
  return false;
}

function removeLegacyHeroFigures_(content) {
  return String(content || '').replace(/<figure\b([^>]*)>[\s\S]*?<\/figure\s*>/gi,
    function (full, attrs) {
      var classMatch = /\bclass\s*=\s*["']([^"']*)["']/i.exec(attrs || '');
      var classes = String(classMatch ? classMatch[1] : '').split(/\s+/);
      if (classes.indexOf('hero') !== -1 ||
          /\bdata-image-rights\s*=|\bdata-image-license\s*=/i.test(attrs || '')) return '';
      return full;
    });
}

function insertLicensedHeroAfterIntro_(content, hero) {
  var html = String(content || '');
  var paragraphEnds = [];
  var re = /<\/p\s*>/ig;
  var match;
  while ((match = re.exec(html)) !== null) paragraphEnds.push(match.index + match[0].length);
  var insertAt = 0;
  if (paragraphEnds.length >= 3) {
    insertAt = paragraphEnds[2];
  } else if (paragraphEnds.length) {
    insertAt = paragraphEnds[paragraphEnds.length - 1];
  } else {
    var heading = /<h[1-6]\b/i.exec(html);
    insertAt = heading ? heading.index : html.length;
  }
  return html.slice(0, insertAt) + '\n' + hero + '\n' + html.slice(insertAt);
}

function imageUpdateOriginalLinks_(html) {
  var links = [];
  String(html || '').replace(/<a\b([^>]*)>/ig, function (full, attrs) {
    if (/\bdata-image-attribution\s*=\s*["']1["']/i.test(attrs)) return full;
    var match = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs || '');
    if (match) links.push(match[1] || match[2] || match[3] || '');
    return full;
  });
  return links;
}

function imageUpdatePreservesOriginalLinks_(before, after) {
  var first = imageUpdateOriginalLinks_(before);
  var second = imageUpdateOriginalLinks_(after);
  if (first.length !== second.length) return false;
  for (var i = 0; i < first.length; i++) if (first[i] !== second[i]) return false;
  return true;
}

/**
 * START: export all LIVE posts and begin the rights-checked image pass.
 * Copy this updated Code.gs into Apps Script, then run this function once.
 */
function startPublishedArticleImageUpdate() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('Image update start skipped: another execution is running.');
  try {
    if (P.getProperty('PUBLISHED_IMAGE_UPDATE_IDS')) {
      throw new Error('A published-image update is already active. Run publishedArticleImageUpdateStatus() first.');
    }
    var posts = listBlogPostsByStatus_('LIVE').concat(listBlogPostsByStatus_('SCHEDULED')).concat(listBlogPostsByStatus_('DRAFT'));
    var ids = posts.filter(function (post) {
      return post && post.id && post.content;
    }).map(function (post) { return String(post.id); });
    if (!ids.length) {
      Logger.log('No LIVE Blogger posts found for the image update.');
      return { total: 0, applied: 0, skipped: 0, errors: 0 };
    }
    P.setProperty('PUBLISHED_IMAGE_UPDATE_IDS', JSON.stringify(ids));
    P.setProperty('PUBLISHED_IMAGE_UPDATE_INDEX', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_APPLIED', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_SKIPPED', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_ERRORS', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_STARTED', new Date().toISOString());
    Logger.log('ARTICLE IMAGE UPDATE STARTED: LIVE + SCHEDULED + DRAFT posts=' + ids.length);
  } finally {
    lock.releaseLock();
  }
  return applyPublishedArticleImageUpdate();
}

/**
 * APPLY: add a licensed Commons image (or original SVG) to up to four LIVE
 * posts per execution. Continuation triggers finish the full published archive.
 */
function applyPublishedArticleImageUpdate() {
  if (String(P.getProperty('CONTENT_WRITES_PAUSED') || 'false').toLowerCase() === 'true') {
    Logger.log('Published-image update is paused: CONTENT_WRITES_PAUSED is true.');
    return;
  }
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Image update batch skipped: another execution holds the script lock.');
    return;
  }
  try {
    var rawIds = String(P.getProperty('PUBLISHED_IMAGE_UPDATE_IDS') || '');
    if (!rawIds) {
      Logger.log('No active published-image update batch.');
      return;
    }
    var ids = JSON.parse(rawIds);
    var posts = listBlogPostsByStatus_('LIVE').concat(listBlogPostsByStatus_('SCHEDULED')).concat(listBlogPostsByStatus_('DRAFT'));
    var byId = {};
    posts.forEach(function (post) { byId[String(post.id)] = post; });

    var start = Math.max(0, Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_INDEX') || 0));
    var end = Math.min(ids.length, start + 4);
    var applied = Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_APPLIED') || 0);
    var skipped = Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_SKIPPED') || 0);
    var errors = Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_ERRORS') || 0);

    for (var i = start; i < end; i++) {
      var post = byId[String(ids[i])];
      if (!post) {
        skipped++;
        Logger.log('IMAGE UPDATE SKIPPED: post is no longer LIVE | postId=' + ids[i]);
        continue;
      }
      var original = String(post.content || '');
      if (hasLicensedHeroImage_(original)) {
        skipped++;
        Logger.log('NO-ATTRIBUTION HERO ALREADY PRESENT: ' + post.title);
        continue;
      }
      try {
        var cleaned = removeLegacyHeroFigures_(original);
        var hero = stockCakeHeroForTitle_(post.title);
        var revised = insertLicensedHeroAfterIntro_(cleaned, hero);
        if (revised === original || !imageUpdatePreservesOriginalLinks_(original, revised)) {
          throw new Error('Image insertion changed existing links or produced no content change.');
        }
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          content: revised
        });
        applied++;
        Logger.log('STOCKCAKE CC0 HERO ADDED: ' + post.title +
          ' | image=' + ((hero.match(/data-stockcake-id="([^"]+)"/i) || [,''])[1]));
        Utilities.sleep(350);
      } catch (err) {
        errors++;
        Logger.log('LICENSED IMAGE UPDATE FAILED: ' + post.title + ' | ' + String(err).slice(0, 280));
      }
    }

    P.setProperty('PUBLISHED_IMAGE_UPDATE_INDEX', String(end));
    P.setProperty('PUBLISHED_IMAGE_UPDATE_APPLIED', String(applied));
    P.setProperty('PUBLISHED_IMAGE_UPDATE_SKIPPED', String(skipped));
    P.setProperty('PUBLISHED_IMAGE_UPDATE_ERRORS', String(errors));

    if (end < ids.length) {
      ScriptApp.getProjectTriggers().forEach(function (trigger) {
        if (trigger.getHandlerFunction() === 'applyPublishedArticleImageUpdate') ScriptApp.deleteTrigger(trigger);
      });
      ScriptApp.newTrigger('applyPublishedArticleImageUpdate').timeBased().after(60 * 1000).create();
      Logger.log('IMAGE UPDATE PROGRESS: ' + end + '/' + ids.length + '; next batch is scheduled automatically.');
    } else {
      Logger.log('PUBLISHED IMAGE UPDATE FINISHED: total=' + ids.length +
        ', added=' + applied + ', already licensed/skipped=' + skipped + ', errors=' + errors);
      P.setProperty('PUBLISHED_IMAGE_UPDATE_LAST_DONE', new Date().toISOString());
      P.deleteProperty('PUBLISHED_IMAGE_UPDATE_IDS');
      P.deleteProperty('PUBLISHED_IMAGE_UPDATE_INDEX');
      P.deleteProperty('PUBLISHED_IMAGE_UPDATE_APPLIED');
      P.deleteProperty('PUBLISHED_IMAGE_UPDATE_SKIPPED');
      P.deleteProperty('PUBLISHED_IMAGE_UPDATE_ERRORS');
      P.deleteProperty('PUBLISHED_IMAGE_UPDATE_STARTED');
      ScriptApp.getProjectTriggers().forEach(function (trigger) {
        if (trigger.getHandlerFunction() === 'applyPublishedArticleImageUpdate') ScriptApp.deleteTrigger(trigger);
      });
    }
    return { checked: end, total: ids.length, applied: applied, skipped: skipped, errors: errors };
  } finally {
    lock.releaseLock();
  }
}

/**
 * Reset the paused image pass to index 0 and restart it with StockCake CC0.
 * Existing post IDs are retained so the four earlier SVG replacements are retried.
 */
function restartPublishedArticleImageUpdateWithStockCake() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('StockCake image restart skipped: another execution is running.');
  try {
    var rawIds = String(P.getProperty('PUBLISHED_IMAGE_UPDATE_IDS') || '');
    var ids = [];
    if (rawIds) {
      ids = JSON.parse(rawIds);
    } else {
      var posts = listBlogPostsByStatus_('LIVE')
        .concat(listBlogPostsByStatus_('SCHEDULED'))
        .concat(listBlogPostsByStatus_('DRAFT'));
      ids = posts.filter(function(post) {
        return post && post.id && post.content;
      }).map(function(post) { return String(post.id); });
      P.setProperty('PUBLISHED_IMAGE_UPDATE_IDS', JSON.stringify(ids));
    }
    if (!ids.length) throw new Error('No Blogger posts found for the StockCake image update.');

    P.setProperty('PUBLISHED_IMAGE_UPDATE_INDEX', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_APPLIED', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_SKIPPED', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_ERRORS', '0');
    P.setProperty('PUBLISHED_IMAGE_UPDATE_STARTED', new Date().toISOString());
    ScriptApp.getProjectTriggers().forEach(function(trigger) {
      if (trigger.getHandlerFunction() === 'applyPublishedArticleImageUpdate') {
        ScriptApp.deleteTrigger(trigger);
      }
    });
    Logger.log('STOCKCAKE IMAGE UPDATE RESET: ' + ids.length + ' posts; first batch starts now.');
  } finally {
    lock.releaseLock();
  }
  return applyPublishedArticleImageUpdate();
}

function publishedArticleImageUpdateStatus() {
  var result = {
    active: !!P.getProperty('PUBLISHED_IMAGE_UPDATE_IDS'),
    total: 0,
    checked: Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_INDEX') || 0),
    applied: Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_APPLIED') || 0),
    skipped: Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_SKIPPED') || 0),
    errors: Number(P.getProperty('PUBLISHED_IMAGE_UPDATE_ERRORS') || 0),
    started: String(P.getProperty('PUBLISHED_IMAGE_UPDATE_STARTED') || ''),
    lastDone: String(P.getProperty('PUBLISHED_IMAGE_UPDATE_LAST_DONE') || '')
  };
  try {
    var ids = JSON.parse(String(P.getProperty('PUBLISHED_IMAGE_UPDATE_IDS') || '[]'));
    result.total = ids.length;
  } catch (err) {}
  Logger.log('Published image update: ' + JSON.stringify(result));
  return result;
}


function extractRendererAmazonCtas_(html) {
  var anchors = [];
  String(html || '').replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, function (full, attrs) {
    var classes = /\bclass\s*=\s*["']([^"']*)["']/i.exec(attrs || '');
    var owner = /\bdata-owner\s*=\s*["']renderer["']/i.test(attrs || '');
    var hm = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs || '');
    var href = hm ? String(hm[1] || hm[2] || hm[3] || '').replace(/&amp;/gi, '&') : '';
    var valid = /^https:\/\/(?:www\.)?amazon\.com\/dp\/[A-Z0-9]{10}(?:[?#]|$)/i.test(href) &&
      /[?&]tag=hotr0e-20(?:&|$)/i.test(href);
    if (classes && classes[1].split(/\s+/).indexOf('amazon-cta') !== -1 && owner && valid) anchors.push(full);
    return full;
  });
  return anchors;
}
function preserveSearchConsoleAmazonCtas_(newHtml, oldHtml) {
  var anchors = extractRendererAmazonCtas_(oldHtml), value = String(newHtml || '');
  if (!anchors.length) return value;
  if (/\bclass=["'][^"']*\bamazon-cta\b/i.test(value)) throw new Error('Replacement unexpectedly contains an Amazon CTA.');
  function wrap(a) { return affiliateLinkDisclosureHtml_() + '<div class="amazon-cta-wrap" style="text-align:center;margin:28px 0;">' + a + '</div>'; }
  var positions = [], re = /<h2\b/gi, m;
  while ((m = re.exec(value)) !== null) positions.push(m.index);
  var at = positions.length >= 4 ? positions[3] : (positions.length >= 2 ? positions[1] : -1);
  var first = wrap(anchors[0]);
  if (at >= 0) value = value.slice(0, at) + first + value.slice(at);
  else { var close = value.indexOf('</div>'); value = close >= 0 ? value.slice(0,close)+first+value.slice(close) : first+value; }
  if (anchors.length > 1) { var tail=anchors.slice(1).map(wrap).join(''), last=value.toLowerCase().lastIndexOf('</div>'); value=last>=0?value.slice(0,last)+tail+value.slice(last):value+tail; }
  return value;
}

/**
 * Apply narrowly scoped, Search Console-led editorial refreshes to existing LIVE
 * Blogger posts. The manifest supplies the replacement title/body/labels; the
 * old HTML is backed up to GitHub before any Blogger update is attempted.
 *
 * Run once after deploying this Code.gs revision. Existing post IDs and URLs
 * remain unchanged; only title, content, and labels are patched.
 */
function applySearchConsoleContentRefreshes() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('Search Console refresh skipped: another execution is running.');
  try {
    var manifest = fetchJson_(cfg('RAW_BASE') + '/content/search-console-refreshes.json');
    var refreshes = manifest && manifest.refreshes;
    if (!Array.isArray(refreshes) || !refreshes.length) {
      Logger.log('No Search Console refresh targets are configured.');
      return { total: 0, updated: 0, skipped: 0, errors: 0 };
    }

    var livePosts = listBlogPostsByStatus_('LIVE');
    var updated = 0;
    var skipped = 0;
    var errors = 0;

    refreshes.forEach(function (target) {
      try {
        var matchKey = normalizedArticleTitleKey_(target.match_title || '');
        var matches = livePosts.filter(function (post) {
          return normalizedArticleTitleKey_(post.title || '') === matchKey;
        });
        if (matches.length !== 1) {
          skipped++;
          Logger.log('SEARCH CONSOLE REFRESH SKIPPED: exact LIVE title matched ' + matches.length +
            ' posts | ' + String(target.match_title || ''));
          return;
        }

        var post = matches[0];
        if (String(post.title || '') === String(target.new_title || '') &&
            String(post.content || '').indexOf('TV input lag is the delay') !== -1) {
          skipped++;
          Logger.log('SEARCH CONSOLE REFRESH ALREADY APPLIED: ' + target.new_title);
          return;
        }

        var metaPath = cfg('RAW_BASE') + '/content/queue/' + String(target.slug || '') + '.json';
        var meta = fetchJson_(metaPath);
        if (!meta || String(meta.slug || '') !== String(target.slug || '') ||
            meta.content_type !== 'editorial' || meta.editorial_only !== true ||
            Number(meta.layout_version || 0) < 5 || !Array.isArray(meta.items) || meta.items.length !== 0) {
          throw new Error('Queue metadata is not a product-free editorial refresh for this slug.');
        }

        var html = fetchText_(cfg('RAW_BASE') + '/content/queue/' + String(target.html_file || ''));
        var validationMeta = JSON.parse(JSON.stringify(meta));
        validationMeta.publishable = true;
        validationMeta.review_required = false;
        validationMeta.editorial_review_required = false;
        if (!editorialArticleLayoutReady_(html, validationMeta)) {
          throw new Error('Replacement editorial HTML failed safety/layout validation.');
        }

        var labels = (target.labels || meta.labels || []).filter(Boolean);
        var clusterLabel = String(target.cluster_label || meta.cluster_label || '').trim();
        if (clusterLabel && labels.map(String).map(function (x) { return x.toLowerCase(); }).indexOf(clusterLabel.toLowerCase()) === -1) {
          labels.push(clusterLabel);
        }

        var backupPath = 'content/search-console-backups/' +
          Utilities.formatDate(new Date(), 'UTC', 'yyyyMMdd-HHmmss') + '-' +
          String(post.id) + '.json';
        enhancementGitHubPutJson_(backupPath, {
          post_id: String(post.id),
          old_title: String(post.title || ''),
          old_url: String(post.url || ''),
          old_labels: post.labels || [],
          old_content: String(post.content || ''),
          captured_at: new Date().toISOString(),
          refresh_slug: String(target.slug || ''),
          reason: String(target.reason || 'Search Console intent refresh')
        }, 'backup: preserve original Blogger article before Search Console refresh');

        var revisedHtml = sanitizePostHtml_(html);
        revisedHtml = preserveSearchConsoleAmazonCtas_(revisedHtml, String(post.content || ''));
        if (!enhancementSameAmazonLinks_(String(post.content || ''), revisedHtml)) {
          throw new Error('Search Console refresh would change or remove an existing Amazon link.');
        }
        revisedHtml = ensureAtLeastOneAmazonAffiliateLink_(
          String(target.new_title || meta.title || post.title), revisedHtml, labels
        );
        revisedHtml = ensureAffiliateDisclosures_(revisedHtml);
        var updatedPost = bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          title: String(target.new_title || meta.title || post.title),
          content: revisedHtml,
          labels: labels
        });
        updated++;
        Logger.log('SEARCH CONSOLE ARTICLE REFRESHED: ' + String(post.title) +
          ' -> ' + String(target.new_title || meta.title) +
          ' | preserved URL=' + String(post.url || '') +
          ' | backup=' + backupPath);

        var relatedMeta = JSON.parse(JSON.stringify(meta));
        relatedMeta.cluster_id = String(target.cluster_id || meta.cluster_id || '');
        relatedMeta.cluster_label = clusterLabel;
        relatedMeta.cluster_terms = target.cluster_terms || meta.cluster_terms || [];
        appendRelated_(updatedPost && updatedPost.id ? updatedPost : post, relatedMeta, labels);
        Utilities.sleep(350);
      } catch (targetError) {
        errors++;
        Logger.log('SEARCH CONSOLE REFRESH FAILED: ' + String(target.match_title || '') +
          ' | ' + String(targetError).slice(0, 350));
      }
    });

    P.setProperty('SEARCH_CONSOLE_REFRESH_LAST_DONE', new Date().toISOString());
    P.setProperty('SEARCH_CONSOLE_REFRESH_LAST_RESULT', JSON.stringify({
      total: refreshes.length, updated: updated, skipped: skipped, errors: errors
    }));
    Logger.log('SEARCH CONSOLE REFRESH FINISHED: total=' + refreshes.length +
      ', updated=' + updated + ', skipped=' + skipped + ', errors=' + errors);
    return { total: refreshes.length, updated: updated, skipped: skipped, errors: errors };
  } finally {
    lock.releaseLock();
  }
}


/**
 * Restore direct Amazon product CTAs in existing posts from an audited manifest.
 * Never creates search URLs, never guesses ASINs, and requires fresh explicit
 * Amazon IN_STOCK evidence plus a title/product identity match.
 *
 * Run once after this Code.gs and content/affiliate-repair/live-repair-manifest.json
 * are available on the Apps Script project / GitHub main branch.
 */
function repairMissingAmazonAffiliateLinksFromVerifiedManifest() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    throw new Error('Affiliate repair skipped: another Apps Script execution is running.');
  }

  var summary = {
    blogPostsScanned: 0,
    manifestEntries: 0,
    scanned: 0,
    updated: 0,
    alreadyLinked: 0,
    skippedNoExactArticle: 0,
    skippedIdentityOrStock: 0,
    skippedDuplicateAsin: 0,
    errors: 0
  };

  try {
    var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
    var manifestUrl = 'https://raw.githubusercontent.com/' + repo +
      '/main/content/affiliate-repair/live-repair-manifest.json';
    var response = UrlFetchApp.fetch(manifestUrl, { muteHttpExceptions: true });
    var httpCode = response.getResponseCode();
    if (httpCode < 200 || httpCode >= 300) {
      throw new Error('Could not read verified repair manifest. HTTP ' + httpCode);
    }

    var manifest = JSON.parse(response.getContentText());
    if (!manifest || manifest.version !== 1 || !Array.isArray(manifest.products)) {
      throw new Error('Affiliate repair manifest has an invalid structure.');
    }

    var posts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));

    // Reserve every ASIN already linked anywhere on the blog. A product can
    // only be assigned once by this repair and cannot displace an existing CTA.
    var usedAsins = {};
    posts.forEach(function(post) {
      String(post.content || '').replace(/<a\b([^>]*)>/gi, function(tag, attrs) {
        var asin = amazonLinkAsin_(attrs);
        if (asin) usedAsins[asin] = true;
        return tag;
      });
    });

    summary.blogPostsScanned = posts.length;
    summary.manifestEntries = manifest.products.length;
    var assignedAsins = {};
    manifest.products.forEach(function(product) {
      summary.scanned++;

      var asin = String(product && product.asin || '').trim().toUpperCase();
      var targetKey = normalizedArticleTitleKey_(product && product.post_title || '');
      if (!targetKey || !/^[A-Z0-9]{10}$/.test(asin)) {
        summary.skippedIdentityOrStock++;
        Logger.log('AFFILIATE REPAIR SKIPPED: invalid manifest row for ASIN ' + asin);
        return;
      }

      var matches = posts.filter(function(post) {
        return normalizedArticleTitleKey_(post.title || '') === targetKey;
      });
      // Some Blogger list/log views expose long titles as a prefix. Accept a
      // long, exact normalized title prefix only when it identifies one post.
      if (!matches.length && targetKey.length >= 45) {
        var prefixMatches = posts.filter(function(post) {
          return normalizedArticleTitleKey_(post.title || '').indexOf(targetKey) === 0;
        });
        if (prefixMatches.length === 1) matches = prefixMatches;
      }
      if (!matches.length) {
        summary.skippedNoExactArticle++;
        Logger.log('AFFILIATE REPAIR TARGET NOT FOUND OR AMBIGUOUS: ' + product.post_title);
        return;
      }

      // Prefer the already-published post when a title exists in more than one status.
      var post = matches[0];
      var before = String(post.content || '');
      if (hasHonestTroveAmazonLink_(before)) {
        summary.alreadyLinked++;
        return;
      }

      if (/https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)/i.test(before)) {
        summary.errors++;
        Logger.log('AFFILIATE REPAIR BLOCKED: search URL still exists in ' + post.title);
        return;
      }

      var verifiedTitle = normalizedArticleTitleKey_(product.verified_product_title || '');
      var observedTitle = normalizedArticleTitleKey_(product.observed_amazon_title || '');
      var identityPhrase = normalizedArticleTitleKey_(product.identity_phrase || '');
      var identityOk = false;

      if (String(product.identity_mode || '') === 'exact_title') {
        identityOk = !!verifiedTitle && verifiedTitle === observedTitle;
      } else if (String(product.identity_mode || '') === 'brand_model') {
        identityOk = !!identityPhrase &&
          verifiedTitle.indexOf(identityPhrase) !== -1 &&
          observedTitle.indexOf(identityPhrase) !== -1;
      }

      var item = {
        asin: asin,
        asin_verified: true,
        manual_verified: product.manual_verified === true,
        stock_source: product.stock_source,
        availability_type: product.availability_type,
        stock_checked_at: Number(product.stock_checked_at || 0),
        url: 'https://www.amazon.com/dp/' + asin + '?tag=hotr0e-20'
      };

      var requiredPhrase = normalizedArticleTitleKey_(product.required_phrase || '');
      var searchablePost = normalizedArticleTitleKey_(
        String(post.title || '') + ' ' + before
      );
      var articleMatchesProduct = !!requiredPhrase &&
        searchablePost.indexOf(requiredPhrase) !== -1;

      if (!identityOk || !articleMatchesProduct ||
          !productItemStockReady_(item) ||
          !amazonAffiliateUrlReady_(item.url, item)) {
        summary.skippedIdentityOrStock++;
        Logger.log('AFFILIATE REPAIR SKIPPED: product identity/article/stock check failed | ' +
          post.title + ' | ASIN=' + asin);
        return;
      }

      if (usedAsins[asin] || assignedAsins[asin]) {
        summary.skippedDuplicateAsin++;
        Logger.log('AFFILIATE REPAIR SKIPPED: ASIN already used elsewhere | ' +
          post.title + ' | ASIN=' + asin);
        return;
      }

      var url = item.url;
      var anchor = '<a class="amazon-cta" data-owner="renderer" href="' + url +
        '" rel="nofollow sponsored noopener" target="_blank">View on Amazon</a>';
      var placeholderCount = 0;
      var after = before.replace(
        /<span\b([^>]*)>([\s\S]*?)<\/span\s*>/gi,
        function(full, attrs, inner) {
          if (!/\bclass\s*=\s*["'][^"']*\bamazon-unavailable\b[^"']*["']/i.test(attrs || '')) {
            return full;
          }
          placeholderCount++;
          return anchor;
        }
      );

      if (!placeholderCount) {
        var ctaGroup = '<div class="amazon-cta-group">' +
          '<div class="amazon-cta-wrap" style="text-align:center;margin:28px 0;">' +
          anchor + '</div></div>';
        var finalHeading = /<h2\b[^>]*>\s*(?:Final Thoughts|Final Verdict|Conclusion|The Verdict|Bottom Line)\s*<\/h2\s*>/i;
        if (finalHeading.test(after)) {
          after = after.replace(finalHeading, ctaGroup + '$&');
        } else {
          after += ctaGroup;
        }
      }

      after = ensureAffiliateDisclosures_(after);
      if (!hasHonestTroveAmazonLink_(after) ||
          /https?:\/\/(?:www\.)?amazon\.com\/s(?:\/|\?)/i.test(after)) {
        summary.errors++;
        Logger.log('AFFILIATE REPAIR VALIDATION FAILED: ' + post.title);
        return;
      }

      try {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          content: after
        });
        summary.updated++;
        usedAsins[asin] = true;
        assignedAsins[asin] = true;
        Logger.log('AFFILIATE PRODUCT LINK RESTORED: ' + post.title +
          ' | ASIN=' + asin + ' | placeholders=' + placeholderCount);
        Utilities.sleep(250);
      } catch (err) {
        summary.errors++;
        Logger.log('AFFILIATE REPAIR ERROR: ' + post.title + ' | ' + err);
      }
    });

    // Re-read Blogger after PATCH calls. Reusing the original posts array here
    // counted successfully repaired posts as still missing.
    var refreshedPosts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    var remainingTitles = refreshedPosts.filter(function(post) {
      return !hasHonestTroveAmazonLink_(String(post.content || ''));
    }).map(function(post) {
      return String(post._easyLifeStatus || 'UNKNOWN') + ' | ' + String(post.title || '(untitled)');
    });
    summary.blogPostsScannedAfterRepair = refreshedPosts.length;
    summary.remainingWithoutSpecificProductLink = remainingTitles.length;
    Logger.log('POSTS STILL WITHOUT A SPECIFIC AMAZON PRODUCT LINK (' +
      remainingTitles.length + '): ' + JSON.stringify(remainingTitles));
    Logger.log('VERIFIED AFFILIATE REPAIR FINISHED: ' + JSON.stringify(summary));
    return summary;
  } finally {
    lock.releaseLock();
  }
}


/**
 * Add a second, distinct Amazon product link to a comparison article that
 * already contains its first product link. This is deliberately separate
 * from the primary repair routine, which skips any article that is already
 * linked. The secondary manifest must reference an existing comparison ASIN.
 */
function addSecondaryAmazonProductLinksFromVerifiedManifest() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    throw new Error('Secondary affiliate repair skipped: another execution is running.');
  }

  var summary = {
    blogPostsScanned: 0,
    secondaryManifestEntries: 0,
    updated: 0,
    alreadyLinked: 0,
    skippedNoExactArticle: 0,
    skippedIdentityOrStock: 0,
    skippedMissingComparisonLink: 0,
    skippedDuplicateAsin: 0,
    errors: 0
  };

  try {
    var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
    var manifestUrl = 'https://raw.githubusercontent.com/' + repo +
      '/main/content/affiliate-repair/live-repair-manifest.json';
    var response = UrlFetchApp.fetch(manifestUrl, { muteHttpExceptions: true });
    var httpCode = response.getResponseCode();
    if (httpCode < 200 || httpCode >= 300) {
      throw new Error('Could not read secondary repair manifest. HTTP ' + httpCode);
    }

    var manifest = JSON.parse(response.getContentText());
    var products = manifest && manifest.secondary_products;
    if (!manifest || manifest.version !== 1 || !Array.isArray(products)) {
      throw new Error('Secondary affiliate repair manifest has an invalid structure.');
    }

    var posts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    summary.blogPostsScanned = posts.length;
    summary.secondaryManifestEntries = products.length;

    // Map every ASIN currently linked anywhere on the blog to its post ID.
    var linkedAsinPost = {};
    posts.forEach(function(post) {
      String(post.content || '').replace(/<a\b([^>]*)>/gi, function(tag, attrs) {
        var linkedAsin = amazonLinkAsin_(attrs);
        if (linkedAsin) linkedAsinPost[linkedAsin] = String(post.id || '');
        return tag;
      });
    });

    products.forEach(function(product) {
      var asin = String(product && product.asin || '').trim().toUpperCase();
      var targetKey = normalizedArticleTitleKey_(product && product.post_title || '');
      if (!targetKey || !/^[A-Z0-9]{10}$/.test(asin)) {
        summary.skippedIdentityOrStock++;
        Logger.log('SECONDARY AFFILIATE REPAIR SKIPPED: invalid manifest row for ASIN ' + asin);
        return;
      }

      var matches = posts.filter(function(post) {
        return normalizedArticleTitleKey_(post.title || '') === targetKey;
      });
      if (!matches.length && targetKey.length >= 45) {
        var prefixMatches = posts.filter(function(post) {
          return normalizedArticleTitleKey_(post.title || '').indexOf(targetKey) === 0;
        });
        if (prefixMatches.length === 1) matches = prefixMatches;
      }
      if (matches.length !== 1) {
        summary.skippedNoExactArticle++;
        Logger.log('SECONDARY AFFILIATE TARGET NOT FOUND OR AMBIGUOUS: ' + product.post_title);
        return;
      }

      var post = matches[0];
      var before = String(post.content || '');
      var existingAsin = String(product.existing_comparison_asin || '').trim().toUpperCase();
      var hasComparisonLink = false;
      before.replace(/<a\b([^>]*)>/gi, function(tag, attrs) {
        if (amazonLinkAsin_(attrs) === existingAsin && existingAsin) hasComparisonLink = true;
        return tag;
      });
      if (!hasComparisonLink) {
        summary.skippedMissingComparisonLink++;
        Logger.log('SECONDARY AFFILIATE REPAIR SKIPPED: primary comparison product link missing | ' + post.title);
        return;
      }

      if (linkedAsinPost[asin]) {
        if (linkedAsinPost[asin] === String(post.id || '')) {
          summary.alreadyLinked++;
          Logger.log('SECONDARY AFFILIATE PRODUCT ALREADY LINKED: ' + post.title + ' | ASIN=' + asin);
        } else {
          summary.skippedDuplicateAsin++;
          Logger.log('SECONDARY AFFILIATE REPAIR SKIPPED: ASIN already used in another post | ' + asin);
        }
        return;
      }

      // Do not permit Amazon search-result links anywhere in this article.
      if (before.indexOf('amazon.com/s?') !== -1 || before.indexOf('amazon.com/s/') !== -1) {
        summary.errors++;
        Logger.log('SECONDARY AFFILIATE REPAIR BLOCKED: Amazon search URL still exists in ' + post.title);
        return;
      }

      var verifiedTitle = normalizedArticleTitleKey_(product.verified_product_title || '');
      var observedTitle = normalizedArticleTitleKey_(product.observed_amazon_title || '');
      var item = {
        asin: asin,
        asin_verified: true,
        manual_verified: product.manual_verified === true,
        stock_source: product.stock_source,
        availability_type: product.availability_type,
        stock_checked_at: Number(product.stock_checked_at || 0),
        url: 'https://www.amazon.com/dp/' + asin + '?tag=hotr0e-20'
      };
      var requiredPhrase = normalizedArticleTitleKey_(product.required_phrase || '');
      var searchablePost = normalizedArticleTitleKey_(String(post.title || '') + ' ' + before);
      var articleMatchesProduct = !!requiredPhrase && searchablePost.indexOf(requiredPhrase) !== -1;
      var identityOk = String(product.identity_mode || '') === 'exact_title' &&
        !!verifiedTitle && verifiedTitle === observedTitle;

      if (!identityOk || !articleMatchesProduct ||
          !productItemStockReady_(item) ||
          !amazonAffiliateUrlReady_(item.url, item)) {
        summary.skippedIdentityOrStock++;
        Logger.log('SECONDARY AFFILIATE REPAIR SKIPPED: identity/article/stock check failed | ' +
          post.title + ' | ASIN=' + asin);
        return;
      }

      var ctaLabel = String(product.cta_label || 'View on Amazon').replace(/[<>]/g, '');
      var anchor = '<a class="amazon-cta" data-owner="renderer" href="' + item.url +
        '" rel="nofollow sponsored noopener" target="_blank">' + ctaLabel + '</a>';
      var ctaGroup = '<div class="amazon-cta-group">' +
        '<div class="amazon-cta-wrap" style="text-align:center;margin:28px 0;">' +
        anchor + '</div></div>';

      var finalHeading = /<h2\b[^>]*>\s*(?:Final Thoughts|Final Verdict|Conclusion|The Verdict|Bottom Line)\s*<\/h2\s*>/i;
      var after = finalHeading.test(before)
        ? before.replace(finalHeading, ctaGroup + '$&')
        : before + ctaGroup;
      after = ensureAffiliateDisclosures_(after);

      var added = false;
      after.replace(/<a\b([^>]*)>/gi, function(tag, attrs) {
        if (amazonLinkAsin_(attrs) === asin) added = true;
        return tag;
      });
      if (!added || after.indexOf('amazon.com/s?') !== -1 || after.indexOf('amazon.com/s/') !== -1) {
        summary.errors++;
        Logger.log('SECONDARY AFFILIATE VALIDATION FAILED: ' + post.title);
        return;
      }

      try {
        bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
          content: after
        });
        post.content = after;
        linkedAsinPost[asin] = String(post.id || '');
        summary.updated++;
        Logger.log('SECONDARY AFFILIATE PRODUCT LINK RESTORED: ' + post.title +
          ' | ASIN=' + asin + ' | existing comparison ASIN=' + existingAsin);
        Utilities.sleep(250);
      } catch (err) {
        summary.errors++;
        Logger.log('SECONDARY AFFILIATE REPAIR ERROR: ' + post.title + ' | ' + err);
      }
    });

    Logger.log('SECONDARY VERIFIED AFFILIATE REPAIR FINISHED: ' + JSON.stringify(summary));
    return summary;
  } finally {
    lock.releaseLock();
  }
}


/**
 * Read-only, fresh Blogger audit of posts that do not yet contain a specific
 * tracked Amazon product page. This does not modify Blogger.
 */
function auditMissingAmazonProductLinksNow() {
  var posts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var missing = posts.filter(function(post) {
    return !hasHonestTroveAmazonLink_(String(post.content || ''));
  });
  var result = {
    scanned: posts.length,
    linked: posts.length - missing.length,
    missing: missing.length,
    titles: missing.map(function(post) {
      return String(post._easyLifeStatus || 'UNKNOWN') + ' | ' + String(post.title || '(untitled)');
    })
  };
  Logger.log('FRESH AMAZON PRODUCT LINK AUDIT: ' + JSON.stringify(result));
  return result;
}


/* -------------------------------------------------------------------------
 * StockCake CC0 image source — READ-ONLY connection and hotlink test.
 *
 * This helper only searches StockCake, verifies the selected image metadata,
 * and checks whether its preview URL responds as an image. It does not modify
 * Blogger posts, download image bytes, upload files, or create triggers.
 * ------------------------------------------------------------------------- */

function stockCakeResponseJson_(response, label) {
  var code = response.getResponseCode();
  if (code < 200 || code >= 300) {
    throw new Error('StockCake ' + label + ' HTTP ' + code + ': ' +
      String(response.getContentText() || '').slice(0, 500));
  }
  var body = String(response.getContentText() || '').trim();
  if (!body) return {};
  var contentType = '';
  try {
    var headers = response.getHeaders();
    Object.keys(headers || {}).forEach(function(key) {
      if (String(key).toLowerCase() === 'content-type') contentType = String(headers[key] || '');
    });
  } catch (ignored) {}

  if (contentType.toLowerCase().indexOf('text/event-stream') !== -1 ||
      body.indexOf('data: ') !== -1) {
    var dataLines = body.split(/\r?\n/).filter(function(line) {
      return line.indexOf('data:') === 0;
    });
    for (var i = dataLines.length - 1; i >= 0; i--) {
      var value = dataLines[i].replace(/^data:\s*/, '').trim();
      if (!value || value === '[DONE]') continue;
      try { return JSON.parse(value); } catch (ignoredJson) {}
    }
    throw new Error('StockCake ' + label + ' returned an unreadable event stream.');
  }
  try {
    return JSON.parse(body);
  } catch (err) {
    throw new Error('StockCake ' + label + ' returned invalid JSON: ' + body.slice(0, 400));
  }
}

function stockCakeHeader_(response, wanted) {
  var headers = {};
  try { headers = response.getHeaders() || {}; } catch (ignored) {}
  var found = '';
  Object.keys(headers).forEach(function(key) {
    if (String(key).toLowerCase() === String(wanted).toLowerCase()) found = String(headers[key] || '');
  });
  return found;
}

function stockCakeMcpHttp_(payload, sessionId, initialized) {
  var headers = {
    'Accept': 'application/json, text/event-stream',
    'Content-Type': 'application/json',
    'User-Agent': 'HonestTrove/1.0 (https://www.honesttrove.com; CC0 editorial images)'
  };
  if (sessionId) headers['Mcp-Session-Id'] = sessionId;
  if (initialized) headers['Mcp-Protocol-Version'] = '2025-03-26';

  var response = UrlFetchApp.fetch('https://stockcake.com/api/mcp', {
    method: 'post',
    contentType: 'application/json',
    headers: headers,
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  });
  return {
    response: response,
    data: stockCakeResponseJson_(response, payload.method || 'notification'),
    sessionId: stockCakeHeader_(response, 'Mcp-Session-Id') || sessionId || ''
  };
}

function stockCakeMcpInitialize_() {
  var init = stockCakeMcpHttp_({
    jsonrpc: '2.0',
    id: 1,
    method: 'initialize',
    params: {
      protocolVersion: '2025-03-26',
      capabilities: {},
      clientInfo: { name: 'honest-trove-image-check', version: '1.0.0' }
    }
  }, '', false);

  if (init.data && init.data.error) {
    throw new Error('StockCake MCP initialize error: ' + JSON.stringify(init.data.error));
  }

  // Streamable HTTP servers may be stateless and return no session id.
  stockCakeMcpHttp_({
    jsonrpc: '2.0',
    method: 'notifications/initialized'
  }, init.sessionId, true);
  return init.sessionId || '';
}

function stockCakeMcpTool_(toolName, args, sessionId) {
  var called = stockCakeMcpHttp_({
    jsonrpc: '2.0',
    id: 2,
    method: 'tools/call',
    params: { name: toolName, arguments: args }
  }, sessionId || '', true);

  if (called.data && called.data.error) {
    throw new Error('StockCake tool ' + toolName + ' error: ' + JSON.stringify(called.data.error));
  }
  if (!called.data || !called.data.result) {
    throw new Error('StockCake tool ' + toolName + ' returned no result: ' +
      JSON.stringify(called.data).slice(0, 800));
  }
  var result = called.data.result;
  if (result.isError) {
    throw new Error('StockCake tool ' + toolName + ' failed: ' +
      JSON.stringify(result.structuredContent || result.content || result).slice(0, 800));
  }
  return { result: result, sessionId: called.sessionId || sessionId || '' };
}

function stockCakePayload_(toolResult) {
  if (toolResult && toolResult.structuredContent) return toolResult.structuredContent;
  var blocks = toolResult && Array.isArray(toolResult.content) ? toolResult.content : [];
  for (var i = 0; i < blocks.length; i++) {
    if (!blocks[i] || typeof blocks[i].text !== 'string') continue;
    var raw = blocks[i].text.trim();
    try { return JSON.parse(raw); } catch (ignored) {}
    var first = raw.indexOf('{');
    var last = raw.lastIndexOf('}');
    if (first >= 0 && last > first) {
      try { return JSON.parse(raw.slice(first, last + 1)); } catch (ignoredJson) {}
    }
  }
  return toolResult || {};
}

function stockCakeHeroForTitle_(title) {
  var query = imageQueryFromTitle_(title);
  var sessionId = stockCakeMcpInitialize_();
  var searchCall = stockCakeMcpTool_('search_images', {
    query: query,
    context: 'Find one relevant CC0 public-domain AI image for an Honest Trove article hero about: ' + String(title || query),
    llm_model: 'GPT-6',
    locale: 'en',
    limit: 6
  }, sessionId);
  sessionId = searchCall.sessionId || sessionId;
  var searchData = stockCakePayload_(searchCall.result);
  var results = Array.isArray(searchData.results) ? searchData.results : [];
  if (!results.length) throw new Error('StockCake returned no images for query: ' + query);

  var selected = results[0] || {};
  if (selected.id == null) throw new Error('StockCake search result has no image id for: ' + query);
  var detailArgs = {
    id: selected.id,
    context: 'Verify the license and direct preview URL for an Honest Trove article hero.',
    llm_model: 'GPT-6',
    locale: 'en',
    include_preview: false
  };
  var conversationId = String(
    searchData.conversation_id ||
    (searchCall.result && searchCall.result._meta && searchCall.result._meta.conversation_id) ||
    ''
  ).trim();
  if (conversationId) detailArgs.conversation_id = conversationId;

  var detailCall = stockCakeMcpTool_('get_image', detailArgs, sessionId);
  var image = stockCakePayload_(detailCall.result);
  var license = image.license || image.license_info || {};
  if (typeof license === 'string') {
    try { license = JSON.parse(license); } catch (ignoredLicense) { license = { license: license }; }
  }
  var licenseCode = String(license.license || license.code || '').trim();
  if (licenseCode !== 'CC0-1.0' || license.public_domain !== true ||
      license.commercial_use !== true || license.attribution_required !== false) {
    throw new Error('StockCake image failed the CC0 commercial/no-attribution check: ' +
      JSON.stringify(license).slice(0, 500));
  }

  var previewUrl = String(image.preview_url || selected.preview_url || '').trim();
  if (!/^https:\/\/images\.stockcake\.com\//i.test(previewUrl)) {
    throw new Error('StockCake did not return a direct image URL from images.stockcake.com.');
  }
  var dimensions = image.dimensions || selected.dimensions || {};
  var width = Number(dimensions.width || image.width || selected.width || 1024);
  var height = Number(dimensions.height || image.height || selected.height || 1024);
  var alt = String(image.description || image.title || selected.title || title || query).slice(0, 220);
  var imageId = String(image.id || selected.id);

  Logger.log('STOCKCAKE HERO VERIFIED: ' + JSON.stringify({
    imageId: imageId, query: query, license: licenseCode,
    attributionRequired: false, previewHost: 'images.stockcake.com',
    width: width, height: height
  }));

  return '<figure class="hero hero-stockcake" data-image-rights="StockCake CC0" ' +
    'data-image-license="CC0-1.0" data-stockcake-id="' + imageHtmlEscape_(imageId) + '">' +
    '<img src="' + imageHtmlEscape_(previewUrl) + '" alt="' + imageHtmlEscape_(alt) +
    '" loading="lazy" width="' + width + '" height="' + height +
    '" style="display:block;max-width:100%;height:auto;border-radius:14px;"/></figure>';
}

function testStockCakeImageSearch() {
  var sessionId = stockCakeMcpInitialize_();
  var searchCall = stockCakeMcpTool_('search_images', {
    query: 'modern home office desk',
    context: 'Find a relevant landscape hero image for an Honest Trove home-office buying guide. Only use CC0 public-domain imagery.',
    llm_model: 'GPT-6',
    locale: 'en',
    limit: 6
  }, sessionId);
  sessionId = searchCall.sessionId;
  var searchResult = searchCall.result;
  var searchData = stockCakePayload_(searchResult);
  var results = Array.isArray(searchData.results) ? searchData.results : [];
  if (!results.length) {
    Logger.log('STOCKCAKE SEARCH RESULT: ' + JSON.stringify(searchData).slice(0, 3000));
    throw new Error('StockCake returned no parseable image results.');
  }

  var first = results[0] || {};
  var imageId = first.id;
  if (imageId == null) throw new Error('StockCake search result did not include an image id.');

  var detailArgs = {
    id: imageId,
    context: 'Verify a CC0 public-domain image for an Honest Trove article hero.',
    llm_model: 'GPT-6',
    locale: 'en',
    include_preview: false
  };
  var conversationId = String(
    searchData.conversation_id ||
    (searchResult._meta && searchResult._meta.conversation_id) ||
    ''
  ).trim();
  if (conversationId) detailArgs.conversation_id = conversationId;
  var imageCall = stockCakeMcpTool_('get_image', detailArgs, sessionId);
  var image = stockCakePayload_(imageCall.result);
  var licenseText = JSON.stringify(image.license || image.license_info || '');
  if (!/(?:CC0|public[\s-]?domain)/i.test(licenseText)) {
    throw new Error('Selected StockCake image did not return a clear CC0/Public Domain license: ' +
      licenseText.slice(0, 500));
  }

  var previewUrl = String(image.preview_url || first.preview_url || '').trim();
  if (!/^https:\/\/[a-z0-9.-]*stockcake\.com\//i.test(previewUrl)) {
    throw new Error('StockCake did not return a direct preview URL on its own domain.');
  }

  // Ask for one byte only; this verifies direct image delivery without saving or uploading a file.
  var probe = UrlFetchApp.fetch(previewUrl, {
    method: 'get',
    followRedirects: true,
    muteHttpExceptions: true,
    headers: {
      'User-Agent': 'HonestTrove/1.0 (https://www.honesttrove.com)',
      'Range': 'bytes=0-0'
    }
  });
  var imageStatus = probe.getResponseCode();
  var contentType = stockCakeHeader_(probe, 'Content-Type');
  var rangeProbeBytes = probe.getContent().length;
  if (imageStatus < 200 || imageStatus >= 300 || contentType.toLowerCase().indexOf('image/') !== 0) {
    throw new Error('StockCake preview is not directly embeddable yet: HTTP ' +
      imageStatus + ', Content-Type=' + contentType + ', URL host=' +
      (previewUrl.match(/^https:\/\/([^/]+)/i) || [,'unknown'])[1]);
  }

  var dimensions = image.dimensions || first.dimensions || {};
  Logger.log('STOCKCAKE DIRECT IMAGE TEST PASSED: ' + JSON.stringify({
    searchResults: results.length,
    imageId: image.id || imageId,
    title: image.title || first.title || '',
    license: licenseText,
    previewHost: (previewUrl.match(/^https:\/\/([^/]+)/i) || [,'unknown'])[1],
    previewHttp: imageStatus,
    contentType: contentType,
    dimensions: dimensions,
    attributionRendered: false,
    rangeProbeBytes: rangeProbeBytes,
    imageFileSavedOrUploaded: false,
    bloggerPostsModified: false
  }));
  return {
    ok: true,
    imageId: image.id || imageId,
    license: licenseText,
    previewHttp: imageStatus,
    contentType: contentType
  };
}

/**
 * Read-only audit for DERMAFLASH DERMAPORE+ variants.
 * Reports actual Blogger status, URL, dates, product ASINs, and pairwise
 * content similarity. Does not edit, delete, publish, or redirect any post.
 */
function auditDermaflashDermaporePosts() {
  var posts = listBlogPostsByStatus_('LIVE')
    .concat(listBlogPostsByStatus_('SCHEDULED'))
    .concat(listBlogPostsByStatus_('DRAFT'));
  var targets = posts.filter(function (post) {
    var title = String(post && post.title || '');
    var body = String(post && (post.content || post.summary) || '');
    return /DERMAPORE/i.test(title) || /DERMAFLASH[\\s\\S]{0,100}DERMAPORE/i.test(body);
  });
  var rank = { LIVE: 0, SCHEDULED: 1, DRAFT: 2 };
  targets.sort(function (a, b) {
    var ar = rank[String(a._easyLifeStatus || '').toUpperCase()];
    var br = rank[String(b._easyLifeStatus || '').toUpperCase()];
    if (ar !== br) return ar - br;
    return String(a.published || a.updated || '').localeCompare(String(b.published || b.updated || ''));
  });
  var rows = targets.map(function (post) {
    var body = String(post.content || post.summary || '');
    return {
      id: String(post.id || ''),
      status: String(post._easyLifeStatus || post.status || '').toUpperCase(),
      title: String(post.title || ''),
      url: String(post.url || ''),
      published: String(post.published || ''),
      updated: String(post.updated || ''),
      asins: extractAmazonAsins_(body),
      words: (body.replace(/<[^>]+>/g, ' ').match(/[A-Za-z0-9]+/g) || []).length
    };
  });
  Logger.log('DERMAPORE AUDIT: matching Blogger posts=' + rows.length);
  rows.forEach(function (row, i) {
    Logger.log('DERMAPORE POST ' + (i + 1) + ': ' + JSON.stringify(row));
  });
  var pairs = [];
  for (var i = 0; i < targets.length; i++) {
    for (var j = i + 1; j < targets.length; j++) {
      var score = duplicateArticleSimilarity_(
        targets[i].content || targets[i].summary || '',
        targets[j].content || targets[j].summary || ''
      );
      if (!score) continue;
      pairs.push({
        postA: String(targets[i].id || ''),
        titleA: String(targets[i].title || ''),
        postB: String(targets[j].id || ''),
        titleB: String(targets[j].title || ''),
        jaccard: Number(score.jaccard.toFixed(3)),
        containment: Number(score.containment.toFixed(3))
      });
    }
  }
  pairs.sort(function (a, b) { return b.containment - a.containment; });
  Logger.log('DERMAPORE PAIRWISE CONTENT SIMILARITY: ' + JSON.stringify(pairs));
  Logger.log('DERMAPORE AUDIT COMPLETE. READ ONLY; no Blogger posts were modified.');
  return { postCount: rows.length, posts: rows, pairwiseSimilarity: pairs };
}

/**
 * Phase 1: consolidate the four published DERMAPORE+ color-variant reviews
 * into the earliest published URL. Preserves the existing StockCake CC0 hero
 * image and both exact Amazon ASIN links. No other post is deleted in this phase.
 */
function prepareDermaporeConsolidation() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('DERMAPORE consolidation skipped: another execution is running.');
  try {
    var keeperId = '8403843030257225291';
    var duplicateIds = [
      '2105952655857105063',
      '784481220484448922',
      '4650038144031329812'
    ];
    var expectedIds = [keeperId].concat(duplicateIds);
    var posts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));
    var byId = {};
    posts.forEach(function(post) { byId[String(post.id)] = post; });

    expectedIds.forEach(function(id) {
      if (!byId[id]) {
        throw new Error('Expected DERMAPORE Blogger post not found or no longer available: ' + id +
          '. No post was changed.');
      }
    });
    duplicateIds.forEach(function(id) {
      if (String(byId[id]._easyLifeStatus || '').toUpperCase() !== 'LIVE') {
        throw new Error('Expected source article is not LIVE: ' + id + '. No post was changed.');
      }
    });
    if (String(byId[keeperId]._easyLifeStatus || '').toUpperCase() !== 'LIVE') {
      throw new Error('Keeper article is not LIVE. No post was changed.');
    }

    var keeper = byId[keeperId];
    var original = String(keeper.content || '');
    var heroMatch = original.match(/<figure\b[^>]*>[\s\S]*?<\/figure\s*>/i);
    if (!heroMatch ||
        !/data-image-rights=["']StockCake CC0["']/i.test(heroMatch[0]) ||
        !/src=["']https:\/\/images\.stockcake\.com\//i.test(heroMatch[0]) ||
        /<a\b/i.test(heroMatch[0])) {
      throw new Error('The keeper article does not contain the expected direct, unlinked StockCake CC0 hero image. No post was changed.');
    }

    var title = 'DERMAFLASH DERMAPORE+ Review: Features, Limits & Stone vs. Blush';
    var body = [
      '<p>DERMAFLASH DERMAPORE+ is a rechargeable skincare device designed to combine ultrasonic pore extraction with a separate mode for applying skincare products. The Stone and Blush listings represent color choices within the same DERMAPORE+ product line, so the practical buying decision is about the device and its use rather than expecting a different treatment from each finish.</p>',
      '<p>This is a specification-led buying review, not a claim of hands-on testing. It focuses on what the device is designed to do, what is included, where its limits matter, and what to check before choosing Stone or Blush.</p>',
      '<p><em>As an Amazon Associate I earn from qualifying purchases.</em></p>',
      '<h2>What DERMAPORE+ is designed to do</h2>',
      '<p>DERMAPORE+ combines ultrasonic vibration with the manufacturer’s ionic technology. Its curved stainless-steel spatula is intended to glide over wet skin and help loosen surface buildup such as oil, dirt, and debris around congested pores. A separate Infuse mode is designed for use with skincare products after cleansing.</p>',
      '<p>The manufacturer describes the device as operating at 35 kHz and positions it as a home-care tool for pore cleansing and skincare infusion. Those are manufacturer specifications and claims; they should not be read as a guarantee that every user will see the same cosmetic result.</p>',
      '<h2>How the two modes differ</h2>',
      '<h3>Extract mode</h3>',
      '<p>Extract mode is intended for areas where pores become congested, such as the nose, chin, and forehead. The brand instructs users to prepare the skin with PREP MIST and keep the skin wet throughout the treatment. The curved spatula is then glided gently over the skin rather than pressed or scraped aggressively. The device is not a substitute for professional extraction or medical treatment for acne.</p>',
      '<h3>Infuse mode</h3>',
      '<p>Infuse mode is intended to be used with a serum, moisturizer, or mask. The flat side of the spatula is placed against the skin while the user maintains contact with the device contact strip, following the current manufacturer instructions. This is a skincare-application feature, not proof that a product will penetrate to a particular depth or produce a medical benefit.</p>',
      '<h2>Stone vs. Blush: what actually changes?</h2>',
      '<p>Stone and Blush are two color variants of DERMAPORE+. The manufacturer presents multiple colors under the same product family, and the device purpose and two-mode design are shared. There is no substantiated reason to expect the Stone finish to extract pores more effectively than Blush, or vice versa. Choose the color you prefer, then confirm that the Amazon listing matches the finish and kit you intend to buy.</p>',
      '<p>The two tracked product links below are kept separate because the color variants have different Amazon product identifiers. Check the listing title and selected finish before placing an order.</p>',
      '<div class="amazon-cta-group"><div class="amazon-cta-wrap" style="text-align:center;margin:24px 0;"><a class="amazon-cta" data-owner="renderer" href="https://www.amazon.com/dp/B0CDF3MQKG?tag=hotr0e-20" target="_blank" rel="nofollow sponsored noopener" style="display:inline-block;background-color:#2e8b27;color:#ffffff;padding:14px 32px;font-size:16px;font-weight:bold;text-decoration:none;border-radius:6px;">View Stone on Amazon</a></div><div class="amazon-cta-wrap" style="text-align:center;margin:24px 0;"><a class="amazon-cta" data-owner="renderer" href="https://www.amazon.com/dp/B0CDF3T3JS?tag=hotr0e-20" target="_blank" rel="nofollow sponsored noopener" style="display:inline-block;background-color:#2e8b27;color:#ffffff;padding:14px 32px;font-size:16px;font-weight:bold;text-decoration:none;border-radius:6px;">View Blush on Amazon</a></div></div>',
      '<h2>What to check in the box</h2>',
      '<p>The manufacturer lists the DERMAPORE+ device, a 0.5 fl oz PREP MIST, and a USB charging cable as the standard set contents. Confirm the exact contents of the seller listing before buying, especially if the offer is a bundle, a replacement device, or a marketplace listing that may not match the standard kit.</p>',
      '<p>Also check the charging instructions and included accessories. The brand gives a charging time of at least 90 minutes and describes a pulsing white light while charging and a steady white light when fully charged. Follow the instructions supplied with the specific unit rather than relying on a third-party listing alone.</p>',
      '<h2>Important use limits and safety checks</h2>',
      '<p>The manufacturer advises keeping the skin wet during Extract mode and using gentle gliding movements. Do not use the device on active or inflamed acne, open blemishes, or skin that is irritated or healing. Avoid pressing the spatula into the skin; more pressure is not a shortcut to better results.</p>',
      '<p>The manufacturer also gives additional cautions for people who are pregnant or nursing, have a heart condition or serious allergies, or use a pacemaker or another electrical medical device. Review the current instructions and ask a qualified healthcare professional before use when any of these cautions may apply. Stop using the device if it causes persistent discomfort or irritation.</p>',
      '<h2>Who may find it useful?</h2>',
      '<p>DERMAPORE+ may suit someone who wants a rechargeable at-home tool with both a pore-cleansing mode and a separate mode for using skincare products. It may be less suitable for someone expecting it to treat acne, replace a professional facial, remove deep or stubborn congestion in one session, or deliver guaranteed changes in pore appearance.</p>',
      '<h2>Limitations to keep in mind</h2>',
      '<p>The device requires a wet-skin routine and careful technique. PREP MIST is part of the manufacturer’s recommended extraction process, so consider whether you are comfortable keeping the skin wet and replenishing the mist during use. Results are cosmetic and can vary with skin condition, technique, and routine.</p>',
      '<p>It is also worth separating the device’s two functions from broader marketing language. The Extract mode is for loosening and removing surface debris; the Infuse mode is for working with skincare products. Neither function should be treated as a treatment for acne, a medical condition, or a replacement for advice from a dermatologist.</p>',
      '<h2>Is DERMAPORE+ worth considering?</h2>',
      '<p>DERMAPORE+ is worth considering when the two-mode design fits a routine you will actually follow and you understand the wet-skin requirement and use restrictions. The color choice between Stone and Blush is mainly a finish preference, not a performance decision. Compare the exact kit contents and seller listing, then choose the tracked color-specific product link that matches your preference.</p>',
      '<p>For anyone with active skin irritation, inflamed acne, an implanted electrical medical device, or another condition covered by the manufacturer cautions, it is better to resolve the safety question with a qualified professional before buying.</p>',
      '<p class="disclosure affiliate-link-disclosure" role="note" style="font-size:13px;line-height:1.5;color:#4a525e;background-color:#f6f8fa;border-left:3px solid #2e8b27;padding:8px 11px;margin:18px 0 8px;">Disclosure: This article contains affiliate links. We may earn a commission if you purchase through these links, at no additional cost to you.</p>',
      '<div class="amazon-cta-group"><div class="amazon-cta-wrap" style="text-align:center;margin:24px 0;"><a class="amazon-cta" data-owner="renderer" href="https://www.amazon.com/dp/B0CDF3MQKG?tag=hotr0e-20" target="_blank" rel="nofollow sponsored noopener" style="display:inline-block;background-color:#2e8b27;color:#ffffff;padding:14px 32px;font-size:16px;font-weight:bold;text-decoration:none;border-radius:6px;">View Stone on Amazon</a></div><div class="amazon-cta-wrap" style="text-align:center;margin:24px 0;"><a class="amazon-cta" data-owner="renderer" href="https://www.amazon.com/dp/B0CDF3T3JS?tag=hotr0e-20" target="_blank" rel="nofollow sponsored noopener" style="display:inline-block;background-color:#2e8b27;color:#ffffff;padding:14px 32px;font-size:16px;font-weight:bold;text-decoration:none;border-radius:6px;">View Blush on Amazon</a></div></div>'
    ].join('\n');

    var labels = (keeper.labels || []).filter(Boolean);
    ['Reviews', 'Beauty & Skincare', 'Beauty Devices'].forEach(function(label) {
      if (labels.indexOf(label) === -1) labels.push(label);
    });
    var canonicalHtml = heroMatch[0] + '\n' + body;
    updatePost_(keeperId, title, canonicalHtml, labels);

    var state = {
      stage: 'PRIMARY_UPDATED_REDIRECTS_PENDING',
      keeperPostId: keeperId,
      keeperTitle: title,
      keeperPath: '/2026/12/best-dermaflash-dermapore-ultrasonic-2.html',
      duplicatePosts: [
        { id: '2105952655857105063', title: String(byId['2105952655857105063'].title || ''),
          path: '/2026/12/dermaflash-dermapore-ultrasonic-2-in-1.html' },
        { id: '784481220484448922', title: String(byId['784481220484448922'].title || ''),
          path: '/2026/12/is-dermaflash-dermapore-ultrasonic-2-in.html' },
        { id: '4650038144031329812', title: String(byId['4650038144031329812'].title || ''),
          path: '/2026/12/dermaflash-dermapore-ultrasonic-2-in-1_01860344314.html' }
      ],
      preparedAt: new Date().toISOString()
    };
    P.setProperty('DERMAPORE_CONSOLIDATION_STATE', JSON.stringify(state));

    Logger.log('DERMAPORE CANONICAL ARTICLE UPDATED: ' + title);
    Logger.log('KEEPER URL: https://www.honesttrove.com' + state.keeperPath);
    state.duplicatePosts.forEach(function(row) {
      Logger.log('301 REDIRECT TO ADD BEFORE DELETION: FROM ' + row.path +
        ' TO ' + state.keeperPath + ' | source postId=' + row.id);
    });
    Logger.log('No source article was deleted. Add all three permanent Blogger custom redirects, then run deleteDermaporeDuplicatePostsAfterRedirects().');
    return state;
  } finally {
    lock.releaseLock();
  }
}

/**
 * Phase 2: run only AFTER all three permanent custom redirects have been
 * saved in Blogger Settings. Deletes only the three audited source post IDs.
 */
function deleteDermaporeDuplicatePostsAfterRedirects() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) throw new Error('DERMAPORE deletion skipped: another execution is running.');
  try {
    var raw = P.getProperty('DERMAPORE_CONSOLIDATION_STATE') || '';
    if (!raw) throw new Error('No prepared DERMAPORE consolidation found. Run prepareDermaporeConsolidation() first.');
    var state = JSON.parse(raw);
    if (state.stage !== 'PRIMARY_UPDATED_REDIRECTS_PENDING') {
      throw new Error('Unexpected DERMAPORE consolidation stage: ' + state.stage);
    }
    if (!state.keeperPostId || !state.duplicatePosts || state.duplicatePosts.length !== 3) {
      throw new Error('DERMAPORE consolidation state is incomplete. No source article was deleted.');
    }
    var live = listBlogPostsByStatus_('LIVE');
    var byId = {};
    live.forEach(function(post) { byId[String(post.id)] = post; });
    if (!byId[String(state.keeperPostId)]) {
      throw new Error('The canonical DERMAPORE article is not LIVE. No source article was deleted.');
    }

    var toDelete = [];
    state.duplicatePosts.forEach(function(row) {
      var post = byId[String(row.id)];
      if (!post) {
        Logger.log('Source article already absent; skipping postId=' + row.id);
        return;
      }
      if (String(post.title || '') !== String(row.title || '')) {
        throw new Error('Source article title changed since preparation: ' + row.id +
          '. No source article was deleted.');
      }
      toDelete.push(post);
    });

    toDelete.forEach(function(post) {
      bloggerCall_('DELETE', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id);
      Logger.log('DELETED AFTER REDIRECT PREPARATION: ' + post.id + ' | ' + post.title);
      Utilities.sleep(350);
    });
    state.stage = 'COMPLETE';
    state.completedAt = new Date().toISOString();
    P.setProperty('DERMAPORE_CONSOLIDATION_STATE', JSON.stringify(state));
    Logger.log('DERMAPORE CONSOLIDATION COMPLETE. Canonical post retained: ' + state.keeperPostId +
      '; source posts deleted in this phase=' + toDelete.length +
      '. Verify all three old URLs return permanent redirects to the canonical URL.');
    return { keeperPostId: state.keeperPostId, deleted: toDelete.length, stage: state.stage };
  } finally {
    lock.releaseLock();
  }
}
