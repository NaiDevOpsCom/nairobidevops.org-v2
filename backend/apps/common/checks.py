"""System checks for the shared services in ``apps.common``."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.checks import CheckMessage, Error, Tags, register


@register(Tags.caches)
def check_cache_dir_is_private(**kwargs: Any) -> list[CheckMessage]:
    """The file cache must be a directory with mode 700, usable by the app user only.

    Django creates the directory with mode 700, but it does not correct one that
    already exists, for example one made by hand during server setup.
    """
    cache_dir = Path(settings.CACHE_DIR)
    try:
        info = cache_dir.stat()
    except FileNotFoundError:
        return []  # not created yet: the cache backend creates it with mode 700
    except OSError as exc:
        return [
            Error(
                f"The cache directory {cache_dir} cannot be inspected: {exc.strerror}.",
                hint="Check the path and the permissions of its parent directories.",
                id="common.E002",
            )
        ]
    if not stat.S_ISDIR(info.st_mode):
        return [Error(f"The cache path {cache_dir} is not a directory.", id="common.E003")]
    mode = stat.S_IMODE(info.st_mode)
    if mode != 0o700:
        return [
            Error(
                f"The cache directory {cache_dir} has mode {mode:o}; it must be 700.",
                hint=f"Run: chmod 700 {cache_dir}",
                id="common.E001",
            )
        ]
    return []
