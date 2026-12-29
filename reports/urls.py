from django.urls import path

from .views import AlternativesView, InspectorReportView, InspectorSummaryView, ReportView

urlpatterns = [
    path('scans/<int:scan_id>/report/', ReportView.as_view()),
    path('scans/<int:scan_id>/alternatives/', AlternativesView.as_view()),
    path('inspector/report/', InspectorReportView.as_view()),
    path('inspector/summary/', InspectorSummaryView.as_view()),
]
