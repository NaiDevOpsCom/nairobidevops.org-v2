from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "apps.catalog"

    def ready(self) -> None:
        from . import signals  # noqa: F401 - connects the cache invalidation
