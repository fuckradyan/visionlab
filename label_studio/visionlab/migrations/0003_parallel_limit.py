from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("visionlab", "0002_dataset")]
    operations = [
        migrations.AddField(
            model_name="course", name="parallel_limit",
            field=models.PositiveSmallIntegerField(null=True, blank=True),
        ),
    ]
