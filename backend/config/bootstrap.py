"""Single shared bootstrap for manage.py, WSGI/Passenger and cron commands.

Does two things before Django starts, and nothing else:
1. Loads the env file (ENV_FILE, else ./.env.local) into os.environ without
   overriding variables that are already set.
2. Installs the PyMySQL shim so Django's MySQL backend accepts it.

Every entry point must call ``bootstrap()`` first.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip("'\"")
        os.environ.setdefault(key.strip(), value)


def _install_pymysql_shim() -> None:
    import pymysql

    # Django 5.2 checks mysqlclient's version; present PyMySQL as a new enough one.
    pymysql.version_info = (2, 2, 1, "final", 0)
    pymysql.install_as_MySQLdb()


def bootstrap() -> None:
    env_file = os.environ.get("ENV_FILE")
    _load_env_file(Path(env_file) if env_file else BASE_DIR / ".env.local")
    _install_pymysql_shim()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
