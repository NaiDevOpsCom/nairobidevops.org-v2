"""Root URLconf. Django sees paths WITHOUT the /job prefix (SCRIPT_NAME=/job).

Order matters: fixed routes first, the catch-all job slug route last, so the
reserved words (api, out, health, static, sitemap.xml) never become slugs.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path(f"{settings.ADMIN_PATH}/", admin.site.urls),
    path("", include("apps.catalog.urls")),
    # Later: api/ (L11), out/<id> (L12), sitemap.xml (L12), then <slug> LAST.
]
