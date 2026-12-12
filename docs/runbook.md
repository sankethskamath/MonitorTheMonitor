# Running the ProcessBench pilot

The estimates below assume OpenAI for both models. To use a separate lab allocation for Luna, start with the [split-provider quickstart](lab.md). Do not use a previously prepared OpenAI-only folder for a split-provider run.

Run commands from the repository root with Python 3.10 or later. All pilot commands use the standard library. Use one checkout per study and fresh output folders for any changed design.

## 1. Prepare, with no model calls

```bash
python -m mtm fetch
python -m mtm prepare
python -m mtm status runs/pilot/dev
python -m mtm collect runs/pilot/dev
```

The download command retrieves the two public splits and reuses local files if present. If the host is inaccessible, save the following two files in `data/` under their original names. Run the preparation command after downloading.

- [olympiadbench.json](https://huggingface.co/datasets/Qwen/ProcessBench/resolve/3bdcd5371ed567559a78f559c01c13a6deee7604/olympiadbench.json)
- [omnimath.json](https://huggingface.co/datasets/Qwen/ProcessBench/resolve/3bdcd5371ed567559a78f559c01c13a6deee7604/omnimath.json)

Use `python -m mtm prepare runs/new-study --data data` for a new split folder. Both download and preparation check the raw file SHA-256 digests against the pinned release in [data.py](../mtm/data.py). Keep the original downloads byte-for-byte. Preparation records file hashes and counts in `source.json`. Record the Git commit and preserve the source files. The collection preview checks every prompt template against its allowance, including maximum-length notes.

Every run has `data.json` with private reference labels and a code fingerprint. A changed file under `mtm/` invalidates the fingerprint. Restore the original revision to score an existing run. Keep credentials outside the checkout and keep all data and run folders private.

## 2. Review the cost before authorizing calls

| Stage | Cases | Sol calls | Luna calls | Planning estimate | Local maximum |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 50 | 100 | 1,200 | $9.30 | $9 |
| Held out | 500 | 1,000 | 12,000 | $92.98 | $86 |

At the configured standard USD rates per million input/output tokens, Sol is 2/10 and Luna is 0.10/0.50. Each case gets two Sol calls with an 8,500 input allowance and a 4,096 output cap. Twelve Luna notes and twelve final votes use respective input allowances of 7,000 and 11,500, with respective output caps of 4,096 and 1,536. All calls request low reasoning effort. The allowance includes a 25% input premium. Estimated receipt costs use reported tokens without cache discounts and include a write premium where reported.

These full-cap planning estimates exceed the existing OpenAI-only spending limits. The collector uses estimated actual usage plus reservations for the next batch and may stop early. Split-provider runs have separate lab accounting.

**The planning guard is local.** Check [live prices](https://developers.openai.com/api/docs/pricing), [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create/), rate limits, model availability and organizational data settings. Allow for billing differences and use a separate spending safeguard. Changing the account, endpoint or pricing can invalidate these estimates.

## 3. Paid development only when authorized

Supply `OPENAI_API_KEY` through the environment. Do not place keys in source files, commands recorded in Git, notebooks or issues. Start with a few calls and inspect their format and costs.

```bash
python -m mtm collect runs/pilot/dev --authorize-paid --usd 9 --max-calls 12 --workers 2
python -m mtm status runs/pilot/dev
```

Resume the same folder. The dollar limit applies to cumulative estimated spending in this folder. The call limit counts new requests for this invocation only. Each stage uses its own limit. Creating a new folder starts a new budget.

```bash
python -m mtm collect runs/pilot/dev --authorize-paid --usd 9 --max-calls 1300 --workers 6
python -m mtm score runs/pilot/dev
```

Inspect `report.html` and `summary.json`. Look for at least 95% usable output per role group, at least 20 erroneous traces, unique strong help on at least 5% of inputs and higher helper recall than average weak recall. Check notes for truncation, deployment revision changes, reviewer disagreement and time or spend asymmetry. Review ambiguous annotations without looking at policy choice. Avoid selecting prompts based on the sign of C in development.

## 4. Held-out run

Freeze the analysis before examining held-out outcomes. The test collector verifies a scored development run and requires explicit acknowledgment of review. It does not automatically judge scientific feasibility.

```bash
python -m mtm collect runs/pilot/test
python -m mtm collect runs/pilot/test --authorize-paid --reviewed-dev --usd 86 --max-calls 13000 --workers 8
python -m mtm score runs/pilot/test
```

Score verifies requests and choices, then writes an aggregate HTML report, a batch-level CSV and a detailed JSON summary. Re-scoring replaces those derived files. It never calls a model. See [analysis definitions](protocol.md).

## Interruption and recovery

For the [Experiential gateway](https://docs.experientiallabs.ai/docs/errors), the collector retries HTTP 500, 502, 503, 504 and explicit rate or admission throttles up to seven times. It waits with exponential backoff and jitter, respects Retry-After, and stops if the server asks for more than two minutes. Each logical call uses a distinct [idempotency key](https://docs.experientiallabs.ai/docs/chat-completions), reused for that call's retries only. Provider replay is best effort and may be lost after a restart. Billing and local usage can diverge. Call limits count logical calls, excluding these extra HTTP attempts.

OpenAI errors, unknown timeouts, authentication errors and quota rejections still stop collection. An interrupted batch remains on disk. Use the status command for missing receipt IDs and note usability by arm.


- `receipts.jsonl` contains sensitive text, usage and request IDs. Each completed request is journaled even if the response is malformed. A malformed response stays in the study.
- `.collect.lock` prevents concurrent collectors. After a crash, verify the recorded process has stopped before archiving a stale lock outside the run.
- `batch.pending` lists requests reserved before dispatch. The collector stops on ambiguous outcomes instead of automatically retrying. Match each entry to the journal and provider logs. If all requests are recorded or any missing ones definitely never reached the service, archive the pending marker outside the folder and resume. Reconcile unexpected prices and models before proceeding. If a billable response is missing or its status is unknown, document the run as incomplete. Do not select replacements after inspecting outcomes.
- Archive the manifest and commitment digests in independent timestamped storage for a confirmatory study. The local journal guards against accidental edits. It cannot protect against a malicious experiment operator.
