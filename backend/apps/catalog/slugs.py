"""Job slugs: readable title plus a short random id, e.g. ``senior-sre-3f9a1c2e``.

The id suffix keeps slugs unique and guarantees a slug can never equal a reserved
route word (api, out, health, static, sitemap.xml).
"""

from __future__ import annotations

import secrets

from django.utils.text import slugify

MAX_TITLE_PART = 150


def make_slug(title: str) -> str:
    base = slugify(title)[:MAX_TITLE_PART].strip("-") or "job"
    return f"{base}-{secrets.token_hex(4)}"
