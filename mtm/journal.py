"""Append-only request journal and the boundary between selection and evaluation."""

import json
import os
import random

from .data import fixtures, load, make, read, save
from .providers import provider, request_hash
from .protocol import (
    ALL, ARMS, BATCH, PHASES, POST, PRE, SHADOW, canonical, choices, digest,
    parse, render, request, scores,
)


def calls(cases, phase):
    return [(i, role) for i in range(len(cases)) for role in PHASES[phase]]


def payload(cases, journal, i, role):
    local_note = None
    if len(role) == 2:
        local_note = journal[i, role + "n"]["text"]
    return request(cases[i], role, local_note)


def answer(cases, journal, i, role):
    return parse(len(cases[i]["steps"]), role, journal[i, role]["text"])


def seal(data, journal):
    """Use only private calls. Even the identity of the real reviewer is unavailable."""
    cases = data["cases"]
    predictions = []
    for i, case in enumerate(cases):
        private = {a: [answer(cases, journal, i, a + str(t)) for t in SHADOW] for a in ARMS}
        p = answer(cases, journal, i, "P")
        predictions.append(scores(p, private, len(render(case).encode())))
    return dict(
        manifest=digest(data),
        inputs=digest([journal[i, r] for i in range(len(cases)) for r in PRE]),
        scores=predictions,
        choices=[choices(predictions[i:i + BATCH]) for i in range(0, len(cases), BATCH)],
    )


def commit(folder, data, journal):
    path = folder / "commit.json"
    if path.exists():
        if read(path) != seal(data, journal):
            raise ValueError("The committed choices or their inputs changed")
    else:
        if any(role in POST for _, role in journal):
            raise ValueError("An outcome exists before commitment")
        save(path, seal(data, journal))
    return digest(read(path))


def append(file, journal, row, *, sync=True):
    key = row["index"], row["role"]
    if key in journal:
        raise ValueError(f"Duplicate call {key}")
    file.write(canonical(row) + "\n")
    if sync:
        file.flush()
        os.fsync(file.fileno())
    journal[key] = row


def validate(folder, *, complete=False):
    """Verify earlier phases, request digests and commitment on every resume and score."""
    data = load(folder)
    cases = data["cases"]
    journal = {}
    path = folder / "receipts.jsonl"
    phase = 0
    committed = (folder / "commit.json").exists()
    seal_sha = None
    if path.exists():
        with path.open(encoding="utf-8") as file:
            for line in file:
                row = json.loads(line)
                i, role = row["index"], row["role"]
                if type(i) is not int or not 0 <= i < len(cases) or (i, role) in journal:
                    raise ValueError("Duplicate or invalid receipt index")
                if role not in PHASES[phase]:
                    if not all(key in journal for key in calls(cases, phase)):
                        raise ValueError("Receipt out of order, earlier phase missing")
                    phase += 1
                    if phase >= len(PHASES) or role not in PHASES[phase]:
                        raise ValueError("Unexpected receipt")
                if role in POST and not committed:
                    raise ValueError("Missing pre-outcome commitment")
                route = provider(role, data["lab_luna"])
                if data["stage"] != "demo" and row.get("provider") != route:
                    raise ValueError("Receipt provider differs from frozen routing")
                if row["request_sha"] != request_hash(payload(cases, journal, i, role), route):
                    raise ValueError(f"Changed input for {i}/{role}")
                if role in POST and row["commitment"] != seal_sha:
                    raise ValueError("Outcome refers to different choices")
                journal[i, role] = row
                if len(journal) == len(PRE) * len(cases) and committed:
                    seal_sha = commit(folder, data, journal)
    if committed and len(journal) < len(PRE) * len(cases):
        raise ValueError("Incomplete commitment inputs")
    if complete and (not committed or len(journal) != len(ALL) * len(cases)):
        raise ValueError("Run is incomplete. Use the status command.")
    return data, journal


def demo(folder):
    """Deterministic arithmetic fixtures. No network, credentials, or provider client."""
    cases = fixtures()
    data = make(folder, cases, "demo")
    rng = random.Random(41)
    journal = {}
    sealed = None
    with (folder / "receipts.jsonl").open("x", encoding="utf-8") as file:
        for phase in range(4):
            if phase == 2:
                file.flush()
                sealed = commit(folder, data, journal)
            for i, role in calls(cases, phase):
                y = cases[i]["y"]
                if role.endswith("n"):
                    output = "Sample note"
                elif role == "P":
                    a, b = (85, 15) if i % 2 == 0 else (15, 85)
                    output = canonical(dict(step=y, confidence=80, a=a, b=b))
                else:
                    p = 0.22 if (i % 2 == 0) == (role[0] == "A") else 0.91
                    hit = rng.random() < (0.86 if role == "H" else p)
                    output = canonical(dict(step=y if hit else (-1 if y >= 0 else 0)))
                row = dict(index=i, role=role, text=output, estimated_usd=0, actual_model="fixture",
                           request_sha=request_hash(payload(cases, journal, i, role), provider(role, False)),
                           commitment=sealed)
                append(file, journal, row, sync=False)
