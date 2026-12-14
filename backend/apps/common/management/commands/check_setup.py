"""Smoke command: proves cron wiring, shim, env loading and the database connection.

python manage.py check_setup
"""

from __future__ import annotations

from typing import Any

from django.db import connection

from apps.common.monitored import MonitoredCommand


class Command(MonitoredCommand):
    help = "Verify the database connection and strict SQL mode."
    heartbeat_env = "HC_URL_CHECK_SETUP"

    def run(self, *args: Any, **options: Any) -> dict[str, Any]:
        with connection.cursor() as cursor:
            cursor.execute("SELECT @@SESSION.sql_mode, @@character_set_connection")
            sql_mode, charset = cursor.fetchone()
        if "STRICT_TRANS_TABLES" not in sql_mode:
            raise RuntimeError(f"Strict SQL mode is NOT active: {sql_mode}")
        self.stdout.write(f"OK sql_mode={sql_mode} charset={charset}")
        return {"sql_mode": sql_mode, "charset": charset}
