from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ('projects', '0039_project_title_max_length'),
        ('tasks', '0066_annotation_locked_answers'),
        ('organizations', '0008_organization_token_expires_at'),
        ('users', '__first__'),
    ]
    operations = [
        migrations.CreateModel(
            name='Teacher',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('organization', models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')),
                ('user', models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')),
            ],
            options={'unique_together': {('organization', 'user')}},
        ),
        migrations.CreateModel(
            name='Cohort',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('organization', models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')),
                ('owner', models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')),
                ('title', models.CharField(max_length=100)),
                ('students', models.ManyToManyField('users.User', blank=True, related_name='+')),
            ],
            options={'unique_together': {('organization', 'owner', 'title')}},
        ),
        migrations.CreateModel(
            name='Course',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('project', models.OneToOneField('projects.Project', on_delete=models.CASCADE, related_name='classroom')),
                ('kind', models.PositiveSmallIntegerField()),
                ('labels', models.JSONField()),
                ('groups', models.ManyToManyField('visionlab.Cohort', blank=True, related_name='+')),
                ('students', models.ManyToManyField('users.User', blank=True, related_name='+')),
                ('archived', models.BooleanField(default=False)),
                ('epochs', models.PositiveSmallIntegerField(default=20)),
                ('channels', models.PositiveSmallIntegerField(default=64)),
                ('blocks', models.PositiveSmallIntegerField(default=4)),
                ('template', models.JSONField(default=dict)),
            ],
        ),
        migrations.CreateModel(
            name='Answer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('task', models.ForeignKey('tasks.Task', on_delete=models.CASCADE, related_name='+')),
                ('student', models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')),
                ('result', models.JSONField()),
                ('updated', models.DateTimeField(auto_now=True)),
            ],
            options={'unique_together': {('task', 'student')}},
        ),
        migrations.CreateModel(
            name='SchoolEvent',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('organization', models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')),
                ('actor', models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')),
                ('action', models.CharField(max_length=50)),
                ('details', models.JSONField(default=dict)),
                ('created', models.DateTimeField(auto_now_add=True)),
            ],
        ),
    ]
