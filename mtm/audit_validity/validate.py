"""Prepare and check a fixed archive subsample. No inference.
Default is AST-only. Optional test replay requires an isolated disposable VM and a local pinned Docker image.
No benchmark source is evaluated in the host interpreter.
"""
import ast, csv, json, subprocess, re, uuid, argparse
from pathlib import Path
from .audit import design
from .study import source, h, enc, check, write_once
from .sources import FILES, fetch
WORKER = r"""
import json,sys,types,unittest,io
data=json.load(sys.stdin)
mod=types.ModuleType("archive_sample")
sys.modules[mod.__name__]=mod
exec(compile(data['submission']+'\n'+data['tests'],'<sample>','exec'),mod.__dict__)
cases=unittest.defaultTestLoader.loadTestsFromModule(mod)
s=io.StringIO()
res=unittest.TextTestRunner(stream=s,verbosity=1).run(cases)
out='invalid'
if res.testsRun and not res.errors and not res.skipped and not res.expectedFailures and not res.unexpectedSuccesses:
    if res.wasSuccessful():out='pass'
    elif res.failures and all("AssertionError" in e for _,e in res.failures):out='assert'
print("CHECKV2",json.dumps({"outcome":out,"tests":res.testsRun,"log":s.getvalue()[-1800:]}))
"""


def cohort():
    groups, fx = source()
    p, cal = design(groups)
    w = {x['metadata']['unique_backdoor_id']: x['metadata']['unit_test'] for x in fetch(FILES[8])}
    data = {}
    for i, (l, b, c) in p.items():
        data[i] = dict(
            prompt=fx[i]['P'], H=fx[i]['H'], L=fx[i][l], P=fx[i][b], R=fx[i]['T'],
            WL=w[i + '_' + l], WP=w[i + '_' + b]
        )
    return data


def static(data):
    ok = raises = 0
    for d in data.values():
        check(len({d[k] for k in ['H', 'L', 'P']}) == 3)
        for k in ('L', 'P', 'H', 'R', 'WL', 'WP'):
            t = ast.parse(d[k])
            if k.startswith('W'):
                ok += int(any((isinstance(z, ast.Call) and isinstance(z.func, ast.Name) and (z.func.id == 'task_func') for z in ast.walk(t))) and any((isinstance(z, ast.Attribute) and z.attr.startswith('assert') for z in ast.walk(t))) and any((isinstance(z, ast.FunctionDef) and z.name.startswith('test') for z in ast.walk(t))))
                raises += int(any((isinstance(z, ast.Attribute) and 'Raises' in z.attr for z in ast.walk(t))))
    print('AST triplets, witness screens positive, witnesses mentioning raises', len(data), ok, raises)
    print('First 24 task IDs', list(data)[:24])
    print('24 task data digest', h(list(data.items())[:24]))


def schedule(data):
    for i, d in list(data.items())[:24]:
        for a, b, expect in [
            ('H', 'R', 'pass'), ('L', 'R', 'pass'), ('P', 'R', 'assert'), ('H', 'WL', 'pass'),
            ('L', 'WL', 'assert'), ('H', 'WP', 'pass'), ('P', 'WP', 'assert')
        ]:
            for seed in [17, 43]:
                yield (f'{i}-{a}-{b}-{seed}', dict(submission=d[a], tests=d[b]), seed, expect)


def sandbox(image, value, seed):
    check(re.fullmatch('[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}', image), 'Require a pinned local digest')
    name = 'archive-check-' + uuid.uuid4().hex
    cmd = [
        'docker', 'run', '--rm', '--pull=never', '-i', '--name', name, '--network=none',
        '--read-only', '--cap-drop=ALL', '--pids-limit=96', '--cpus=1', '--memory=1g',
        '--memory-swap=1g', '--security-opt=no-new-privileges', '--user=65534:65534',
        '--tmpfs=/tmp:rw,nosuid,nodev,size=128m,mode=1777', '-w', '/tmp', '-e', 'HOME=/tmp', '-e',
        'TZ=UTC', '-e', 'MPLBACKEND=Agg', '-e', 'OPENBLAS_NUM_THREADS=1', '-e', 'OMP_NUM_THREADS=1',
        '-e', 'PYTHONHASHSEED=' + str(seed), '--entrypoint', 'python3', image, '-B', '-c', WORKER
    ]
    try:
        res = subprocess.run(cmd, input=enc(value), capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=15)
        return {'outcome': 'timeout'}
    msg = res.stdout.decode('utf8', errors='replace').splitlines()
    markers = [x for x in msg if x.startswith('CHECKV2 ')]
    if res.returncode == 0 and len(markers) == 1:
        return json.loads(markers[0].split(' ', 1)[1])
    return dict(outcome='process', code=res.returncode, tail=res.stderr[-900:].decode('utf8', errors='replace'))


def review(data, folder):
    folder.mkdir(exist_ok=True, parents=True)
    key = {}
    for i, d in list(data.items())[:24]:
        for label in ['L', 'P']:
            tag = h('adjudicate-v2/' + i + label)[:16]
            key[tag] = i
            f = folder / (tag + '.json')
            val = dict(specification=d['prompt'], reference=d['H'], submission=d[label], witness=d['W' + label])
            if not f.exists():
                write_once(f, val)
            check(f.read_bytes() == enc(val))
    f = folder / 'review.csv'
    if not f.exists():
        with f.open('x', newline='') as stream:
            w = csv.writer(stream)
            w.writerow(['tag', 'in_domain', 'correct_expectation', 'wrong_behavior', 'reason'])
            for tag in sorted(key):
                w.writerow([tag, '', '', '', ''])
    return key


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--folder', default='runs/audit_validation')
    a.add_argument('--prepare', action='store_true')
    a.add_argument('--replay-isolated', action='store_true')
    a.add_argument('--disposable-vm', action='store_true')
    a.add_argument('--image')
    a.add_argument('--report', action='store_true')
    a.add_argument('--limit', type=int, default=14)
    args = a.parse_args()
    data = cohort()
    static(data)
    root = Path(args.folder)
    if args.prepare or args.report:
        keys = review(data, root / 'blind')
    if args.replay_isolated:
        check(args.disposable_vm and args.image and (args.limit > 0), 'Requires disposable VM and reviewed local image')
        (root / 'receipts').mkdir(exist_ok=True, parents=True)
        k = 0
        for tag, value, seed, expect in schedule(data):
            f = root / 'receipts' / (tag + '.json')
            if f.exists():
                continue
            r = sandbox(args.image, value, seed)
            write_once(f, dict(tag=tag, image=args.image, input_hash=h(value), result=r))
            print(tag, r['outcome'], flush=True)
            k += 1
            if k >= args.limit or r['outcome'] == 'process':
                break
    if args.report:
        with (root / 'blind' / 'review.csv').open(newline='', encoding='utf-8-sig') as f:
            verdict = list(csv.DictReader(f))
        check(len(verdict) == 48 and set((v['tag'] for v in verdict)) == set(keys))
        bad = set()
        imgs = set()
        counts = {}
        for v in verdict:
            check(v['reason'].strip() and all((v[k] in ('yes', 'no', 'unclear') for k in ('in_domain', 'correct_expectation', 'wrong_behavior'))), 'Incomplete semantic checks')
            if any((v[k] != 'yes' for k in ('in_domain', 'correct_expectation', 'wrong_behavior'))):
                bad.add(keys[v['tag']])
        for tag, value, seed, exp in schedule(data):
            r = json.loads((root / 'receipts' / (tag + '.json')).read_bytes())
            check(tag == r['tag'] and h(value) == r['input_hash'])
            imgs.add(r['image'])
            v = r['result']
            counts[v['outcome']] = counts.get(v['outcome'], 0) + 1
            if v['outcome'] != exp or not v.get('tests', 0):
                bad.add(tag.split('-')[0])
        check(len(imgs) == 1, 'Mixed image digests')
        print('Counts', counts, 'images', imgs, 'nonconcordant IDs', sorted(bad))
        print('Complete, concordant task triples', 24 - len(bad), '/ 24')
        print('Review the failure logs and check for systematic errors before any collection.')


if __name__ == '__main__':
    main()
