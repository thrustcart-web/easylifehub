"""Static safety checks for the Apps Script Amazon product-image insertion worker."""
from pathlib import Path
import re

CODE = Path("appsscript/Code.gs").read_text(encoding="utf-8")


def test_worker_is_batched_and_only_scans_live_posts():
    assert "function startAmazonProductImageInsertion()" in CODE
    assert "function applyAmazonProductImageInsertionBatch()" in CODE
    assert "listBlogPostsByStatus_('LIVE')" in CODE
    assert "AMAZON_IMAGE_INSERTION_BATCH_SIZE_ = 8" in CODE
    assert ".after(60 * 1000)" in CODE


def test_only_exact_tagged_product_detail_links_are_eligible():
    assert r"amazon\.com\/dp\/([A-Z0-9]{10})" in CODE
    assert r"tag=hotr0e-20" in CODE
    assert "function amazonImageLinkedProducts_(html)" in CODE
    assert "function amazonImageMarkedProducts_(html)" in CODE


def test_image_uses_the_same_product_special_link_and_matching_asin():
    body_start = CODE.index("function amazonProductImageFigure_")
    body_end = CODE.index("function insertAmazonProductImageBeforeLink_", body_start)
    body = CODE[body_start:body_end]
    assert "'<a href=\"' + safeHref" in body
    assert "safeHref" in body
    assert "data-amazon-image-asin=" in body
    assert "data-ht-amazon-image-fetched-at=" in body
    assert "data-ht-amazon-image-expired=" in body


def test_worker_does_not_resume_publishing_or_rewrite_article_text():
    start = CODE.index("function applyAmazonProductImageInsertionBatch()")
    end = CODE.index("function resumeAmazonProductImageInsertion()", start)
    body = CODE[start:end]
    assert "AUTOMATION_ENABLED" not in body or "Logger.log('Publishing remains paused:" in body
    assert "P.setProperty('AUTOMATION_ENABLED', 'true')" not in body
    assert "P.setProperty('CONTENT_WRITES_PAUSED', 'false')" not in body
    assert "content: updated" in body
    assert "title: row.post.title" in body


def test_refresh_worker_keeps_amazon_image_link_under_24_hours():
    assert "AMAZON_IMAGE_MAX_LINK_AGE_SECONDS_ = 23 * 60 * 60" in CODE
    assert "AMAZON_IMAGE_REFRESH_INTERVAL_HOURS_ = 6" in CODE
    assert "function refreshAmazonProductImages()" in CODE
    assert "No Amazon product image markers found. No Blogger posts changed." in CODE



def test_amazon_credential_setup_page_is_preserved_in_source():
    assert "function doGet(e)" in CODE
    assert "e.parameter.page === 'amazon'" in CODE
    assert "function amazonCredentialsSetupPage_()" in CODE
    assert "function saveAmazonCreatorsCredentials(clientIdInput, clientSecretInput)" in CODE
    assert "amazonCreatorsToken_();" in CODE
    assert "Values were not logged" in CODE



def test_product_text_and_image_dimensions_are_not_persisted():
    start = CODE.index("function amazonProductImageFigure_")
    end = CODE.index("function insertAmazonProductImageBeforeLink_", start)
    figure = CODE[start:end]
    assert "image.title" not in figure
    assert "Amazon product image for ASIN " in figure
    assert "width=\"" not in figure
    assert "height=\"" not in figure

    refresh_start = CODE.index("function refreshAmazonImageTag_")
    refresh_end = CODE.index("function hideExpiredAmazonImageTag_", refresh_start)
    refresh = CODE[refresh_start:refresh_end]
    assert "image.title" not in refresh
    assert "data-ht-amazon-image-fetched-at" in refresh



def test_mobile_policy_pause_disables_refresh_and_future_image_insertion():
    assert "function pauseAmazonProductImagesForMobilePolicyReview()" in CODE
    assert "function getAmazonImagePolicyCleanupStatus()" in CODE
    assert "AMAZON_IMAGE_CONTENT_POLICY_PAUSED" in CODE
    assert "P.setProperty('AMAZON_IMAGE_REFRESH_ENABLED', 'false')" in CODE
    assert "refreshAmazonProductImages: true" in CODE
    assert "applyAmazonProductImageInsertionBatch: true" in CODE
    assert "pending mobile-policy review or written approval" in CODE


def test_policy_cleanup_removes_only_marked_amazon_images():
    start = CODE.index("function removeMarkedAmazonProductImageMarkup_(html)")
    end = CODE.index("function scheduleAmazonImagePolicyCleanupBatch_()", start)
    body = CODE[start:end]
    assert 'data-ht-amazon-image=["\']true["\']' in body
    assert "return figure;" in body
    assert "return '';" in body
    assert "function applyAmazonImagePolicyCleanupBatch()" in CODE
    assert "content: result.html" in CODE
    assert "title: post.title" in CODE
    assert "labels: post.labels || []" in CODE


if __name__ == "__main__":
    tests = [
        test_worker_is_batched_and_only_scans_live_posts,
        test_only_exact_tagged_product_detail_links_are_eligible,
        test_image_uses_the_same_product_special_link_and_matching_asin,
        test_worker_does_not_resume_publishing_or_rewrite_article_text,
        test_refresh_worker_keeps_amazon_image_link_under_24_hours,
        test_amazon_credential_setup_page_is_preserved_in_source,
        test_product_text_and_image_dimensions_are_not_persisted,
        test_mobile_policy_pause_disables_refresh_and_future_image_insertion,
        test_policy_cleanup_removes_only_marked_amazon_images,
    ]
    for test in tests:
        test()
    print(f"Amazon product-image insertion tests passed: {len(tests)}")
