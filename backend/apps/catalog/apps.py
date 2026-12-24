from importlib import import_module

from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "apps.catalog"

    def ready(self) -> None:
        import_module("apps.catalog.signals")  # connects the cache invalidation
