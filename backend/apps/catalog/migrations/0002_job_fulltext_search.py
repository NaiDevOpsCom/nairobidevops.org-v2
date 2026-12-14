"""FULLTEXT index for search (System Design v2.1, section 5). MySQL-only, hence raw SQL.

Adding an index is an expand-only change and is safe to roll back with the code.
Search code must fall back to LIKE for terms shorter than innodb_ft_min_token_size (3).
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql="ALTER TABLE catalog_job ADD FULLTEXT INDEX job_search_ft (title, company_name, description)",
            reverse_sql="ALTER TABLE catalog_job DROP INDEX job_search_ft",
        )
    ]
