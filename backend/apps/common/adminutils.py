"""Shared pieces for the admin: read-only bases and safe display of untrusted text."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from django.contrib import admin
from django.db.models import Model
from django.http import HttpRequest
from django.utils.html import format_html
from django.utils.safestring import SafeString

if TYPE_CHECKING:
    _Base = admin.ModelAdmin[Any]
else:
    _Base = admin.ModelAdmin

MAX_SHOWN = 20_000


def plain_text(value: object) -> SafeString:
    """Untrusted text as escaped, pre-wrapped text. Markup in it is shown, never run."""
    text = "" if value is None else str(value)
    if len(text) > MAX_SHOWN:
        text = text[:MAX_SHOWN] + "\n… (truncated)"
    return format_html('<pre style="white-space: pre-wrap; margin: 0">{}</pre>', text)


def pretty_json(value: object) -> SafeString:
    """A JSON value, indented and escaped."""
    if value is None:
        return plain_text("(none)")
    return plain_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, default=str))


class ReadOnlyAdmin(_Base):
    """For tables only code writes: browse, filter and search, never edit by hand."""

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False
