from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0002_job_fulltext_search")]

    operations = [
        migrations.AddField(
            model_name="job",
            name="experience_level",
            field=models.CharField(
                blank=True,
                choices=[
                    ("junior", "Junior"),
                    ("senior", "Senior"),
                    ("lead", "Lead"),
                    ("unspecified", "Unspecified"),
                ],
                default="unspecified",
                max_length=20,
            ),
        ),
        migrations.AddIndex(
            model_name="job",
            index=models.Index(
                fields=["status", "experience_level", "posted_at"],
                name="job_status_exp_posted_idx",
            ),
        ),
    ]
