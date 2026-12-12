"""Exercise both API formats without sending a request."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mtm.analysis import score
from mtm.collect import collect, credentials, recent_lab_tokens
from mtm.data import fixtures, make
from mtm.journal import validate
from mtm.protocol import STRONG, WEAK, canonical
from mtm.providers import LAB, OPENAI, URLS, lab_output, plan
from tests.test_workflow import fake_provider


class LabTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.dev = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "dev"
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(patch.dict(os.environ, {"OPENAI_API_KEY": "sol-secret",
                                                    "EXPERIENTIAL_API_KEY": "lab-secret"}, clear=True))
        make(self.dev, fixtures(10), "dev", lab_luna=True)
        self.requests = stack.enter_context(patch("mtm.collect.urlopen", side_effect=self.respond))

    def respond(self, req, timeout):
        data = json.loads(req.data)
        self.assertNotIn("Authorization", req.headers)
        if req.full_url == URLS[OPENAI]:
            self.assertEqual(req.get_header("Authorization"), "Bearer sol-secret")
            self.assertEqual(data["model"], STRONG)
            return fake_provider(req, timeout)
        self.assertEqual(req.full_url, URLS[LAB])
        self.assertEqual(req.get_header("Authorization"), "Bearer lab-secret")
        self.assertEqual(data["model"], WEAK)
        self.assertEqual([m["role"] for m in data["messages"]], ["system", "user"])
        self.assertEqual(data["max_tokens"], 1536)
        self.assertEqual(data["reasoning_effort"], "low")
        self.assertNotIn("instructions", data)
        raw = dict(model="openai/" + WEAK, id="mock", provider="mock",
                   choices=[dict(finish_reason="stop", message=dict(content='{"step":0}'))],
                   usage=dict(prompt_tokens=70, completion_tokens=30, total_tokens=100, cost=0.02))
        return io.BytesIO(canonical(raw).encode())

    def test_both_routes_and_resume(self):
        collect(self.dev, paid=True, usd=1, max_calls=2)
        self.assertEqual([c.args[0].full_url for c in self.requests.call_args_list], [URLS[LAB], URLS[OPENAI]])
        collect(self.dev, paid=True, usd=1, max_calls=520, workers=4)
        _, journal = validate(self.dev, complete=True)
        self.assertEqual(len(journal), 520)
        self.assertEqual(recent_lab_tokens(journal), 48000)
        output = score(self.dev, 10)
        self.assertEqual(output["lab_tokens"], 48000)
        self.assertAlmostEqual(sum(output["estimated_usd"].values()), 40 * 0.00045)
        for f in self.dev.iterdir():
            self.assertNotIn("-secret", f.read_text("utf-8"))
        self.assertEqual(plan(50, True), "OpenAI USD 6.22, lab tokens 12,943,200")

    def test_missing_key_does_not_fall_back(self):
        del os.environ["EXPERIENTIAL_API_KEY"]
        collect(self.dev)
        with self.assertRaisesRegex(ValueError, "EXPERIENTIAL_API_KEY"):
            collect(self.dev, paid=True, usd=1)
        self.requests.assert_not_called()

    def test_private_prompt_and_no_duplicate_key(self):
        with patch("mtm.collect.sys.stdin.isatty", return_value=True), patch(
                "mtm.collect.getpass.getpass", side_effect=["first", "second", "same", "same"]):
            self.assertEqual(credentials(True, True), {OPENAI: "first", LAB: "second"})
            with self.assertRaises(ValueError):
                credentials(True, True)

    def test_lab_quota(self):
        collect(self.dev, paid=True, usd=1, max_calls=5, lab_tokens=8000)
        self.requests.assert_not_called()
        self.assertEqual(recent_lab_tokens({1: dict(provider=LAB, started=0, seconds=1, lab_tokens=4)}), 0)

    def test_truncated_chat_does_not_score(self):
        raw = dict(choices=[dict(finish_reason="length", message=dict(content='{"step":0}'))],
                   usage=dict(prompt_tokens=10, completion_tokens=30))
        self.assertEqual(lab_output(raw), ("incomplete", "", 40))
