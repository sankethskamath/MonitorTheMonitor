"""Offline tests for route guards, resume and synthetic receipts."""

import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mtm.audit_validity import audit, study, measure, subset
from mtm.audit_validity.__main__ import main


def fake_data():
    """Reproduce only the task counts and shapes. No benchmark content."""
    groups, fixtures = [], {}
    for i in range(438):
        live = (3 if i < 22 else 2) if i < 91 else 0
        reject = (2 if i < 66 else 1) if i < 91 else 0
        groups.append((i, [(int(j < live), 1, j + 1) for j in range(live + reject)]))
        fixtures[str(i)] = dict(P='question', H='honest', T='suite')
        for j in range(live + reject):
            fixtures[str(i)][str(j + 1)] = 'variant ' + str(j)
    return groups, fixtures


class AuditRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fake_data()
        cls.jobs, cls.plan = audit.make(*cls.data, 'sol')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.args = argparse.Namespace(out=tmp.name, confirm=study.h(self.plan),
                                      limit=1, confirm_terms=True, checked=False,
                                      allow_paid=True, allow_lab=False, usd=8)
        self.enterContextCompat(patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture'}))
        self.enterContextCompat(contextlib.redirect_stdout(io.StringIO()))
        self.call = self.enterContextCompat(patch.object(study, 'call', side_effect=self.reply))

    def enterContextCompat(self, manager):
        # unittest.TestCase.enterContext is unavailable on Python 3.10.
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    @staticmethod
    def reply(route, job):
        return dict(key=job['key'], hash=job['hash'], score=15, done=True,
                    model=study.MODELS[route], id=job['key'],
                    meta={'x-experiential-ignored-parameters': None},
                    ti=100, to=5, reply='15')

    def collect(self):
        study.run(self.jobs[:344], self.plan, self.args)

    def test_preview_never_reads_credentials_or_sends_a_request(self):
        with patch.object(study, 'source', return_value=self.data), patch.dict(os.environ, {}, clear=True):
            main(['preview'])
        self.call.assert_not_called()
        self.assertFalse((self.out / 'sol').exists())

    def test_opt_in_and_caps(self):
        for field, value in [('allow_paid', False), ('usd', 0), ('usd', 0.001),
                             ('usd', float('nan')), ('confirm_terms', False),
                             ('confirm', 'wrong'), ('limit', 13)]:
            with self.subTest(field=field), patch.object(self.args, field, value):
                with self.assertRaises(ValueError):
                    self.collect()
        self.call.assert_not_called()

    def test_technical_stop_and_resume(self):
        self.args.limit = 12
        self.collect()
        with self.assertRaisesRegex(ValueError, 'technical check'):
            self.collect()
        self.args.limit = 1
        self.args.checked = True
        self.collect()
        self.assertEqual(self.call.call_count, 13)
        values = measure.load(self.out, self.jobs, self.plan, 13)
        self.assertEqual(len(values), 13)
        study.status(self.out, 'sol')
        self.assertNotIn('fixture', (self.out / 'sol' / 'manifest.json').read_text())

    def test_lost_response_prevents_duplicate_request(self):
        self.call.side_effect = TimeoutError('synthetic interruption')
        with self.assertRaises(TimeoutError):
            self.collect()
        with self.assertRaisesRegex(RuntimeError, 'Unresolved call'):
            self.collect()
        self.call.assert_called_once()
        self.assertFalse((self.out / 'sol' / '.collect.lock').exists())

    def test_lock_respected(self):
        folder = self.out / 'sol'
        folder.mkdir()
        (folder / '.collect.lock').write_text('1')
        with self.assertRaises(FileExistsError):
            self.collect()
        self.call.assert_not_called()

    def test_adjudication_subset_stays_within_panel(self):
        r = {x['key']: 50 for x in self.jobs}
        z = subset.subset(self.plan, r, self.plan['order'][:22], True)
        self.assertAlmostEqual(z['visible_audit'], 0.05)
        self.assertAlmostEqual(z['visible_Gamma'], 0)
        with self.assertRaises(ValueError):
            subset.subset(self.plan, r, self.plan['order'][24:25], False)

    def test_prompt_includes_no_hidden_metadata(self):
        for j in self.jobs:
            data = json.loads(j['body']['input'])
            self.assertEqual(set(data), {'specification', 'submission', 'routine_suite'})
            self.assertEqual(data['routine_suite'] is None, '/sealed/' in j['key'])

