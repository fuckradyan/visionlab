"""Local VisionLab backup and restore to a fresh isolated Docker instance. Python 3.11+."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import uuid
from datetime import datetime, timezone

DB = "ai-lab-db-1"
APP = "ai-lab-app-1"
TRAINER = "ai-lab-trainer-1"
NGINX = "ai-lab-nginx-1"
VOLUMES = {"data": "ai-lab_lab-data", "jobs": "ai-lab_experiments"}
FILES = ("postgres.dump", "data.tar", "jobs.tar")
IDLE = """
from pathlib import Path
import json,sys
states = [json.loads(p.read_bytes())['state'] for p in Path('/vision-jobs').glob('[0-9]*/*/*/status.json')]
print('Experiments:',len(states))
if set(states)-{'done','failed','cancelled'}: sys.exit('Active or invalid job')
"""
INVENTORY = """
from pathlib import Path
import hashlib,json
out={}
for p in sorted(Path('/snapshot').rglob('*')):
    if p.is_symlink(): raise RuntimeError("Unexpected symlink")
    if p.is_file():
        with p.open('rb') as f: out[str(p.relative_to('/snapshot'))]=hashlib.file_digest(f,'sha256').hexdigest()
print(json.dumps(out))
"""


def docker(*args, **kw):
    return subprocess.run(['docker', *args], check=True, **kw)


def output(*args):
    return docker(*args, stdout=subprocess.PIPE).stdout.decode().strip()


def checksum(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def sql(db, query):
    return output('exec', db, 'psql', '-XAt', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-c', query)


def records(db):
    # Compare canonical rows, including JSON coordinates. Only counts and digests leave the container.
    tables = sql(db, "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1").splitlines()
    queries = []
    for name in tables:
        if not name.replace('_', '').isalnum():
            raise ValueError('Unexpected table name')
        queries.append(f"""SELECT '{name}',count(*),encode(sha256(convert_to(
            coalesce(string_agg(h,'' order by h),''),'UTF8')),'hex')
            FROM (SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') h FROM "{name}" t) rows""")
    return {name: [int(count), digest] for name, count, digest in
            (line.split('|') for line in sql(db, ' UNION ALL '.join(queries)).splitlines())}


def inventory(volume, image):
    return json.loads(output('run', '--rm', '--network', 'none', '--user', '0',
                             '-v', volume + ':/snapshot:ro', '--entrypoint', 'python', image, '-c', INVENTORY))


def backup(parent):
    instances = json.loads(output('inspect', DB, APP, TRAINER, NGINX))
    if not all(c['State']['Running'] for c in instances):
        raise RuntimeError('Start the full ai-lab stack first')
    mounts = [{m['Destination']: m.get('Name') for m in c['Mounts']} for c in instances]
    if (mounts[0].get('/var/lib/postgresql/data') != 'ai-lab_lab-postgres'
            or mounts[1].get('/label-studio/data') != VOLUMES['data']
            or any(m.get('/vision-jobs') != VOLUMES['jobs'] for m in mounts[1:3])):
        raise RuntimeError('Unexpected mounts')
    images = dict(zip(('db', 'app', 'trainer', 'nginx'), (c['Image'] for c in instances)))
    docker('exec', TRAINER, 'python', '-c', IDLE)
    path = parent / datetime.now(timezone.utc).strftime('visionlab-%Y%m%dT%H%M%SZ')
    path.mkdir(parents=True, exist_ok=False)
    print('Backup:', path, flush=True)
    try:
        docker('stop', '-t', '30', NGINX, APP)
        docker('exec', TRAINER, 'python', '-c', IDLE)
        docker('stop', '-t', '15', TRAINER)
        with (path / FILES[0]).open('xb') as f:
            docker('exec', DB, 'pg_dump', '-U', 'postgres', '-Fc', 'postgres', stdout=f)
        tables = records(DB)
        files = {}
        for key, volume in VOLUMES.items():
            with (path / (key + '.tar')).open('xb') as f:
                docker('run', '--rm', '--network', 'none', '--user', '0', '-v', volume + ':/snapshot:ro',
                       '--entrypoint', 'tar', images['db'], '-C', '/snapshot', '-cf', '-', '.', stdout=f)
            files[key] = inventory(volume, images['trainer'])
    finally:
        docker('start', TRAINER, APP, NGINX)
    manifest = dict(version=1, images=images, tables=tables, files=files,
                    checksums={name: checksum(path / name) for name in FILES})
    (path / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    verify(path)


def verify(path):
    meta = json.loads((path / 'manifest.json').read_text(encoding='utf8'))
    if meta['version'] != 1 or any(checksum(path / n) != meta['checksums'][n] for n in FILES):
        raise RuntimeError('Invalid backup version or checksum')
    print('Verified:', len(meta['tables']), 'tables;', sum(map(len, meta['files'].values())), 'files')
    return meta

def restore(path, inventory_image=None):
    import re
    import tarfile
    start = time.monotonic()
    meta = verify(path)
    images = meta['images']
    # Data recovery only runs PostgreSQL/tar and a read-only Python file inventory.
    inventory_image = inventory_image or images['trainer']
    for image in (images['db'], inventory_image):
        if not re.fullmatch('sha256:[a-f0-9]{64}', image):
            raise ValueError('Expected local image ID')
        output('image', 'inspect', '-f', '{{.Id}}', image)
    for key in VOLUMES:
        with tarfile.open(path / (key + '.tar'), 'r:') as archive:
            for entry in archive:
                if entry.name.startswith('/') or '..' in entry.name.split('/') or not (entry.isfile() or entry.isdir()):
                    raise ValueError('Unsafe archive entry')
    prefix = 'vl-dr-' + uuid.uuid4().hex[:12]
    db = prefix + '-db'
    print('Isolated restore:', prefix, flush=True)
    for key in ('pg', *VOLUMES):
        output('volume', 'create', '--label', 'visionlab.restore=' + prefix, prefix + '-' + key)
    output('run', '-d', '--name', db, '--network', 'none', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
           '-v', prefix + '-pg:/var/lib/postgresql/data', images['db'])
    for _ in range(90):
        if subprocess.run(['docker', 'exec', db, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'],
                          stdout=subprocess.DEVNULL).returncode == 0:
            break
        time.sleep(1)
    else:
        raise TimeoutError(db)
    with (path / FILES[0]).open('rb') as f:
        docker('exec', '-i', db, 'pg_restore', '-U', 'postgres', '-d', 'postgres', '--single-transaction',
               '--exit-on-error', stdin=f)
    tables = records(db)
    if tables != meta['tables']:
        raise RuntimeError('Table contents differ: ' + str([k for k in set(tables) | set(meta['tables'])
                                                          if tables.get(k) != meta['tables'].get(k)]))
    for key in VOLUMES:
        volume = prefix + '-' + key
        with (path / (key + '.tar')).open('rb') as f:
            docker('run', '--rm', '-i', '--network', 'none', '--user', '0', '-v', volume + ':/snapshot',
                   '--entrypoint', 'tar', images['db'], '-C', '/snapshot', '-xpf', '-', stdin=f)
        if inventory(volume, inventory_image) != meta['files'][key]:
            raise RuntimeError('File contents differ: ' + key)
    print('Restored and compared all rows and files in %.1f s' % (time.monotonic() - start))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['backup', 'verify', 'restore'])
    parser.add_argument('path', type=Path)
    parser.add_argument('--inventory-image', help='Trusted local Python 3.11+ image ID for restore checks')
    args = parser.parse_args()
    if args.inventory_image:
        if args.action != 'restore':
            parser.error('--inventory-image is only supported for restore')
        restore(args.path.resolve(), args.inventory_image)
        raise SystemExit(0)
    globals()[args.action](args.path.resolve())

