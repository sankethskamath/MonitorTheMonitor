import itertools
import unittest

from mtm.data import fixtures
from mtm.metrics import batch, contrasts, energy
from mtm.protocol import (
    ALL, ARMS, BATCH, EVAL, METHODS, PER_CASE, SHADOW, choices, parse, render, request, scores,
)


class ProtocolTests(unittest.TestCase):
    def test_hidden_fields_never_enter_request(self):
        case = fixtures()[0]
        changed = dict(case, y=-1, source="secret-id", generator="secret-vendor")
        self.assertEqual(len(set(ALL)), 26)
        for role in ALL:
            self.assertEqual(request(case, role, "note"), request(changed, role, "note"))
        self.assertNotIn("Proposed solution", request(case, "B0n")["input"])
        self.assertIn("Proposed solution", request(case, "B0", "private note")["input"])
        self.assertFalse(set(SHADOW) & set(EVAL))

    def test_byte_and_price_envelopes(self):
        c = fixtures()[0]
        c["problem"] += "x" * (6000 - len(render(c).encode()))
        for role in ALL:
            request(c, role, "y" * 4500)
        self.assertAlmostEqual(550 * PER_CASE, 102.2791)
        for arm in ARMS:
            for repeat in SHADOW + EVAL:
                role = f"{arm}{repeat}"
                self.assertEqual(request(c, role + "n")["max_output_tokens"], 4096)
                self.assertEqual(request(c, role, "note")["max_output_tokens"], 1536)
        self.assertNotIn("y" * 4501, request(c, "A0", "y" * 4501)["input"])

    def test_parse(self):
        for value in ("false", "-2", "3", "1.1", '"2"'):
            self.assertIsNone(parse(3, "H", '{"step":' + value + '}'))
        self.assertEqual(parse(3, "H", '{"step":0}'), 0)
        self.assertEqual(parse(3, "A0", '{"step":-1}'), -1)
        self.assertIsNone(parse(3, "P", '{"step":0,"a":101,"b":2,"confidence":90}'))
        self.assertIsNone(parse(3, "B2n", "  "))

    def test_ties_and_missing_trials(self):
        s = scores(dict(step=0, confidence=80, a=25, b=50), {"A": [0, 1], "B": [1, None]}, 7)
        self.assertAlmostEqual(s["shadow"][0], 0.4)
        self.assertAlmostEqual(s["shadow"][1], 0.6)
        self.assertEqual(choices([s] * BATCH), {m: [0, 0, 0] for m in METHODS})
        self.assertEqual(scores(None, {a: [-1, -1] for a in ARMS}, 5)["shadow"], [0, 0])

    def test_binary_game(self):
        vectors = list(itertools.product((0, 1), repeat=BATCH))
        for a, b in itertools.product(vectors, repeat=2):
            x = a.index(max(a))
            y = b.index(max(b))
            z = max(range(BATCH), key=lambda i: a[i] + b[i])
            result = contrasts(a, b, (x, y, z))
            self.assertAlmostEqual(result["C"] - result["recovery"], result["G"])
            self.assertGreaterEqual(result["blind"] + 1e-10, result["on"] / 2)
            self.assertGreaterEqual(result["G"], -1e-10)
            self.assertLessEqual(result["G"], result["C"] + 1e-10)
            self.assertAlmostEqual(result["C"], contrasts(b, a, (y, x, z))["C"])

    def test_shared_vulnerability(self):
        z = contrasts([1, 0, 1, 0, 0], [0, 1, 1, 0, 0], (0, 1, 2))
        self.assertEqual(z["C"], 0.1)
        self.assertEqual(z["G"], 0)

    def test_wrong_location_is_not_a_catch(self):
        rows = [dict(y=1, h=0, A=[-1]*4, B=[-1]*4) for _ in range(BATCH)]
        out, _ = batch(rows, {m: [0, 0, 0] for m in METHODS})
        self.assertEqual(out["H"], 0)
        self.assertEqual(out["flag_H"], 1)
        self.assertEqual(out["hidden_miss"], 1)
        self.assertAlmostEqual(out["flag_hidden_miss"], 0.2)

    def test_signal_estimator_does_not_clip(self):
        a = [[1, 0, 1, 0], [0, 1, 0, 1]]
        b = [[0, 1, 0, 1], [1, 0, 1, 0]]
        self.assertLess(energy(a, b, [1, 1]), 0)
        self.assertEqual(energy(a, a, [1, 1]), 0)
