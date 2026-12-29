from django.utils import timezone

DECISIONS = ('verified', 'not_verified')


def review_scan(scan, reviewer, decision, comment):
    """An inspector's sign-off: Verified (green tick) or Not verified (red dot), with a comment.
    Raises ValueError with a message the page can show. A review can be changed later
    (for example after a wrong click); the newest one is kept."""
    decision = (decision or '').strip()
    comment = (comment or '').strip()
    if scan.status != 'done':
        raise ValueError('Only a finished scan (status "done") can be reviewed.')
    if decision not in DECISIONS:
        raise ValueError('Please choose Verified (green tick) or Not verified (red dot).')
    if len(comment) > 1000:
        raise ValueError('The comment must be at most 1000 characters.')
    if decision == 'not_verified' and not comment:
        raise ValueError('Please write a short comment saying why this product is not verified.')
    scan.review_status = 'reviewed'
    scan.review_decision = decision
    scan.reviewed_by = reviewer
    scan.reviewed_at = timezone.now()
    scan.review_note = comment
    scan.save(update_fields=['review_status', 'review_decision', 'reviewed_by',
                             'reviewed_at', 'review_note'])
    return scan


def save_customer_comment(scan, text):
    text = (text or '').strip()
    if len(text) > 1000:
        raise ValueError('Your comment must be at most 1000 characters.')
    scan.customer_comment = text
    scan.customer_commented_at = timezone.now() if text else None
    scan.save(update_fields=['customer_comment', 'customer_commented_at'])
    return scan


def rename_product(scan, name):
    name = ' '.join((name or '').split())
    if len(name) < 2:
        raise ValueError('Please type the product name (at least 2 letters).')
    if len(name) > 200:
        raise ValueError('The product name must be at most 200 characters.')
    scan.product_name = name
    scan.save(update_fields=['product_name'])
    return scan


def delete_scan_files(scan):
    """Remove the photo files from disk (Django does not do this by itself)."""
    for photo in scan.images.all():
        if photo.image:
            photo.image.delete(save=False)
    if scan.image:
        scan.image.delete(save=False)


def remove_from_history(user, scan):
    """What "Delete" means:
      - your OWN product that no inspector has reviewed yet: really deleted (photos too) -> 'deleted'
      - anything else (a reviewed product, or a customer's product in an inspector's list):
        removed from YOUR lists only, the record stays for the inspector's reports -> 'hidden'
    """
    from .models import ScanHidden
    if scan.status in ('queued', 'processing'):
        raise ValueError('This product is still being checked. Please wait until it finishes.')
    if scan.uploaded_by_id == user.id and scan.review_status != 'reviewed':
        delete_scan_files(scan)
        scan.delete()
        return 'deleted'
    ScanHidden.objects.get_or_create(user=user, scan=scan)
    return 'hidden'
