"""Dead-man switch pings. An empty URL disables pinging (local and test)."""

from __future__ import annotations

import logging
import os
import urllib.request

logger = logging.getLogger(__name__)


def ping(url_env: str, suffix: str = "") -> None:
    """Ping the URL held in env var ``url_env``. Never raises: monitoring must not break jobs."""
    url = os.environ.get(url_env, "").strip()
    if not url:
        return
    if not url.startswith("https://"):
        logger.warning("heartbeat %s ignored: URL must be https", url_env)
        return
    # The URL is read from an env var and validated to start with `https://`
    # before reaching this call, so it cannot target `file://` or other local
    # schemes. Keep urllib (no extra dependency) and mark this line as an
    # accepted, audited risk.
    try:
        urllib.request.urlopen(url.rstrip("/") + suffix, timeout=10)  # noqa: S310  # nosemgrep  # nosec B310 # URL must start with https://
    except Exception:
        logger.warning("heartbeat ping failed for %s", url_env)
