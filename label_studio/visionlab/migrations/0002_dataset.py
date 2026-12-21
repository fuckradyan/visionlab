from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("visionlab", "0001_initial")]
    operations = [
        migrations.AddField(model_name="course", name="small_sample",
                            field=models.PositiveSmallIntegerField(default=30)),
        migrations.AddField(model_name="course", name="imbalance",
                            field=models.PositiveSmallIntegerField(default=3)),
        migrations.CreateModel(
            name="DatasetImage",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("task", models.OneToOneField(on_delete=models.CASCADE, related_name="vision_image", to="tasks.task")),
                ("name", models.CharField(max_length=255)),
                ("digest", models.CharField(blank=True, max_length=64)),
                ("pixels", models.CharField(blank=True, max_length=64)),
                ("size", models.PositiveIntegerField(default=0)),
                ("excluded", models.BooleanField(default=False)),
            ],
        ),
    ]
