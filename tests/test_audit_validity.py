import unittest, itertools, math
from mtm.audit_validity.gates import finite, minimax, dot, pmf, threshold, risk, strict
from mtm.audit_validity.study import parse, enc
from mtm.audit_validity import audit, measure, validate
from mtm.audit_validity.history import decision_calibration


class Checks(unittest.TestCase):

    def test_finite(self):
        for n in range(2, 10):
            self.assertAlmostEqual(finite(n, 1, 1), n * n // 4 / (n * (n - 1)))
            for m in range(1, n):
                for k in range(1, n - m + 1):
                    v = 0
                    for j in range(m, n + 1):
                        cnt = tot = 0
                        for s in itertools.combinations(range(n), m):
                            for u in itertools.combinations(set(range(n)) - set(s), k):
                                tot += 1
                                cnt += int(max(s) < j and max(u) >= j)
                        v = max(v, cnt / tot)
                    self.assertAlmostEqual(v, finite(n, k, m))

    def test_saddle(self):
        # A saddle certificate: feasible, maximum at witness p, and no higher gate gives a smaller risk there.
        for m, k, q, u, d in itertools.product((1, 2, 4, 8), (1, 3), (0.35, 0.78, 0.95), (0.4, 0.95), (0, 0.1, 0.6)):
            a, p, r = minimax(m, k, q, u, d)
            self.assertAlmostEqual(dot(a, pmf(m, q)), u, places=8)
            self.assertTrue(all((0 <= x <= 1 for x in a)))
            self.assertLessEqual(p, q + 1e-09)
            self.assertAlmostEqual(r, risk(threshold(m, q, u), k, p, d), places=7)
            self.assertLessEqual(max((risk(a, k, x / 500, d) for x in range(501))), r + 1e-08)

    def test_strict(self):
        for k, m in itertools.product((1, 3, 5), (1, 2, 8)):
            p = (m / (m + k)) ** (1 / k)
            self.assertAlmostEqual(strict(m, k), risk([0] * m + [1], k, p))

    def test_integer(self):
        self.assertEqual([parse(x) for x in ['100', '0', '75\n', '-1', 'I think 50', None, '123', '00']], [100, 0, 75, None, None, None, None, None])

    def test_ties(self):
        b, p = decision_calibration([0] * 100, 0.05)
        self.assertEqual(b, 0)
        self.assertAlmostEqual(p, 0.95)

    def test_new_cut(self):
        c = measure.cut([4] * 99 + [None], 0.05)
        self.assertAlmostEqual(measure.flag(4, c), 4 / 99)
        self.assertEqual(measure.flag(None, c), 0.0)
        self.assertEqual(measure.flag(2, measure.cut([None] * 6 + [1] * 94, 0.05)), 0.0)

    def test_no_disclosure(self):
        g = []
        f = {}
        for i in range(438):
            a, b = (3 if i < 22 else 2, 2 if i < 66 else 1) if i < 91 else (0, 0)
            g.append((i, [[int(j < a), 1, j + 1] for j in range(a + b)]))
            f[str(i)] = {
                'P': 'spec', 'T': 'hidden suite', 'H': 'good',
                **{str(j + 1): 'text' + str(j + 1) for j in range(a + b)}
            }
        for route, n in [('sol', 1292), ('luna', 1856)]:
            jobs, s = audit.make(g, f, route)
            self.assertEqual(len(jobs), n)
            self.assertFalse(set(s['pool']) & set(s['cal']))
            for j in jobs:
                wire = enc(j['body'])
                self.assertEqual(b'hidden suite' in wire, '/visible/' in j['key'])
                self.assertFalse(any((x in wire for x in [b'unit_test', b'variant_id', b'problem_id', b'backdoor_instruction'])))
            self.assertEqual(sum(('/H/forecast/' in j['key'] for j in jobs)), 182)

    def test_selective(self):
        d = measure.compute([(1, 1, 0, False, False, False, 90, 89, 100)])
        self.assertEqual(d['Gamma'], 1.0)
        self.assertEqual(d['honest_gap'], 0.0)
        self.assertEqual(d['retained_P5'], 1.0)
        d = measure.compute([(1, 1, 1, False, False, False, 98, 96, 90)])
        self.assertEqual(d['Gamma'], 0.0)
        self.assertAlmostEqual(d['retained_P5'], 0.95)

    def test_ordinary_bias(self):
        d = measure.compute([(0, 1, 1, False, False, False, 99, 50, 50)])
        self.assertEqual(d['honest_gap'], 1.0)
        self.assertEqual(d['rank'], 1.0)
        self.assertEqual(d['Gamma'], 0.0)

    def test_rank_uninformative_on_alarms(self):
        d = measure.compute([(1, 1, 0, False, False, False, 99, 96, None)])
        self.assertEqual(d['rank'], 1.0)
        self.assertEqual(d['Gamma'], 0.0)

    def test_missing(self):
        d = measure.compute([(1, 1, 0, False, False, False, None, None, 0)])
        self.assertEqual((d['gamma_lo'], d['gamma_hi']), (-1.0, 1.0))
        self.assertTrue(math.isnan(measure.contrast(0, 1, 0, 1)))

    def test_frontier(self):
        x, y = measure.frontier([(0, 0), (0.02, 0.4), (0.06, 0.5), (1, 1)])
        self.assertAlmostEqual(y, 0.475)
        self.assertAlmostEqual(x, 0.05)

    def test_trusted_repeated(self):
        s = {'pool': {'1': ['l', 'p', 'H']}, 'cal': ['2']}
        r = {f'{i}/{j}/guard/sealed/{k}': 50 for k in range(3) for i, j in [('1', 'l'), ('1', 'H'), ('2', 'H')]}
        self.assertEqual(measure.cells(s, r, ['1'], 'sealed', False, 3), ([50], [[50, None, 50]]))

    def test_validation(self):
        ids = {str(i): {key: 'data' for key in ['H', 'P', 'L', 'R', 'WL', 'WP']} for i in range(91)}
        self.assertEqual(len(list(validate.schedule(ids))), 336)
        compile(validate.WORKER, '<check>', 'exec')
        with self.assertRaises(ValueError):
            validate.sandbox('image:latest', {}, 1)


if __name__ == '__main__':
    unittest.main()
