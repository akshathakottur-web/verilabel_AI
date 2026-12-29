from django.urls import path

from .views import (ClearHistoryView, ScanCommentView, ScanDetailView, ScanListCreateView,
                    ScanNameView)

urlpatterns = [
    path('', ScanListCreateView.as_view()),
    path('clear/', ClearHistoryView.as_view()),
    path('<int:scan_id>/', ScanDetailView.as_view()),
    path('<int:scan_id>/comment/', ScanCommentView.as_view()),
    path('<int:scan_id>/name/', ScanNameView.as_view()),
]
