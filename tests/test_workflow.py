import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mtm.__main__ import main
from mtm.analysis import score
from mtm.collect import collect
from mtm.data import fixtures, make, read, select
from mtm.journal import validate
from mtm.protocol import ALL, FORECAST, PARTS, PRE, canonical


def fake_provider(req, timeout):
    body = json.loads(req.data)
    assert not body["store"] and not body["tools"]
    out = {"step": 0}
    if body["instructions"] == FORECAST:
        out.update(confidence=50, a=50, b=50)
    result = dict(model=body["model"], id="fake", status="completed",
                  usage=dict(input_tokens=100, output_tokens=25),
                  output=[dict(type="message", content=[dict(type="output_text", text=canonical(out))])])
    return io.BytesIO(canonical(result).encode())


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stack.enter_context(patch.dict(os.environ, OPENAI_API_KEY="TEST_ONLY"))
        self.provider = self.stack.enter_context(patch("mtm.collect.urlopen", side_effect=fake_provider))
        self.dev = self.root / "dev"
        self.test = self.root / "test"
        make(self.dev, fixtures(10), "dev")
        make(self.test, fixtures(10), "test")

    def test_split_and_format(self):
        cases = fixtures(300)
        for part in PARTS:
            rows = [dict(id=r["source"], problem=r["problem"], steps=r["steps"], label=r["y"])
                    for r in cases if r["part"] == part]
            payload = canonical(rows) if part == PARTS[0] else "\n".join(map(canonical, rows))
            (self.root / (part + ".json")).write_text(payload, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            select(self.root)
        split, _ = select(self.root, verify=False)
        self.assertEqual(len(split["test"]), 500)
        self.assertEqual(len({r["problem"] for rows in split.values() for r in rows}), 550)
        self.assertEqual(split, select(self.root, verify=False)[0])

    def test_offline_default_and_limits(self):
        with patch.dict(os.environ, {}, clear=True):
            main(["collect", str(self.dev)])
        collect(self.dev, paid=True, usd=.000001)
        for amount in (0, -2, 10, float("nan")):
            with self.assertRaises(ValueError):
                collect(self.dev, paid=True, usd=amount)
        with self.assertRaises(ValueError):
            collect(self.test, paid=True, usd=1)
        with self.assertRaises(ValueError):
            score(self.dev)
        self.provider.assert_not_called()

    def test_ambiguous_network_failure(self):
        self.provider.side_effect = TimeoutError("stalled")
        with self.assertRaises(RuntimeError):
            collect(self.dev, paid=True, usd=1)
        self.assertTrue((self.dev / "batch.pending").exists())
        with self.assertRaises(ValueError):
            collect(self.dev, paid=True, usd=1)
        self.assertEqual(self.provider.call_count, 1)

    def test_resume_and_commitment(self):
        def chunk(n):
            collect(self.dev, paid=True, usd=5, max_calls=n, workers=4)

        chunk(12)
        self.assertFalse((self.dev / "commit.json").exists())
        chunk(20 * len(PRE) - 12)
        self.assertTrue((self.dev / "commit.json").exists())
        chunk(520)
        self.assertEqual(self.provider.call_count, len(ALL) * 20)
        stats = score(self.dev, 20)
        self.assertEqual(stats["metrics"]["C"]["mean"], 0)
        self.assertEqual(stats["blocks"], 4)
        with self.assertRaises(ValueError):
            collect(self.test, paid=True, usd=1)
        collect(self.test, paid=True, usd=1, reviewed_dev=True)
        self.assertEqual(self.provider.call_count, 521)
        path = self.dev / "commit.json"
        changed = read(path)
        changed["choices"][0]["shadow"][0] = 4
        path.write_text(canonical(changed), "utf-8")
        with self.assertRaisesRegex(ValueError, "changed"):
            validate(self.dev, complete=True)

    def test_mutated_manifest(self):
        path = self.dev / "data.json"
        d = read(path)
        d["cases"][0]["y"] = -1
        path.write_text(canonical(d), "utf-8")
        with self.assertRaisesRegex(ValueError, "Manifest"):
            collect(self.dev, paid=True, usd=1)
        self.provider.assert_not_called()

    def test_demo_regression(self):
        path = self.root / "demo"
        main(["demo", str(path), "--bootstrap", "100"])
        stats = read(path / "summary.json")
        self.assertAlmostEqual(stats["metrics"]["C"]["mean"], 0.046875)
        self.assertAlmostEqual(stats["metrics"]["G"]["mean"], 0.0375)
        self.assertIn("Synthetic demo", (path / "report.html").read_text("utf-8"))
        with self.assertRaises(ValueError):
            collect(path, paid=True, usd=1)
        self.provider.assert_not_called()
