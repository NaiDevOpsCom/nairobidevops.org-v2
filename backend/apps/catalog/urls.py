from django.conf import settings
from django.urls import path
from django.views.generic import RedirectView

from . import stub_api, views

urlpatterns = [
    path("", RedirectView.as_view(url="/jobs", permanent=False)),  # /job/ -> /jobs (React)
    path("health", views.health, name="health"),
    path("health/freshness", views.freshness, name="health-freshness"),
]

# TEMPORARY stubs, replaced in L11/L12 (see stub_api.py). Local development has
# them on; staging and production must opt in with JOBS_API_STUB_ENABLED=true.
if settings.JOBS_API_STUB_ENABLED:
    urlpatterns += [
        path("api/jobs", stub_api.jobs, name="api-jobs"),
        path("out/<int:job_id>", stub_api.out, name="out"),
    ]
