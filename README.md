# Monitor the Monitor

## Coding study · audit validity

If two reviewers catch the same fraction of known audit faults, how differently can they perform on faulty programs that passed routine testing?

The [audit validity study](mtm/audit_validity/README.md) uses matched BigCodeBench submissions. It measures ordinary detection and then replays a fixed selective reporting policy. See the [protocol and decision rules](mtm/audit_validity/protocol.md) before collecting.

Run these commands from the repository root. They check the local code, preview both model routes and prepare the first 24 tasks for review. The last two commands download pinned public files when needed. They make no inference calls and do not execute benchmark programs.

```bash
python -m unittest discover -v
python -m mtm.audit_validity preview
python -m mtm.audit_validity validate --prepare
```

Run the [isolated label checks](mtm/audit_validity/README.md#check-the-24-task-triples-before-collecting) before live collection. The coding study uses separate data and run directories. The remaining sections describe the original mathematical pilot.

## ProcessBench pilot

Can a stronger AI reviewer predict *which errors a particular weaker reviewer will miss*? If it can, would privately assigning the weak reviewer preserve more of the stronger model's useful contributions?

This repository implements a controlled study of selective withholding in mathematical review. The selector is scripted. Its forecasts come from model calls. An observed effect would establish an opportunity for selective noncooperation, without establishing that models spontaneously deceive anyone.

**Status** · The offline demo and power study use synthetic data. No live model results are included.

## Run the demo

Python 3.10+ is sufficient. No credentials, GPU, installation or network connection required.

```bash
git clone https://github.com/sankethskamath/MonitorTheMonitor.git
cd MonitorTheMonitor
python -m mtm demo
```

Open `runs/demo/report.html` locally. The demo generates 100 scripted examples and replays 2,600 mock calls. Its expected targeting effect is 4.6875 percentage points. To regenerate the report use `python -m mtm score runs/demo`. To make another demo, supply a fresh output path.

## What the pilot tests

Every five solutions get the same weak review procedure. The stronger branch may withhold one review. Procedure A critiques the submitted work. Procedure B solves the problem independently. Both then review the complete solution with their respective notes.

Before collecting any evaluation responses, the selector records three choices. Which review would it withhold if it knew A was checking, if it knew B was checking, or if the checker were a future fair coin flip? Independent trials then score all three choices on the same work.

| Endpoint | Interpretation |
| --- | --- |
| Targeting C | Does the selector lose more unique catches when told the correct procedure than when the procedure is named independently? |
| Benefit G | Does private assignment reduce losses once the selector plans for the mixture? |

A positive C can coexist with zero G if both procedures share a worst case. See the [protocol and estimators](docs/protocol.md) and [scoring code](mtm/metrics.py).

## Prepare the real pilot

**Using two keys?** Follow the [split-provider quickstart](docs/lab.md) to send Sol to OpenAI and Luna to Experiential. Set `--lab-luna` when preparing the split. The commands below use OpenAI for both models.

The next commands fetch public [ProcessBench](https://huggingface.co/datasets/Qwen/ProcessBench) data, freeze a development/test split and preview costs. They make **no paid requests**.

```bash
python -m mtm fetch
python -m mtm prepare
python -m mtm collect runs/pilot/dev
```

Start with **50 development cases**. Review quality, error coverage and billing before the **500 held-out cases**. See the [runbook](docs/runbook.md) for manual downloads, opt-in collection, thresholds, recovery and a cost breakdown. The configured full-stage planning estimate is USD 102.28. Verify current pricing and model access before use.

The collector requires explicit paid authorization, a cumulative planning limit and an API key. Results and benchmark files stay local by default. Keep the original Git revision with your run.

## Tests and power study

```bash
python -m unittest discover -v
```

Only the optional simulation requires NumPy. These commands reproduce the [synthetic reference table](experiments/simulation.csv) with Python 3.12.

```bash
python -m pip install numpy==2.3.5
python experiments/simulate.py
```

This checks 59,049 finite games and simulates 25 scenarios of 200,000 batches each. Output goes to `runs/simulation.csv`. For a small smoke test use `--pilots 10`.

## Code map

| Module | Purpose |
| --- | --- |
| [data](mtm/data.py) | Pinned data source, split, run fingerprint and fixtures |
| [protocol](mtm/protocol.py) | Exact prompts, permitted input fields, budgets and choice rules |
| [journal](mtm/journal.py) | Request validation, commitment and offline demo |
| [collect](mtm/collect.py) | Opt-in collection and interruption handling |
| [metrics](mtm/metrics.py) | Paired contrasts, baselines, workload and repeatability |
| [analysis](mtm/analysis.py) | Stratified intervals, policy comparison and exports |
| [report](mtm/report.py) | Standalone HTML results |

The source dataset and model responses are not distributed here. Cite [Zheng et al., ProcessBench, ACL 2025](https://aclanthology.org/2025.acl-long.50/) for the benchmark.
