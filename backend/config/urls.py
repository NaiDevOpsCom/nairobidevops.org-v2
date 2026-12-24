"""Root URLconf. Django sees paths WITHOUT the /job prefix (SCRIPT_NAME=/job).

Order matters: fixed routes first, the catch-all job slug route last, so the
reserved words (api, out, health, static, sitemap.xml) never become slugs.
"""

from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles.views import serve as serve_static
from django.urls import URLPattern, URLResolver, include, path, re_path

urlpatterns: list[URLPattern | URLResolver] = [
    path(f"{settings.ADMIN_PATH}/", admin.site.urls),
    path("", include("apps.catalog.urls")),
    # Later: api/ (L11), out/<id> (L12), sitemap.xml (L12), then <slug> LAST.
]

# Local dev only: serve_static returns 404 unless DEBUG is on. On the server Apache
# serves /job/static/* from the mount folder; locally the Vite proxy strips /job,
# so Django's StaticFilesHandler never matches prefixed STATIC_URL (/job/static/)
# against PATH_INFO (/static/...).
urlpatterns += [re_path(r"^static/(?P<path>.*)$", serve_static)]
