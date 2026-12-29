
import os
import uuid

from django.conf import settings
from django.db import models


class Batch(models.Model):
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='batches'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Batch {self.id}'


def scan_image_path(instance, filename):
    """Random file name, so an uploaded photo cannot be found by guessing its original name."""
    return 'scans/' + uuid.uuid4().hex + os.path.splitext(filename)[1].lower()


class Scan(models.Model):
    STATUS_CHOICES = [
        ('queued', 'Queued'),
        ('processing', 'Processing'),
        ('done', 'Done'),
        ('failed', 'Failed'),
        ('low_quality', 'Low quality'),
        ('not_food', 'Not a food product'),
    ]
    REVIEW_CHOICES = [
        ('pending', 'Pending'),
        ('reviewed', 'Reviewed'),
    ]

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='scans'
    )
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.SET_NULL, related_name='scans'
    )
    image = models.ImageField(upload_to=scan_image_path)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='queued')
    created_at = models.DateTimeField(auto_now_add=True)

    product_name = models.CharField(max_length=200, blank=True)
    vision_result = models.JSONField(null=True, blank=True)
    extracted_fields = models.JSONField(null=True, blank=True)
    compliance_result = models.JSONField(null=True, blank=True)
    score = models.IntegerField(null=True, blank=True)
    verdict = models.CharField(max_length=20, blank=True)
    error_message = models.TextField(blank=True)

    review_status = models.CharField(max_length=20, choices=REVIEW_CHOICES, default='pending')
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='reviewed_scans'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)
    # The inspector's decision: 'verified' (green tick) or 'not_verified' (red dot). review_note
    # holds the inspector's comment.
    review_decision = models.CharField(max_length=20, blank=True, default='')
    # What the customer wrote about this product (a comment / review).
    customer_comment = models.TextField(blank=True, default='')
    customer_commented_at = models.DateTimeField(null=True, blank=True)
    # The product's barcode number, read from the photos (used to find alternatives).
    barcode = models.CharField(max_length=20, blank=True, default='')
    # What the AI model (Groq) said about the photos, and the product type it chose.
    ai_analysis = models.JSONField(null=True, blank=True)
    category = models.CharField(max_length=30, blank=True, default='')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Scan {self.id} ({self.status})'


class ScanImage(models.Model):
    """One photo of a product. A Scan (one product) has 1 to 4 of them: front, back, side...
    Scan.image stays as the first photo, so older code and old scans keep working."""
    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to=scan_image_path)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']

    def __str__(self):
        return f'Photo {self.position + 1} of scan {self.scan_id}'


class ScanHidden(models.Model):
    """A user removed this scan from THEIR OWN lists. The scan itself stays (for example an
    inspector's review that is part of a daily report)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='hidden_scans')
    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name='hidden_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('user', 'scan')]
