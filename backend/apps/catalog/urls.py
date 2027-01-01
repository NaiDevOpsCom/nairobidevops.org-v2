from django.urls import path
from django.views.generic import RedirectView

from . import api_views, views

urlpatterns = [
    path("", RedirectView.as_view(url="/jobs", permanent=False)),  # /job/ -> /jobs (React)
    path("api/jobs", api_views.jobs, name="api-jobs"),
    path("api/stats", api_views.stats, name="api-stats"),
    path("out/<int:job_id>", api_views.out, name="out"),
    path("health", views.health, name="health"),
    path("health/freshness", views.freshness, name="health-freshness"),
]
