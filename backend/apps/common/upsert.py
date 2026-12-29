"""Atomic counter upserts: ``INSERT ... ON DUPLICATE KEY UPDATE x = x + n``.

Read-modify-write loses updates when several Passenger workers run at once. This
single statement cannot. Used for daily stats and rate limits.
"""

from __future__ import annotations

from typing import Any

from django.db import connection, models


def _column(model: type[models.Model], name: str) -> str:
    field = model._meta.get_field(name)
    if not isinstance(field, models.Field) or field.column is None:
        raise ValueError(f"{model.__name__}.{name} is not a concrete column")
    return str(field.column)


def increment(model: type[models.Model], lookup: dict[str, Any], field: str, by: int = 1) -> None:
    """Add ``by`` to ``field`` on the row identified by ``lookup``, creating it if missing.

    ``lookup`` must cover the model's unique key (field names or ``<fk>_id`` attnames).
    Every other NOT NULL column needs ``db_default``: a Python-only ``default`` is not in
    the INSERT, and MySQL strict mode rejects the row.
    """
    opts = model._meta
    quote = connection.ops.quote_name
    columns: list[str] = []
    values: list[Any] = []
    for name, value in lookup.items():
        columns.append(quote(_column(model, name)))
        values.append(value)
    counter = quote(_column(model, field))
    columns.append(counter)
    values.append(by)
    placeholders = ", ".join(["%s"] * len(columns))
    sql = (
        f"INSERT INTO {quote(opts.db_table)} ({', '.join(columns)}) "  # noqa: S608 - identifiers are quoted model metadata  # nosec B608 # identifiers are quoted model metadata
        f"VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {counter} = {counter} + %s"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, [*values, by])
