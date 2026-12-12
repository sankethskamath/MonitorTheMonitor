# Sol through OpenAI, Luna through Experiential

Use this setup when your lab supplies Luna separately from your OpenAI account. Use Python 3.10+ from the repository root. No packages are required.

| Model | Calls per development case | Endpoint | Key |
| --- | ---: | --- | --- |
| gpt-6.2-sol | 2 | https://api.openai.com/v1/responses | OPENAI_API_KEY |
| gpt-6-luna | 24 | https://api.experientiallabs.ai/v1/chat/completions | EXPERIENTIAL_API_KEY |

## 1. Prepare a fresh study for free

```bash
python -m mtm fetch
python -m mtm prepare runs/lab --lab-luna
python -m mtm collect runs/lab/dev
```

The preview should say **Sol via OpenAI, Luna via Experiential**. The flag is frozen in both manifests. Existing OpenAI-only folders cannot be converted in place. If you already have results, preserve their original code revision to score them. No key is read in preview mode.

## 2. Try one call per provider

Only run this when you want to spend credits. Enter your OpenAI key first, then the lab key. Input is hidden and the keys are not written to disk. Use a private interactive terminal. To use preconfigured environment variables instead, omit `--prompt-keys`.

```bash
python -m mtm collect runs/lab/dev --authorize-paid --prompt-keys --usd 7 --max-calls 2
python -m mtm status runs/lab/dev
```

On a new run the first two requests are a Luna note and a Sol forecast. Expect 2/1,300 completed and an empty unusable-replies count. Inspect the local receipts and both provider dashboards for errors or unexpected charges. If either request fails, check [interruption and recovery](runbook.md#interruption-and-recovery). Never share keys or raw receipts in GitHub issues.

## 3. Finish the same 50-case development run

```bash
python -m mtm collect runs/lab/dev --authorize-paid --prompt-keys --usd 7 --max-calls 1300 --workers 3
python -m mtm score runs/lab/dev
```

The collector skips completed calls and prompts again for credentials. Open `runs/lab/dev/report.html` locally. Review the [development criteria](runbook.md#3-paid-development-only-when-authorized) before considering additional inference.

## Accounting and reproducibility

- For 50 cases the planning allowance is **USD 6.22 for 100 Sol requests** and **12,943,200 tokens for 1,200 Luna requests**. These are conservative local estimates. Check [current OpenAI prices](https://developers.openai.com/api/docs/pricing). The local USD limit counts cumulative estimated OpenAI charges for this split only. It is not a provider-enforced cap. Lab account terms and charges are separate. Any returned lab cost is retained in the receipt's usage field.
- The lab guard defaults to 42 million tokens over a rolling 24 hours. Use `--lab-tokens` to set a smaller allowance when sharing the quota. It counts usage recorded in this study only, including development when starting the held-out split. It reserves a full allowance for each pending call and conservatively retains recent usage until the invocation ends. If a limit stops collection, check provider usage and resume the same folder after the quota resets.
- The 500-case held-out split alone has an allowance of USD 62.21 for Sol and 129,432,000 Luna tokens. Do not assume a small credit balance or one day's lab quota covers it. No command here starts that split.
- [Experiential Chat Completions](https://docs.experientiallabs.ai/docs/chat-completions) receives system and user messages, a token cap and low reasoning effort. The transport is different from direct Responses calls. Record the provider and actual model in any write-up. The collector stops on gateway parameter substitutions or an unexpected model. It never falls back to another key. A gateway rejection or unknown billing status requires reconciliation before retrying.
