from rest_framework import serializers

from compliance.categories import category_by_key
from compliance.health import grade_for_fields

from .models import Scan


class ScanSerializer(serializers.ModelSerializer):
    scan_id = serializers.IntegerField(source='id', read_only=True)
    batch_id = serializers.IntegerField(read_only=True)
    image_url = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField()
    uploaded_by = serializers.SerializerMethodField()
    score = serializers.SerializerMethodField()
    review = serializers.SerializerMethodField()
    health = serializers.SerializerMethodField()
    ai = serializers.SerializerMethodField()

    class Meta:
        model = Scan
        fields = [
            'scan_id',
            'batch_id',
            'status',
            'image_url',
            'images',
            'uploaded_by',
            'created_at',
            'product_name',
            'barcode',
            'category',
            'score',
            'extracted_fields',
            'compliance_result',
            'review',
            'customer_comment',
            'customer_commented_at',
            'health',
            'ai',
        ]

    def get_image_url(self, obj):
        return obj.image.url if obj.image else None

    def get_images(self, obj):
        urls = [photo.image.url for photo in obj.images.all()]
        return urls or ([obj.image.url] if obj.image else [])

    def get_uploaded_by(self, obj):
        user = obj.uploaded_by
        return {'user_id': user.username, 'name': user.name, 'role': user.role}

    def get_score(self, obj):
        if obj.score is not None:
            return obj.score
        return (obj.compliance_result or {}).get('score')

    def get_review(self, obj):
        reviewer = obj.reviewed_by
        return {
            'status': obj.review_status,
            'decision': obj.review_decision or None,   # 'verified' | 'not_verified' | None
            'comment': obj.review_note,
            'review_note': obj.review_note,             # older name, kept for older pages
            'reviewed_by': reviewer.username if reviewer else None,
            'reviewed_by_name': reviewer.name if reviewer else None,
            'reviewed_at': obj.reviewed_at,
        }

    def get_ai(self, obj):
        """What the AI model said (None when it was not used)."""
        a = obj.ai_analysis or None
        if not a or not a.get('available'):
            return None
        keys = ('is_food', 'food_confidence', 'reason', 'product_name', 'brand', 'category', 'applied', 'notes')
        data = {k: a.get(k) for k in keys}
        found = category_by_key(a.get('category'))
        data['category_label'] = found[1] if found else ''
        return data

    def get_health(self, obj):
        """Nutrition grade A-E worked out from the label (None when not enough was read)."""
        try:
            return grade_for_fields(obj.extracted_fields)
        except Exception:
            return None
