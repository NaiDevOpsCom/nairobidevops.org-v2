"""Select settings by DJANGO_ENV: local (default), staging, production."""

import os

_env = os.environ.get("DJANGO_ENV", "local")

if _env == "local":
    from .local import *  # noqa: F403
elif _env in {"staging", "production"}:
    from .production import *  # noqa: F403
else:
    raise RuntimeError(f"Unknown DJANGO_ENV: {_env!r} (use local, staging or production)")
