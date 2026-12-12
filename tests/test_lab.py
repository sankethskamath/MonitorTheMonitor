"""Exercise both API formats without sending a request."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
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
        is_vote = "Optional note" in data["messages"][1]["content"]
        self.assertEqual(data["max_tokens"], 1536 if is_vote else 4096)
        self.assertTrue(req.get_header("Idempotency-key"))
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
        self.assertEqual(plan(50, True), "OpenAI USD 6.22, lab tokens 14,479,200")
        ids = [j["retry_id"] for j in journal.values() if j["provider"] == LAB]
        self.assertEqual(len(set(ids)), 480)

    @staticmethod
    def failure(status, code="", after="0"):
        body = io.BytesIO(canonical({"error": {"code": code}}).encode())
        return HTTPError(URLS[LAB], status, "Mock failure", {"Retry-After": after}, body)

    @patch("mtm.collect.time.sleep")
    def test_transient_lab_error_reuses_one_key_and_records_once(self, sleep):
        errors = [self.failure(503, after="5"), self.failure(429, "rate_limit_exceeded")]
        sent = []

        def intermittent(req, timeout):
            sent.append((req.get_header("Idempotency-key"), req.data))
            if errors:
                raise errors.pop(0)
            return self.respond(req, timeout)

        self.requests.side_effect = intermittent
        collect(self.dev, paid=True, usd=1, max_calls=1)
        self.assertEqual(len(sent), 3)
        self.assertEqual(len(set(sent)), 1)
        self.assertGreaterEqual(sleep.call_args_list[0].args[0], 5)
        _, journal = validate(self.dev)
        self.assertEqual(len(journal), 1)
        self.assertEqual(journal[0, "A0n"]["retried_statuses"], [503, 429])
        self.assertEqual(recent_lab_tokens(journal), 100)
        self.assertFalse((self.dev / "batch.pending").exists())

    @patch("mtm.collect.time.sleep")
    def test_persistent_failure_keeps_pending_and_other_receipt(self, sleep):
        def mixed(req, timeout):
            if req.full_url == URLS[LAB]:
                raise self.failure(503)
            return self.respond(req, timeout)

        self.requests.side_effect = mixed
        with self.assertRaisesRegex(RuntimeError, "experiential 0/A0n"):
            collect(self.dev, paid=True, usd=1, max_calls=2, workers=2)
        self.assertEqual(sleep.call_count, 7)
        self.assertGreaterEqual(sum(c.args[0] for c in sleep.call_args_list), 30)
        self.assertTrue((self.dev / "batch.pending").exists())
        self.assertEqual(set(validate(self.dev)[1]), {(0, "P")})

    @patch("mtm.collect.time.sleep")
    def test_quota_rejection_is_not_retried(self, sleep):
        self.requests.side_effect = self.failure(429, "insufficient_quota")
        with self.assertRaises(RuntimeError):
            collect(self.dev, paid=True, usd=1, max_calls=1)
        self.assertEqual(self.requests.call_count, 1)
        sleep.assert_not_called()

    @patch("mtm.collect.time.sleep")
    def test_openai_error_is_not_retried(self, sleep):
        collect(self.dev, paid=True, usd=1, max_calls=1)
        self.requests.side_effect = HTTPError(URLS[OPENAI], 503, "mock", {}, io.BytesIO())
        with self.assertRaisesRegex(RuntimeError, "openai 0/P"):
            collect(self.dev, paid=True, usd=1, max_calls=1)
        sleep.assert_not_called()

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
