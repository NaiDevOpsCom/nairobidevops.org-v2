from pathlib import Path
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def isolated_cache(settings: Any, tmp_path: Path) -> Path:
    """Give every test its own empty file cache, so no test sees another's entries."""
    cache_dir = tmp_path / "cache"
    settings.CACHE_DIR = cache_dir
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": str(cache_dir),
            "TIMEOUT": 600,
            "OPTIONS": {"MAX_ENTRIES": 5000, "CULL_FREQUENCY": 3},
        }
    }
    return cache_dir
