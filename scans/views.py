
import os
from functools import partial

from django.db import transaction
from PIL import Image
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from pipeline.tasks import process_scan

from .models import Scan, ScanHidden, ScanImage
from .permissions import can_view_scan
from .serializers import ScanSerializer
from .services import remove_from_history, rename_product, save_customer_comment

ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png'}
MAX_FILE_MB = 10
MAX_PHOTOS_PER_PRODUCT = 4


def check_image(upload):
    """Returns a problem message, or None if the file is fine."""
    extension = os.path.splitext(upload.name)[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        return f'{upload.name}: only JPG or PNG photos are allowed.'
    if upload.size > MAX_FILE_MB * 1024 * 1024:
        return f'{upload.name}: the file is larger than {MAX_FILE_MB} MB.'
    try:
        Image.open(upload).verify()
    except Exception:
        return f'{upload.name}: this file is not a valid image.'
    finally:
        upload.seek(0)
    return None


class ScanListCreateView(APIView):
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        scans = Scan.objects.filter(uploaded_by=request.user).select_related(
            'uploaded_by', 'reviewed_by'
        ).prefetch_related('images').exclude(hidden_by__user=request.user)
        return Response(ScanSerializer(scans, many=True).data)

    def post(self, request):
        # Customers and inspectors both upload ONE product with 1 to 4 photos.
        return self.upload_single(request)

    def upload_single(self, request):
        # One product, 1 to 4 photos (front, back, side...). The field is "images"; the old
        # single-photo field "image" still works.
        files = request.FILES.getlist('images') or request.FILES.getlist('image')
        if not files:
            return Response(
                {'error': 'Please add at least one photo of the product.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(files) > MAX_PHOTOS_PER_PRODUCT:
            return Response(
                {'error': f'You can add at most {MAX_PHOTOS_PER_PRODUCT} photos of one product.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for upload in files:
            problem = check_image(upload)
            if problem:
                return Response({'error': problem}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            scan = Scan.objects.create(uploaded_by=request.user, image=files[0])
            # The first photo is already saved as Scan.image, so point at that file.
            ScanImage.objects.create(scan=scan, image=scan.image.name, position=0)
            for position, upload in enumerate(files[1:], start=1):
                ScanImage.objects.create(scan=scan, image=upload, position=position)
            transaction.on_commit(partial(process_scan.delay, scan.id))
        return Response(
            {'scan_id': scan.id, 'status': scan.status, 'photo_count': len(files)},
            status=status.HTTP_201_CREATED,
        )


class ScanDetailView(APIView):
    def get(self, request, scan_id):
        scan = (
            Scan.objects.select_related('uploaded_by', 'reviewed_by')
            .prefetch_related('images')
            .filter(id=scan_id)
            .first()
        )
        if scan is None or not can_view_scan(request.user, scan):
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        if ScanHidden.objects.filter(user=request.user, scan=scan).exists():
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(ScanSerializer(scan).data)

    def delete(self, request, scan_id):
        """Delete from my history (see scans.services.remove_from_history)."""
        if request.user.role == 'admin':
            return Response({'error': 'Admins cannot delete scans here.'}, status=status.HTTP_403_FORBIDDEN)
        scan = Scan.objects.select_related('uploaded_by').prefetch_related('images').filter(id=scan_id).first()
        if scan is None or not can_view_scan(request.user, scan):
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            result = remove_from_history(request.user, scan)
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'result': result})


class ClearHistoryView(APIView):
    """POST /api/scans/clear/ {"scope": ...}
    customer:  scope "history"      -> all my finished products
    inspector: scope "mine"         -> all my own checks
               scope "submissions"  -> customer products I have already reviewed (never the waiting ones)"""

    def post(self, request):
        role, scope = request.user.role, request.data.get('scope')
        if role == 'customer' and scope == 'history':
            scans = Scan.objects.filter(uploaded_by=request.user)
        elif role == 'inspector' and scope == 'mine':
            scans = Scan.objects.filter(uploaded_by=request.user)
        elif role == 'inspector' and scope == 'submissions':
            scans = Scan.objects.filter(uploaded_by__role='customer', review_status='reviewed')
        else:
            return Response({'error': 'Nothing to clear for this request.'}, status=status.HTTP_400_BAD_REQUEST)
        scans = (scans.exclude(status__in=('queued', 'processing')).exclude(hidden_by__user=request.user)
                 .select_related('uploaded_by').prefetch_related('images'))
        counts = {'deleted': 0, 'hidden': 0}
        for scan in list(scans):
            counts[remove_from_history(request.user, scan)] += 1
        return Response(counts)


def owned_scan(request, scan_id):
    """The signed-in user's own scan, or None."""
    return (Scan.objects.select_related('uploaded_by', 'reviewed_by')
            .prefetch_related('images')
            .filter(id=scan_id, uploaded_by=request.user).first())


class ScanCommentView(APIView):
    """POST /api/scans/<id>/comment/  {"comment": "..."}  - the customer's own comment on a product."""

    def post(self, request, scan_id):
        if request.user.role != 'customer':
            return Response({'error': 'Only customers can leave a comment here.'},
                            status=status.HTTP_403_FORBIDDEN)
        scan = owned_scan(request, scan_id)
        if scan is None:
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            save_customer_comment(scan, request.data.get('comment'))
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ScanSerializer(scan).data)


class ScanNameView(APIView):
    """POST /api/scans/<id>/name/  {"product_name": "..."}  - the owner corrects the product name."""

    def post(self, request, scan_id):
        scan = owned_scan(request, scan_id)
        if scan is None:
            return Response({'error': 'Scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            rename_product(scan, request.data.get('product_name'))
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ScanSerializer(scan).data)
