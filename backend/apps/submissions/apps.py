from importlib import import_module

from django.apps import AppConfig


class SubmissionsConfig(AppConfig):
    name = "apps.submissions"

    def ready(self) -> None:
        import_module("apps.submissions.receivers")
