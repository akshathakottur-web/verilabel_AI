from django.urls import path

from .views import ReportView

urlpatterns = [
    path('scans/<int:scan_id>/report/', ReportView.as_view()),
]
