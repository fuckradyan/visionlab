"""Run via manage.py shell on a disposable clone named vl_migration_test only."""
import hashlib
import json
from django.db import connection, models
from django.db.migrations.executor import MigrationExecutor
from PIL import Image
from tasks.models import Task
from users.models import User
from visionlab.models import Course, DatasetImage
from visionlab.school import dashboard
from visionlab.policy import role


def snapshot():
    with connection.cursor() as cur:
        result = {}
        for table in ('project', 'task', 'task_completion', 'data_import_fileupload', 'visionlab_answer',
                      'visionlab_course', 'visionlab_course_groups', 'visionlab_course_students'):
            fields = "to_jsonb(t)"
            if table == 'visionlab_course':
                fields += " - 'small_sample' - 'imbalance' - 'parallel_limit'"
            cur.execute(f'SELECT ({fields})::text FROM "{table}" t ORDER BY t.id')
            digest = hashlib.sha256()
            for row, in cur:
                digest.update(row.encode() + b'\n')
            result[table] = (cur.rowcount, digest.hexdigest())
        return result


def check_projects():
    owner = User.objects.filter(active_organization__created_by_id=models.F('pk')).first()
    data = json.loads(dashboard(owner, role(owner)).content)
    assert len(data['projects']) == Course.objects.count() > 0
    count = 0
    for task in Task.objects.select_related('file_upload').exclude(file_upload=None):
        with task.file_upload.file.open('rb') as f, Image.open(f) as img:
            img.load()
        count += 1
    print('Courses and decoded images:', len(data['projects']), count)
    assert count > 0


with connection.cursor() as cur:
    cur.execute("SELECT current_database(), inet_server_addr()::text")
    if cur.fetchone() != ('vl_migration_test', '127.0.0.1/32') or connection.settings_dict['NAME'] != 'vl_migration_test':
        raise RuntimeError('Disposable migration database required')
before = snapshot()
print('Before:', {k:v[0] for k,v in before.items()})
check_projects()
MigrationExecutor(connection).migrate([('visionlab','0001_initial')])
assert 'visionlab_datasetimage' not in connection.introspection.table_names()
assert snapshot() == before
MigrationExecutor(connection).migrate([('visionlab','0002_dataset')])
assert snapshot() == before
assert not DatasetImage.objects.exists()
assert not Course.objects.exclude(small_sample=30, imbalance=3).exists()
target = [('visionlab', '0003_parallel_limit')]
MigrationExecutor(connection).migrate(target)
assert snapshot() == before
assert not Course.objects.exclude(parallel_limit=None).exists()
assert not MigrationExecutor(connection).migration_plan(target)
check_projects()
print('PASS: 0001 -> 0002 -> 0003, preserved legacy data, new defaults, no pending VisionLab migrations')

