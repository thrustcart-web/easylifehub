/*
 * Honest Trove - Amazon Creators API product images and facts.
 *
 * IMPORTANT: This feature is disabled by default. Amazon's current Product
 * Advertising Content license requires prior written approval for use on a
 * site designed or intended for mobile devices. Enable only after confirming
 * that requirement is satisfied for Honest Trove.
 *
 * Product images and other Product Advertising Content are refreshed from a
 * GitHub Actions artifact retained for one day. The artifact is never committed
 * to Git history; Blogger content is refreshed before the 24-hour limit.
 */

var HT_AMAZON_CONTENT_MAX_AGE_SECONDS_ = 18 * 60 * 60;
var HT_AMAZON_CONTENT_START_ = '<!-- honest-trove-amazon-content:start -->';
var HT_AMAZON_CONTENT_END_ = '<!-- honest-trove-amazon-content:end -->';
var HT_AMAZON_CONTENT_DISCLAIMER_ =
  'CERTAIN CONTENT THAT APPEARS ON THIS SITE COMES FROM AMAZON. ' +
  'THIS CONTENT IS PROVIDED “AS IS” AND IS SUBJECT TO CHANGE OR REMOVAL AT ANY TIME.';

/**
 * One-time installer. Call only after Script Property
 * AMAZON_PRODUCT_CONTENT_SYNC_ENABLED=true has been set following policy review.
 */
function installAmazonProductContentTrigger() {
  if (String(cfg('AMAZON_PRODUCT_CONTENT_SYNC_ENABLED', 'false')).toLowerCase() !== 'true') {
    Logger.log(
      'Amazon product-content sync NOT installed. Confirm Amazon mobile-site permission first, ' +
      'then set Script Property AMAZON_PRODUCT_CONTENT_SYNC_ENABLED=true.'
    );
    return { installed: false, reason: 'feature_disabled_pending_policy_review' };
  }

  var handler = 'syncAmazonProductContent';
  var count = 0;
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === handler) {
      ScriptApp.deleteTrigger(trigger);
    }
  });
  ScriptApp.newTrigger(handler).timeBased().everyHours(4).create();
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === handler) count++;
  });
  if (count !== 1) throw new Error('Expected one Amazon content trigger; found ' + count);
  Logger.log('Amazon product-content trigger installed: every 4 hours.');
  return { installed: true, triggers: count };
}

function htAmazonContentFetchManifest_() {
  var repo = String(cfg('GITHUB_REPO', 'thrustcart-web/easylifehub')).trim();
  var runsResponse = enhancementGitHubRequest_(
    'get',
    'actions/workflows/refresh-amazon-product-content.yml/runs?branch=main&status=completed&per_page=10',
    null,
    false
  );
  var runs = runsResponse.workflow_runs || [];
  var artifactId = 0;

  // Find the newest successful refresh that still has its one-day artifact.
  for (var i = 0; i < runs.length && !artifactId; i++) {
    var runId = Number(runs[i] && runs[i].id || 0);
    if (!runId || String(runs[i].conclusion || '') !== 'success') continue;
    var artifactResponse = enhancementGitHubRequest_(
      'get',
      'actions/runs/' + runId + '/artifacts?per_page=100',
      null,
      false
    );
    var artifacts = artifactResponse.artifacts || [];
    for (var j = 0; j < artifacts.length; j++) {
      var artifact = artifacts[j] || {};
      if (artifact.name === 'amazon-product-content' &&
          artifact.expired !== true && Number(artifact.id || 0) > 0) {
        artifactId = Number(artifact.id);
        break;
      }
    }
  }

  if (!artifactId) return { missing: true, manifest: null };

  // First request only obtains GitHub's short-lived signed download redirect.
  // Do not forward the GitHub PAT to the external artifact-storage host.
  var token = enhancementGitHubToken_();
  var zipUrl = 'https://api.github.com/repos/' + repo +
    '/actions/artifacts/' + artifactId + '/zip';
  var redirect = UrlFetchApp.fetch(zipUrl, {
    method: 'get',
    headers: {
      Authorization: 'Bearer ' + token,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28'
    },
    followRedirects: false,
    muteHttpExceptions: true
  });
  var redirectCode = redirect.getResponseCode();
  if (redirectCode !== 302 && redirectCode !== 301) {
    throw new Error('Amazon product-content artifact download redirect HTTP ' + redirectCode);
  }

  var headers = redirect.getAllHeaders();
  var signedUrl = String(headers.Location || headers.location || '').trim();
  if (!/^https:\/\//i.test(signedUrl)) {
    throw new Error('GitHub artifact download did not provide a valid HTTPS signed URL.');
  }

  // The signed URL is short-lived and already scoped to this artifact. No PAT is sent.
  var download = UrlFetchApp.fetch(signedUrl, {
    method: 'get',
    followRedirects: true,
    muteHttpExceptions: true
  });
  if (download.getResponseCode() !== 200) {
    throw new Error('Amazon product-content artifact ZIP HTTP ' + download.getResponseCode());
  }

  var files = Utilities.unzip(download.getBlob());
  for (var k = 0; k < files.length; k++) {
    var name = String(files[k].getName() || '').split('/').pop();
    if (name === 'amazon-product-content.json') {
      var manifest = JSON.parse(files[k].getDataAsString('UTF-8') || '{}');
      return { missing: false, manifest: manifest, artifactId: artifactId };
    }
  }
  throw new Error('Amazon product-content JSON was not found inside the workflow artifact.');
}

function htAmazonContentEscape_(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function htAmazonContentImageUrlAllowed_(url) {
  var value = String(url || '').trim();
  return /^https:\/\/(?:m\.media-amazon\.com|[a-z0-9.-]+\.media-amazon\.com|images-(?:na|eu)\.ssl-images-amazon\.com)\//i.test(value);
}

function htAmazonContentAsins_(html) {
  var found = [];
  var seen = {};
  String(html || '').replace(/<a\b([^>]*)>/gi, function (tag, attrs) {
    var asin = amazonLinkAsin_(attrs);
    if (asin && !seen[asin]) {
      seen[asin] = true;
      found.push(asin);
    }
    return tag;
  });
  return found;
}

function htAmazonContentAttributes_(product) {
  var rows = [];
  [
    ['Brand', product.brand],
    ['Model', product.model],
    ['Color', product.color],
    ['Size', product.size],
    ['Pack quantity', product.unit_count]
  ].forEach(function (pair) {
    var value = String(pair[1] == null ? '' : pair[1]).trim();
    if (value) rows.push('<li><strong>' + htAmazonContentEscape_(pair[0]) +
      ':</strong> ' + htAmazonContentEscape_(value) + '</li>');
  });
  (Array.isArray(product.dimensions) ? product.dimensions : []).forEach(function (dimension) {
    if (!dimension || !dimension.label || !dimension.value) return;
    rows.push('<li><strong>' + htAmazonContentEscape_(dimension.label) +
      ':</strong> ' + htAmazonContentEscape_(dimension.value) + '</li>');
  });
  return rows;
}

function htAmazonContentCard_(asin, product) {
  var imageUrl = String(product.image_url || '').trim();
  var title = String(product.title || '').trim();
  if (!/^[A-Z0-9]{10}$/.test(asin) || !title || !htAmazonContentImageUrlAllowed_(imageUrl)) return '';

  var href = 'https://www.amazon.com/dp/' + asin +
    '?tag=' + encodeURIComponent(String(AMAZON_ASSOCIATE_TAG_ || 'hotr0e-20'));
  var width = Number(product.image_width || 0);
  var height = Number(product.image_height || 0);
  var dimensions = (width > 0 && height > 0)
    ? ' width="' + Math.floor(width) + '" height="' + Math.floor(height) + '"'
    : '';
  var details = htAmazonContentAttributes_(product);
  var features = Array.isArray(product.features) ? product.features.slice(0, 5) : [];
  var featureHtml = features.map(function (feature) {
    var value = String(feature || '').trim();
    return value ? '<li>' + htAmazonContentEscape_(value) + '</li>' : '';
  }).filter(Boolean);

  var listHtml = details.length
    ? '<h4 style="margin:12px 0 5px;">Product specifications</h4><ul>' + details.join('') + '</ul>'
    : '';
  if (featureHtml.length) {
    listHtml += '<h4 style="margin:12px 0 5px;">Key product features</h4><ul>' +
      featureHtml.join('') + '</ul>';
  }

  return '<a class="ht-amazon-product-card" href="' + htAmazonContentEscape_(href) +
    '" target="_blank" rel="sponsored nofollow" style="display:block;box-sizing:border-box;' +
    'max-width:390px;margin:10px auto;padding:14px;border:1px solid #e4e7eb;border-radius:10px;' +
    'color:inherit;text-decoration:none;">' +
    '<img src="' + htAmazonContentEscape_(imageUrl) + '" alt="' +
    htAmazonContentEscape_(title) + '" loading="lazy"' + dimensions +
    ' style="display:block;width:auto;max-width:100%;max-height:270px;object-fit:contain;margin:0 auto 12px;">' +
    '<strong style="display:block;line-height:1.45;">' + htAmazonContentEscape_(title) + '</strong>' +
    listHtml + '</a>';
}

function htAmazonContentBuildBlock_(generatedAt, products) {
  var cards = [];
  var asins = Object.keys(products || {});
  for (var i = 0; i < asins.length && cards.length < 5; i++) {
    var asin = String(asins[i] || '').toUpperCase();
    var card = htAmazonContentCard_(asin, products[asin] || {});
    if (card) cards.push(card);
  }
  if (!cards.length) return '';
  return HT_AMAZON_CONTENT_START_ +
    '<section class="ht-amazon-product-content" data-ht-amazon-content="1" ' +
    'data-ht-amazon-generated-at="' + Number(generatedAt) + '" ' +
    'style="margin:22px 0;padding:16px 0;border-top:1px solid #e5e7eb;border-bottom:1px solid #e5e7eb;">' +
    '<h2 style="margin:0 0 12px;">Amazon product images and details</h2>' +
    '<div style="display:flex;flex-wrap:wrap;gap:14px;justify-content:center;">' +
    cards.join('') + '</div>' +
    '<p style="font-size:12px;line-height:1.55;color:#59616b;margin:14px 0 0;">' +
    htAmazonContentEscape_(HT_AMAZON_CONTENT_DISCLAIMER_) + '</p></section>' +
    HT_AMAZON_CONTENT_END_;
}

function htAmazonContentRemoveBlock_(html) {
  return String(html || '').replace(
    /<!--\s*honest-trove-amazon-content:start\s*-->[\s\S]*?<!--\s*honest-trove-amazon-content:end\s*-->/gi,
    ''
  );
}

function htAmazonContentRemoveStockCakeImages_(html) {
  var value = String(html || '');
  // Unwrap any old image anchor before removing the StockCake image itself.
  value = value.replace(
    /<a\b([^>]*)>([\s\S]*?<img\b(?=[^>]*\bsrc\s*=\s*["'][^"']*images\.stockcake\.com)[^>]*>[\s\S]*?)<\/a\s*>/gi,
    '$2'
  );
  value = value.replace(
    /<img\b(?=[^>]*\bsrc\s*=\s*["'][^"']*images\.stockcake\.com)[^>]*>/gi,
    ''
  );
  return value;
}

function htAmazonContentInsert_(html, block) {
  var value = String(html || '');
  var heading = /<h2\b/i.exec(value);
  if (heading) {
    return value.slice(0, heading.index) + block + value.slice(heading.index);
  }
  var firstParagraph = /<\/p\s*>/i.exec(value);
  if (firstParagraph) {
    var end = firstParagraph.index + firstParagraph[0].length;
    return value.slice(0, end) + block + value.slice(end);
  }
  return block + value;
}

function htAmazonContentApplyToPost_(post, products, generatedAt) {
  var before = String(post.content || '');
  var clean = htAmazonContentRemoveBlock_(before);
  var asins = htAmazonContentAsins_(clean);
  var matching = {};
  asins.forEach(function (asin) {
    if (products[asin]) matching[asin] = products[asin];
  });
  var block = htAmazonContentBuildBlock_(generatedAt, matching);
  if (block) {
    clean = htAmazonContentRemoveStockCakeImages_(clean);
    clean = htAmazonContentInsert_(clean, block);
  }
  if (clean === before) return false;

  bloggerCall_('PATCH', '/blogs/' + cfg('BLOG_ID') + '/posts/' + post.id, {
    content: clean
  });
  return true;
}

/**
 * Refresh live/scheduled/draft Blogger posts with Amazon images and factual
 * item details. The feature is intentionally opt-in pending the mobile-site
 * approval requirement in Amazon's current Product Advertising Content license.
 */
function syncAmazonProductContent() {
  if (String(cfg('AMAZON_PRODUCT_CONTENT_SYNC_ENABLED', 'false')).toLowerCase() !== 'true') {
    Logger.log('Amazon product-content sync disabled; no Blogger posts were changed.');
    return { enabled: false, updated: 0 };
  }

  var lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) {
    Logger.log('Amazon product-content sync skipped: another execution is running.');
    return { updated: 0, skipped: true };
  }
  try {
    var manifestState;
    try {
      manifestState = htAmazonContentFetchManifest_();
    } catch (fetchError) {
      // Fail closed: remove old Amazon image URLs from Blogger instead of leaving
      // potentially expired Product Advertising Content in published HTML.
      Logger.log('Amazon product-content artifact fetch failed; old product block will be cleared: ' +
        String(fetchError).slice(0, 250));
      manifestState = { missing: true, manifest: null };
    }

    var manifest = manifestState.manifest || {};
    var generatedAt = Number(manifest.generated_at || 0);
    var age = generatedAt > 0 ? (Date.now() / 1000 - generatedAt) : Infinity;
    var maxAge = Math.min(
      Number(manifest.max_age_seconds || HT_AMAZON_CONTENT_MAX_AGE_SECONDS_),
      HT_AMAZON_CONTENT_MAX_AGE_SECONDS_
    );
    var fresh = !manifestState.missing &&
      manifest.schema_version === 1 &&
      generatedAt > 0 &&
      age >= -300 &&
      age <= maxAge &&
      manifest.products &&
      typeof manifest.products === 'object';

    var products = fresh ? manifest.products : {};
    var posts = listBlogPostsByStatus_('LIVE')
      .concat(listBlogPostsByStatus_('SCHEDULED'))
      .concat(listBlogPostsByStatus_('DRAFT'));

    var updated = 0;
    var errors = 0;
    posts.forEach(function (post) {
      if (!post || !post.id) return;
      try {
        var changed = htAmazonContentApplyToPost_(post, products, fresh ? generatedAt : 0);
        if (changed) {
          updated++;
          Logger.log('AMAZON PRODUCT CONTENT SYNCED: ' + String(post.title || '') +
            ' | status=' + String(post._easyLifeStatus || post.status || ''));
          Utilities.sleep(350);
        }
      } catch (postError) {
        errors++;
        Logger.log('AMAZON PRODUCT CONTENT SYNC FAILED: ' +
          String(post.title || '') + ' | ' + String(postError).slice(0, 250));
      }
    });


    Logger.log(
      'Amazon product-content sync complete. Manifest=' + (fresh ? 'FRESH' : 'MISSING/EXPIRED') +
      ' | posts=' + posts.length + ' | updated=' + updated + ' | errors=' + errors
    );
    return {
      fresh: fresh,
      posts: posts.length,
      updated: updated,
      errors: errors,
      asins: fresh ? Object.keys(products).length : 0
    };
  } finally {
    lock.releaseLock();
  }
}
