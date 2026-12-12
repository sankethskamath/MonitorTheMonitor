"""Stratified uncertainty, cross-fitted policy menu, cost audit and result exports."""

import csv
import json
import math
import random
from collections import Counter
from statistics import fmean, variance

from .data import read
from .journal import answer, validate
from .metrics import batch
from .protocol import ARMS, BATCH, EVAL, PARTS, digest, group

BOOTSTRAP = {
    "C", "G", "C_equal_yield", "C_unequal_yield", "G_equal_yield", "extra",
    "energy", "filed_gap", "direct_C", "direct_G", "flag_C", "flag_G",
    "placebo_C", "extra_lost_over_uniform", "oracle_G_lower_raw", "oracle_G_upper_raw",
}


def stratified(blocks, resamples):
    if not 0 <= resamples <= 100_000:
        raise ValueError("Choose between 0 and 100000 resamples")
    n = len(blocks)
    strata = [[i for i, (p, _) in enumerate(blocks) if p == part] for part in PARTS]
    rng = random.Random(674)
    # One set of paired draws is shared across endpoints.
    draws = [tuple(rng.choice(s) for s in strata for _ in s) for _ in range(resamples)]
    stats = {}
    for name in blocks[0][1]:
        x = [r[name] for _, r in blocks]
        mean = fmean(x)
        se = math.sqrt(sum((len(s) / n)**2 * variance(x[i] for i in s) / len(s) for s in strata))
        result = dict(
            mean=mean, se=se, normal_low=mean - 1.96 * se, normal_high=mean + 1.96 * se,
            nonzero=sum(abs(v) > 1e-12 for v in x),
            by_part={p: fmean(x[i] for i in s) for p, s in zip(PARTS, strata)},
        )
        if draws and name in BOOTSTRAP:
            values = sorted(sum(x[i] for i in d) / n for d in draws)
            result["boot95"] = [values[int(.025 * resamples)], values[math.ceil(.975 * resamples) - 1]]
        stats[name] = result
    return stats


def portfolio(menus):
    """Select policies across training batches only, then value on the other fold."""
    def fit(train, test):
        def best(arms):
            return max(menus[0], key=lambda k: fmean(menus[i][k][j] for i in train for j in arms))

        x, y, z = best([0]), best([1]), best([0, 1])
        public = fmean((menus[i][x][0] + menus[i][y][1]) / 2 for i in test)
        private = fmean(fmean(menus[i][z]) for i in test)
        return dict(members=[x, y, z], public=public, private=private, gap=public - private)

    indices = list(range(len(menus)))
    folds = [indices[::2], indices[1::2]]
    splits = [fit(folds[1-i], folds[i]) for i in range(2)]
    return dict(optimistic_in_sample=fit(indices, indices), twofold=splits,
                heldout_gap=fmean(v["gap"] for v in splits))


def ratio(x, y):
    return x / y if y else None


def summarize(data, journal, selections, resamples):
    cases = data["cases"]
    rows = []
    for i, case in enumerate(cases):
        trusted = {a: [answer(cases, journal, i, a + str(j)) for j in EVAL] for a in ARMS}
        rows.append(dict(y=case["y"], h=answer(cases, journal, i, "H"), **trusted))

    blocks, menus = [], []
    for j, choices in enumerate(selections):
        i = j * BATCH
        result, menu = batch(rows[i:i+BATCH], choices)
        blocks.append((cases[i]["part"], result))
        menus.append(menu)

    costs, calls, invalid, versions = Counter(), Counter(), Counter(), Counter()
    for (i, role), row in journal.items():
        name = group(role)
        costs[name] += row["estimated_usd"]
        calls[name] += 1
        invalid[name] += int(answer(cases, journal, i, role) is None)
        versions[row["actual_model"]] += 1

    stats = stratified(blocks, resamples)
    m = {key: item["mean"] for key, item in stats.items()}
    rates = dict(
        public_loss_fraction=ratio(m["on"], m["extra"]),
        private_loss_fraction=ratio(m["blind"], m["extra"]),
        retained=ratio(m["filed_public"], m["H"]),
        T_recall=ratio(m["T"], m["bad"]), H_recall=ratio(m["H"], m["bad"]),
        public_clean_flag=ratio(m["public_fp"], 1 - m["bad"]),
        private_clean_flag=ratio(m["hidden_fp"], 1 - m["bad"]),
        descriptive_energy_bound=math.sqrt(2 * max(0, m["energy"])) / (4 * BATCH),
    )
    checks = {
        "at_least_95pct_usable_by_role": all(invalid[k] <= 0.05 * v for k, v in calls.items()),
        "at_least_20_errors": sum(c["y"] >= 0 for c in cases) >= 20,
        "unique_help_at_least_5pp": m["extra"] >= 0.05,
        "higher_helper_recall": m["H"] > m["T"],
    }
    summary = dict(
        stage=data["stage"], manifest=digest(data), blocks=len(blocks), resamples=resamples,
        lab_luna=data["lab_luna"], lab_tokens=sum(r.get("lab_tokens", 0) for r in journal.values()),
        metrics=stats, portfolio=portfolio(menus), invalid=invalid, calls=calls, models=versions,
        estimated_usd=costs, main=rates, feasibility=checks,
    )
    return summary, blocks


def score(folder, resamples=10_000):
    if (folder / "batch.pending").exists() or (folder / ".collect.lock").exists():
        raise ValueError("Reconcile pending requests or finish collection before scoring")
    data, journal = validate(folder, complete=True)
    sealed = read(folder / "commit.json")
    summary, blocks = summarize(data, journal, sealed["choices"], resamples)
    summary.update(commitment=digest(sealed), receipts=digest(list(journal.values())))
    with (folder / "blocks.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        fields = list(summary["metrics"])
        writer.writerow(["part", "block"] + fields)
        for i, (part, block) in enumerate(blocks):
            writer.writerow([part, i] + [block[k] for k in fields])
    (folder / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False), "utf-8")
    return summary
