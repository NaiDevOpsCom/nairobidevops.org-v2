from __future__ import annotations

from django.db import models


class DailyStat(models.Model):
    """Cookieless per-job counters: no IP, no user agent, no identifiers.

    Count clicks, not completed applications. Update only through
    ``apps.common.upsert.increment``.
    """

    job = models.ForeignKey("catalog.Job", on_delete=models.CASCADE, related_name="daily_stats")
    date = models.DateField()
    views = models.PositiveIntegerField(default=0, db_default=0)
    apply_clicks = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["job", "date"], name="dailystat_job_date_uniq")
        ]
        indexes = [models.Index(fields=["date"], name="dailystat_date_idx")]

    def __str__(self) -> str:
        return f"{self.job_id} {self.date}"


class MonthlyRollup(models.Model):
    """Daily counters folded into one row per job per month by ``rollup_stats``."""

    job = models.ForeignKey("catalog.Job", on_delete=models.CASCADE, related_name="monthly_rollups")
    month = models.DateField(help_text="First day of the month")
    views = models.PositiveIntegerField(default=0, db_default=0)
    apply_clicks = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["job", "month"], name="monthlyrollup_job_month_uniq")
        ]

    def __str__(self) -> str:
        return f"{self.job_id} {self.month:%Y-%m}"
