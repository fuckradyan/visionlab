from django.db import models


class Teacher(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    user = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')

    class Meta:
        unique_together = [('organization', 'user')]


class Cohort(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    owner = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')
    title = models.CharField(max_length=100)
    students = models.ManyToManyField('users.User', blank=True, related_name='+')

    class Meta:
        unique_together = [('organization', 'owner', 'title')]


class Course(models.Model):
    project = models.OneToOneField('projects.Project', on_delete=models.CASCADE, related_name='classroom')
    kind = models.PositiveSmallIntegerField()
    labels = models.JSONField()
    groups = models.ManyToManyField('visionlab.Cohort', blank=True, related_name='+')
    students = models.ManyToManyField('users.User', blank=True, related_name='+')
    archived = models.BooleanField(default=False)
    parallel_limit = models.PositiveSmallIntegerField(null=True, blank=True)
    epochs = models.PositiveSmallIntegerField(default=20)
    channels = models.PositiveSmallIntegerField(default=64)
    blocks = models.PositiveSmallIntegerField(default=4)
    template = models.JSONField(default=dict)
    small_sample = models.PositiveSmallIntegerField(default=30)
    imbalance = models.PositiveSmallIntegerField(default=3)


class DatasetImage(models.Model):
    task = models.OneToOneField("tasks.Task", on_delete=models.CASCADE, related_name="vision_image")
    name = models.CharField(max_length=255)
    digest = models.CharField(max_length=64, blank=True)
    pixels = models.CharField(max_length=64, blank=True)
    size = models.PositiveIntegerField(default=0)
    excluded = models.BooleanField(default=False)


class Answer(models.Model):
    task = models.ForeignKey('tasks.Task', on_delete=models.CASCADE, related_name='+')
    student = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')
    result = models.JSONField()
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('task', 'student')]


class SchoolEvent(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    actor = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='+')
    action = models.CharField(max_length=50)
    details = models.JSONField(default=dict)
    created = models.DateTimeField(auto_now_add=True)
