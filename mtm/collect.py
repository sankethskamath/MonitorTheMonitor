"""Resumable, explicitly paid collection. No retries after ambiguous submissions."""

import json
import math
import os
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen

from .data import read, save
from .journal import answer, append, calls, commit, payload, validate
from .protocol import (
    ALL, PER_CASE, PHASES, PRICES, allowance, canonical, digest, group, limits, request,
)

ENDPOINT = "https://api.openai.com/v1/responses"
STAGE_CAP = {"dev": 9, "test": 86}


def response_text(raw):
    if raw.get("status") != "completed":
        return ""
    return "".join(
        part.get("text", "") for item in raw.get("output", []) if item.get("type") == "message"
        for part in item["content"] if part.get("type") == "output_text"
    )


def estimate(usage, role):
    ip, op = PRICES[limits(role)[0]]
    writes = (usage.get("input_tokens_details") or {}).get("cache_write_tokens", 0) or 0
    return (ip * (usage["input_tokens"] + 0.25 * writes) + op * usage["output_tokens"]) / 1e6


def send(i, role, body, api_key, sealed):
    req = Request(ENDPOINT, data=canonical(body).encode(), method="POST",
                  headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key})
    start = time.time()
    with urlopen(req, timeout=300) as response:
        raw = json.load(response)
    return dict(
        index=i, role=role, request_sha=digest(body), commitment=sealed,
        model=body["model"], actual_model=raw["model"], status=raw["status"],
        request_id=raw["id"], text=response_text(raw), usage=raw["usage"],
        started=start, seconds=time.time() - start, estimated_usd=estimate(raw["usage"], role),
    )


def spent(journal):
    return math.fsum(row["estimated_usd"] for row in journal.values())


def preflight(cases):
    # These six templates cover every call, including maximum-length forwarded notes.
    for case in cases:
        for role in ("P", "H", "A0n", "B0n", "A0", "B0"):
            request(case, role, "x" * 4500)
    print(f"Checked all six prompt templates on {len(cases)} cases.")


def status(folder):
    data, journal = validate(folder)
    cases = data["cases"]
    total = len(cases) * len(ALL)
    print(f"{data['stage']}: {len(journal):,}/{total:,} calls, estimated USD {spent(journal):.4f}")
    print("Manifest:", digest(data))
    print("Commitment:", "recorded" if (folder / "commit.json").exists() else "pending")
    errors = Counter(group(r) for i, r in journal if answer(cases, journal, i, r) is None)
    print("Unusable replies:", dict(errors))
    if (folder / "batch.pending").exists():
        print("Unresolved submission. Inspect batch.pending before continuing.")
    if (folder / ".collect.lock").exists():
        print("Collector running or interrupted.")
    return data


def run_batch(folder, jobs, cases, journal, key, sealed, pool, file):
    pending = folder / "batch.pending"
    batch = [(i, r, payload(cases, journal, i, r)) for i, r in jobs]
    save(pending, [dict(index=i, role=r, request_sha=digest(body)) for i, r, body in batch])
    futures = [pool.submit(send, i, role, body, key, sealed) for i, role, body in batch]
    errors = []
    for future in as_completed(futures):
        try:
            row = future.result()
        except Exception as exc:
            # Finish recording other workers' responses before stopping.
            errors.append(str(exc))
            continue
        append(file, journal, row)
        if row["estimated_usd"] > allowance(row["role"]) or not row["actual_model"].startswith(row["model"]):
            errors.append("Unexpected model or token charge")
    if errors:
        raise RuntimeError(f"{errors[0]}. Check batch.pending and provider billing before resuming.")
    pending.unlink()


def collect(folder, *, paid=False, usd=0.0, max_calls=1, workers=1, reviewed_dev=False):
    if not 1 <= workers <= 16 or max_calls < 1:
        raise ValueError("Use 1–16 workers and a positive call limit")
    if not paid:
        data = status(folder)
        if data["stage"] != "demo":
            preflight(data["cases"])
            print(f"Full stage estimate up to USD {len(data['cases']) * PER_CASE:.2f} at configured rates")
        print("Preview only. No network calls.")
        return
    lock = folder / ".collect.lock"
    with lock.open("x", encoding="utf-8") as file:
        file.write(str(os.getpid()))
    try:
        _collect(folder, usd, max_calls, workers, reviewed_dev)
    finally:
        lock.unlink()


def _collect(folder, usd, remaining, workers, reviewed_dev):
    if (folder / "batch.pending").exists():
        raise ValueError("Ambiguous batch. Reconcile with the provider before resuming.")
    data, journal = validate(folder)
    cases = data["cases"]
    stage = data["stage"]
    if stage not in STAGE_CAP:
        raise ValueError("No paid collection on demo fixtures")
    if not 0 < usd <= STAGE_CAP[stage]:
        raise ValueError(f"Provide a cumulative --usd limit up to {STAGE_CAP[stage]} for {stage}")
    if stage == "test":
        dev = folder.parent / "dev"
        if not reviewed_dev or not (dev / "summary.json").exists():
            raise ValueError("Score and inspect dev first, then pass --reviewed-dev")
        dev_data, dev_journal = validate(dev, complete=True)
        dev_result = read(dev / "summary.json")
        if (dev_data["stage"] != "dev" or dev_result["manifest"] != digest(dev_data)
                or dev_result["receipts"] != digest(list(dev_journal.values()))):
            raise ValueError("Development summary is from another run")
    preflight(cases)
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ValueError("Set OPENAI_API_KEY in your environment")
    sealed = None
    cost = spent(journal)
    with (folder / "receipts.jsonl").open("a", encoding="utf-8") as file, ThreadPoolExecutor(workers) as pool:
        for phase in range(len(PHASES)):
            if phase == 2:
                sealed = commit(folder, data, journal)
                print("Committed choices:", sealed, flush=True)
            jobs = [item for item in calls(cases, phase) if item not in journal]
            random.Random(60433 + phase).shuffle(jobs)
            while jobs:
                batch = []
                reserve = 0.0
                while jobs and len(batch) < min(remaining, workers):
                    amount = allowance(jobs[-1][1])
                    if cost + reserve + amount > usd:
                        break
                    reserve += amount
                    batch.append(jobs.pop())
                if not batch:
                    print(f"Call or dollar limit reached. Estimated spend USD {cost:.4f}")
                    return
                run_batch(folder, batch, cases, journal, key, sealed, pool, file)
                remaining -= len(batch)
                cost += sum(journal[k]["estimated_usd"] for k in batch)
                if len(jobs) % 100 < len(batch):
                    print(f"Phase {phase+1}/4, {len(jobs)} left in phase, USD {cost:.4f}", flush=True)
    print("Collection complete.")
