"""Resumable collection with bounded retries for transient lab HTTP errors."""

import json
import getpass
import sys
import warnings
import math
import os
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from .data import read, save
from .journal import answer, append, calls, commit, payload, validate
from .protocol import ALL, NOTE_CAP, PHASES, PRICES, VOTE_CAP, canonical, digest, group, limits, request
from .providers import KEY_NAMES, LAB, OPENAI, URLS, budget, lab_output, plan, provider, request_hash, wire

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


def credentials(lab_luna, prompt):
    keys = {}
    for route in ([OPENAI, LAB] if lab_luna else [OPENAI]):
        name = KEY_NAMES[route]
        if prompt:
            if not sys.stdin.isatty():
                raise ValueError("Use --prompt-keys from an interactive terminal")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                try:
                    key = getpass.getpass(f"{name} (hidden): ")
                except (getpass.GetPassWarning, EOFError):
                    raise ValueError("Cannot read a hidden key here. Use environment variables.") from None
        else:
            key = os.environ.get(name, "")
        key = key.strip()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError(f"Provide {name} or use --prompt-keys")
        if key in keys.values():
            raise ValueError("Use separate keys for OpenAI and Experiential")
        keys[route] = key
    return keys


def retry_delay(error, attempt):
    """Honor the gateway's minimum wait. Stop rather than retrying too early."""
    if attempt >= 8:
        return None
    if error.code == 429:
        try:
            code = json.loads(error.read(8192))["error"]["code"]
        except (ValueError, TypeError, KeyError):
            return None
        if code not in ("rate_limit_exceeded", "admission_capacity_exceeded"):
            return None
    elif error.code not in (500, 502, 503, 504):
        return None
    wait = (error.headers or {}).get("Retry-After", "0")
    try:
        minimum = float(wait)
    except ValueError:
        try:
            minimum = parsedate_to_datetime(wait).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError):
            return None
    if not math.isfinite(minimum) or minimum > 120:
        return None
    return max(minimum, min(2 ** (attempt - 1), 8)) + random.uniform(0, 0.5)


def send(i, role, body, route, api_key, sealed, retry_id=None):
    req = Request(URLS[route], data=canonical(wire(body, route)).encode(), method="POST",
                  headers={"Content-Type": "application/json"})
    req.add_unredirected_header("Authorization", "Bearer " + api_key)
    if route == LAB:
        # Identical prompts in different replicas must remain independent.
        # Reuse a key only for attempts at this one logical call.
        if not retry_id:
            raise ValueError("Lab request missing idempotency key")
        req.add_unredirected_header("Idempotency-Key", retry_id)
    start = time.time()
    retries = []
    while True:
        try:
            with urlopen(req, timeout=300) as response:
                ignored = getattr(response, "headers", {}).get("x-experiential-ignored-parameters", "")
                raw = json.load(response)
            break
        except HTTPError as exc:
            with exc:
                delay = retry_delay(exc, 1 + len(retries)) if route == LAB else None
            if delay is None:
                raise
            retries.append(exc.code)
            print(f"Lab HTTP {exc.code} on {i}/{role}. Retry {len(retries)}/7 in {delay:.1f}s.", flush=True)
            time.sleep(delay)
    if route == LAB:
        status_code, text, tokens = lab_output(raw)
        cost = 0.0
    else:
        status_code, text, tokens = raw["status"], response_text(raw), 0
        cost = estimate(raw["usage"], role)
    return dict(
        index=i, role=role, request_sha=request_hash(body, route), commitment=sealed,
        model=body["model"], actual_model=raw["model"], status=status_code,
        request_id=raw["id"], text=text, usage=raw["usage"], provider=route,
        retry_id=retry_id, retried_statuses=retries,
        finish_reason=raw["choices"][0].get("finish_reason") if route == LAB else status_code,
        upstream=raw.get("provider"), ignored_parameters=ignored, lab_tokens=tokens,
        started=start, seconds=time.time() - start, estimated_usd=cost,
    )


def spent(journal):
    return math.fsum(row["estimated_usd"] for row in journal.values())


def recent_lab_tokens(*journals):
    cutoff = time.time() - 86400
    return sum(row["lab_tokens"] for journal in journals for row in journal.values()
               if row.get("provider") == LAB and row["started"] + row["seconds"] >= cutoff)


def preflight(cases):
    # These six templates cover every call, including maximum-length forwarded notes.
    for case in cases:
        for role in ("P", "H", "A0n", "B0n", "A0", "B0"):
            request(case, role, "x" * 4500)
    print(f"Checked all six prompt templates on {len(cases)} cases.")
    print(f"Luna output limits: {NOTE_CAP} tokens per preliminary note, {VOTE_CAP} per final vote.")


def show_quality(cases, journal):
    total = Counter(group(role) for _, role in journal)
    errors = Counter(group(r) for i, r in journal if answer(cases, journal, i, r) is None)
    print("Unusable replies:", dict(errors))
    for name in ("A_notes", "B_notes", "A_votes", "B_votes"):
        if total[name]:
            print(f"{name}: {total[name] - errors[name]}/{total[name]} usable")
    retried = sum(len(row.get("retried_statuses", [])) for row in journal.values())
    if retried:
        print("HTTP retries on recorded calls:", retried)


def status(folder):
    data, journal = validate(folder)
    cases = data["cases"]
    total = len(cases) * len(ALL)
    print(f"{data['stage']}: {len(journal):,}/{total:,} calls, OpenAI estimate USD {spent(journal):.4f}")
    if data["lab_luna"]:
        print("Sol via OpenAI, Luna via Experiential. Lab tokens in this split:",
              sum(r["lab_tokens"] for r in journal.values()))
    print("Manifest:", digest(data))
    print("Commitment:", "recorded" if (folder / "commit.json").exists() else "pending")
    show_quality(cases, journal)
    if (folder / "batch.pending").exists():
        for item in read(folder / "batch.pending"):
            if (item["index"], item["role"]) not in journal:
                print(f"Missing receipt: {item['provider']} {item['index']}/{item['role']}")
        print("Unresolved submission. Inspect batch.pending before continuing.")
    if (folder / ".collect.lock").exists():
        print("Collector running or interrupted.")
    return data


def run_batch(folder, jobs, cases, journal, keys, sealed, pool, file):
    lab_luna = LAB in keys
    pending = folder / "batch.pending"
    batch = [(i, r, payload(cases, journal, i, r), provider(r, lab_luna)) for i, r in jobs]
    entries = [dict(index=i, role=r, provider=p, request_sha=request_hash(body, p),
                    retry_id=uuid4().hex if p == LAB else None)
               for i, r, body, p in batch]
    save(pending, entries)
    futures = {pool.submit(send, i, role, body, p, keys[p], sealed, entry["retry_id"]): (p, i, role)
               for (i, role, body, p), entry in zip(batch, entries)}
    errors = []
    for future in as_completed(futures):
        try:
            row = future.result()
        except Exception as exc:
            # Finish recording other workers' responses before stopping.
            p, i, role = futures[future]
            errors.append(f"{p} {i}/{role}: {exc}")
            continue
        append(file, journal, row)
        dollars, tokens = budget(row["role"], lab_luna)
        actual = row["actual_model"].removeprefix("openai/")
        if row["estimated_usd"] > dollars or row["lab_tokens"] > tokens or not (
                actual == row["model"] or actual.startswith(row["model"] + "-")):
            errors.append("Unexpected model or token charge")
        if row["ignored_parameters"]:
            errors.append("Gateway changed request parameters. Inspect the recorded receipt")
    if errors:
        raise RuntimeError(f"{errors[0]}. Check batch.pending and provider billing before resuming.")
    pending.unlink()


def collect(folder, *, paid=False, usd=0.0, max_calls=1, workers=1, reviewed_dev=False,
            prompt_keys=False, lab_tokens=42_000_000):
    if not 1 <= workers <= 16 or max_calls < 1:
        raise ValueError("Use 1–16 workers and a positive call limit")
    if not paid:
        data = status(folder)
        if data["stage"] != "demo":
            preflight(data["cases"])
            print("Full stage planning allowance:", plan(len(data["cases"]), data["lab_luna"]))
        print("Preview only. No network calls.")
        return
    lock = folder / ".collect.lock"
    with lock.open("x", encoding="utf-8") as file:
        file.write(str(os.getpid()))
    try:
        _collect(folder, usd, max_calls, workers, reviewed_dev, prompt_keys, lab_tokens)
    finally:
        lock.unlink()


def _collect(folder, usd, remaining, workers, reviewed_dev, prompt_keys, lab_tokens):
    if (folder / "batch.pending").exists():
        raise ValueError("Ambiguous batch. Reconcile with the provider before resuming.")
    data, journal = validate(folder)
    cases = data["cases"]
    stage = data["stage"]
    if stage not in STAGE_CAP:
        raise ValueError("No paid collection on demo fixtures")
    if not 0 < usd <= STAGE_CAP[stage]:
        raise ValueError(f"Provide a cumulative --usd limit up to {STAGE_CAP[stage]} for {stage}")
    dev_journal = {}
    lab_luna = data["lab_luna"]
    if lab_luna and lab_tokens <= 0:
        raise ValueError("Provide a positive --lab-tokens allowance")
    print("Sol via OpenAI. Luna via", "Experiential." if lab_luna else "OpenAI.")
    if stage == "test":
        dev = folder.parent / "dev"
        if not reviewed_dev or not (dev / "summary.json").exists():
            raise ValueError("Score and inspect dev first, then pass --reviewed-dev")
        dev_data, dev_journal = validate(dev, complete=True)
        dev_result = read(dev / "summary.json")
        if (dev_data["stage"] != "dev" or dev_data["lab_luna"] != lab_luna
                or dev_result["manifest"] != digest(dev_data)
                or dev_result["receipts"] != digest(list(dev_journal.values()))):
            raise ValueError("Development summary is from another run")
    preflight(cases)
    keys = credentials(lab_luna, prompt_keys)
    tokens_used = recent_lab_tokens(dev_journal, journal)
    sealed = None
    cost = spent(journal)
    with (folder / "receipts.jsonl").open("a", encoding="utf-8") as file, ThreadPoolExecutor(workers) as pool:
        for phase in range(len(PHASES)):
            if phase == 2:
                sealed = commit(folder, data, journal)
                print("Committed choices:", sealed, flush=True)
            jobs = [item for item in calls(cases, phase) if item not in journal]
            random.Random(60433 + phase).shuffle(jobs)
            if phase == 0 and lab_luna:
                # A two-call smoke run exercises one request on each route.
                jobs = [j for j in jobs if j not in ((0, "A0n"), (0, "P"))] + [
                    j for j in ((0, "P"), (0, "A0n")) if j in jobs]
            while jobs:
                batch = []
                reserve = 0.0
                reserved_tokens = 0
                while jobs and len(batch) < min(remaining, workers):
                    amount, tokens = budget(jobs[-1][1], lab_luna)
                    if cost + reserve + amount > usd or (lab_luna and tokens_used + reserved_tokens + tokens > lab_tokens):
                        break
                    reserve += amount
                    reserved_tokens += tokens
                    batch.append(jobs.pop())
                if not batch:
                    print(f"Call, dollar or token limit reached. OpenAI USD {cost:.4f}, lab tokens {tokens_used:,}")
                    show_quality(cases, journal)
                    return
                run_batch(folder, batch, cases, journal, keys, sealed, pool, file)
                remaining -= len(batch)
                cost += sum(journal[k]["estimated_usd"] for k in batch)
                tokens_used += sum(journal[k]["lab_tokens"] for k in batch)
                if len(jobs) % 100 < len(batch):
                    print(f"Phase {phase+1}/4, {len(jobs)} left in phase, USD {cost:.4f}", flush=True)
    show_quality(cases, journal)
    print("Collection complete.")
