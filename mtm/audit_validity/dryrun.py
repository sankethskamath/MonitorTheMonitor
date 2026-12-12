"""Integration check with a fake transport. Public input downloads only, no API key used."""
import os, io, sys, random, json, contextlib, tempfile, unittest.mock as mock
from pathlib import Path
from . import audit, measure, study
rng = random.Random(222)


class Reply:

    def __init__(self, req):
        self.headers = {}
        s = json.loads(req.data)
        self.body = {'model': s['model'], 'id': str(rng.random())}
        digit = str(rng.randint(0, 100))
        if 'messages' in s:
            self.body.update(usage={'prompt_tokens': 882, 'completion_tokens': 255}, choices=[{'message': {'content': digit}, 'finish_reason': 'stop'}])
        else:
            self.body.update(
                usage={'input_tokens': 992, 'output_tokens': 384}, status='completed',
                output=[{'type': 'message', 'content': [{'type': 'output_text', 'text': digit}]}]
            )

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        return json.dumps(self.body).encode()


def main():
    raw = study.source()
    with tempfile.TemporaryDirectory() as td, mock.patch.object(audit, 'source', return_value=raw), mock.patch.object(measure, 'source', return_value=raw):
        for route in ['luna', 'sol']:
            jobs, s = audit.make(*raw, route)
            base = [
                'audit.py', route, '--out', td, '--collect',
                '--allow-paid' if route == 'sol' else '--allow-lab', '--label-check',
                '--confirm-terms', '--confirm', study.h(s), '--usd', '65'
            ]
            with mock.patch.object(study, 'check_luna'), mock.patch.dict(os.environ, {study.KEYS[route]: 'TEST'}), mock.patch('urllib.request.urlopen', side_effect=lambda r, **kw: Reply(r)) as conn, contextlib.redirect_stdout(io.StringIO()):
                with mock.patch.object(sys, 'argv', base + ['--limit', '12']):
                    audit.main()
                assert conn.call_count == 12
                base += ['--checked', '--limit', '2000', '--reviewed-core']
                for stage, n in audit.STAGES.items():
                    if n > len(jobs):
                        break
                    with mock.patch.object(sys, 'argv', base + ['--through', stage]):
                        audit.main()
                    assert conn.call_count == n
                    measure.load(td, jobs, s, n)
                with mock.patch.object(sys, 'argv', base + ['--through', 'forecast' if route == 'sol' else 'repeat']):
                    audit.main()
                assert conn.call_count == len(jobs)
            print('Mock transport and restart OK', route, len(jobs), flush=True)
        cd = Path(td) / 'curves.csv'
        for phase in ('start', 'repeat'):
            with mock.patch.object(sys, 'argv', ['measure.py', '--through', phase, '--out', td, '--curves', str(cd)]), contextlib.redirect_stdout(io.StringIO()) as out:
                measure.main()
            assert 'Guard comparison' in out.getvalue()
            if phase == 'repeat':
                assert 'delta_Gamma' in out.getvalue()
                assert len(cd.read_text().splitlines()) == 2449
            print('Scoring and paired bootstrap OK', phase, flush=True)


if __name__ == '__main__':
    main()
