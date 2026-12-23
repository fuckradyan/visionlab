"""Bounded load test for the disposable Shapes QA fixture on visionlab-qa-1222_default."""
import concurrent.futures as cf
import json
import math
import os
import threading
import time

import requests

BASE = 'http://nginx:8085'
SCHOOL = BASE + '/visionlab/school/'
NAMES = ['anna', 'boris'] + ['load%02d' % i for i in range(10)]


def login(name):
    s = requests.Session()
    url = BASE + '/user/login/'
    s.get(url, timeout=15).raise_for_status()
    key = next(k for k in s.cookies.keys() if 'csrf' in k.lower())
    r = s.post(url, data=dict(email=name+'@example.test', password=os.environ['VL_QA_PASSWORD'],
                              csrfmiddlewaretoken=s.cookies[key]), timeout=15, allow_redirects=False)
    if r.status_code != 302:
        raise RuntimeError('Test login failed')
    s.headers.update({'X-CSRFToken': s.cookies[key]})
    data = s.get(SCHOOL, timeout=15).json()
    assert data['email'] == name+'@example.test' and data['role'] == 'student'
    p, = [project for project in data['projects'] if project['title'] == 'Shapes QA']
    assert p['title'] == 'Shapes QA' and len(p['tasks']) == 32
    return s, p


def measure(sessions, rounds, training, duration=None):
    barrier = threading.Barrier(len(sessions), timeout=15)

    def simulate(pair):
        s, p = pair
        pid = p['id']
        results = []
        barrier.wait()
        for i in range(rounds):
            if duration and i >= 4 and time.perf_counter() - begin >= duration:
                break
            index = i % 4
            task = p['tasks'][(i // 4) % 32]
            url = [SCHOOL, BASE + f'/visionlab/projects/{pid}/experiments/',
                   SCHOOL + f'{pid}/images/{task}/', SCHOOL][index]
            body = None if index != 3 else dict(action='answer', project=pid, task=task,
                result=[{'type':'choices','value':{'choices':['Blue' if (i // 4) % 2 == 0 else 'Red']}}])
            start = time.perf_counter()
            try:
                r = s.request('POST' if body else 'GET', url, json=body, timeout=15, allow_redirects=False)
                assert r.status_code == 200, r.status_code
                if index == 2:
                    assert r.content.startswith(b'\x89PNG')
                else:
                    assert ('projects', 'runs', '', 'ok')[index] in r.json()
                error = None
            except Exception as exc:
                error = type(exc).__name__ + str(exc)[:50]
            results.append((index, (time.perf_counter()-start)*1000, error))
        return results

    begin = time.perf_counter()
    with cf.ThreadPoolExecutor(len(sessions)) as pool:
        rows = sum(pool.map(simulate, sessions), [])
    elapsed = time.perf_counter() - begin
    errors = [e for _, _, e in rows if e]
    def percentile(values, q):
        return round(sorted(values)[math.ceil(len(values)*q)-1], 1)
    times = [ms for _, ms, _ in rows]
    print(json.dumps(dict(users=len(sessions), training=training, requests=len(rows), errors=len(errors),
        seconds=round(elapsed, 2), rps=round(len(rows)/elapsed, 1), p50=percentile(times,.5),
        p95=percentile(times,.95), p99=percentile(times,.99), max_ms=round(max(times),1),
        p95_by_route={label:percentile([ms for j,ms,_ in rows if j==i],.95)
                      for i,label in enumerate(['dashboard','experiments','image','save'])})), flush=True)
    if errors:
        raise RuntimeError(errors[:3])


if __name__ == '__main__':
    sessions = [login(n) for n in NAMES]
    if os.environ.get('VL_QA_SOAK') == '1':
        measure(sessions, 1200, False, duration=60)
        raise SystemExit(0)
    for count in (1, 4, 12):
        measure(sessions[:count], 32, False)
    s, p = sessions[0]
    url = BASE + '/visionlab/projects/%s/experiments/' % p['id']
    r = s.post(url, json=dict(source='project',task=0,widths=[128]*4,epochs=50,activation='ReLU'),timeout=15)
    assert r.status_code == 202, r.status_code
    rid = r.json()['runs'][0]['id']
    for _ in range(150):
        run = s.get(url,timeout=15).json()['runs'][0]
        if run['state'] == 'running' and run.get('metrics'):
            break
        time.sleep(.1)
    assert run['id'] == rid and run['state'] == 'running'
    print('Epochs before:',len(run['metrics']),flush=True)
    measure(sessions, 32, True)
    for i in range(120):
        run = s.get(url,timeout=15).json()['runs'][0]
        if i == 0:
            print('Epochs after:',len(run['metrics']),flush=True)
        if run['state'] in ('done','cancelled','failed'):
            break
        time.sleep(.5)
    assert run['id'] == rid and run['state']=='done' and len(run['metrics'])==50
    print('PASS: 50 epochs, attempts:',run['attempt'])

