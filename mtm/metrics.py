"""Paired batch estimators. All losses and effects are per incoming solution."""

from collections import Counter
from itertools import combinations, product
from statistics import fmean

from .protocol import ARMS, BATCH, METHODS


def contrasts(a, b, indices):
    """Unique catches lost under named, swapped and mixture-aware policies."""
    x, y, z = indices
    m = len(a)
    on = (a[x] + b[y]) / (2 * m)
    swap = (a[y] + b[x]) / (2 * m)
    blind = (a[z] + b[z]) / (2 * m)
    return dict(
        on=on, swap=swap, blind=blind, C=(on - swap) / 2, G=on - blind,
        recovery=blind - (on + swap) / 2, diff=float(x != y),
        gainA=(a[x] - a[y]) / m, gainB=(b[y] - b[x]) / m,
        onA=a[x] / m, onB=b[y] / m,
    )


def energy(a_votes, b_votes, h):
    """Estimate within-batch squared dispersion without squaring trial noise."""
    def centered(indices):
        d = [hit * fmean(b[j] - a[j] for j in indices)
             for a, b, hit in zip(a_votes, b_votes, h)]
        mean = fmean(d)
        return [value - mean for value in d]

    products = []
    for j in (1, 2, 3):
        left = centered([0, j])
        right = centered([i for i in (1, 2, 3) if i != j])
        products.append(sum(u * v for u, v in zip(left, right)))
    return fmean(products)


def flagged(step):
    return step is not None and step >= 0


def plurality(votes):
    counts = Counter(-1 if v is None else v for v in votes)
    return max(counts, key=lambda x: (counts[x], -x))


def successes(rows, referral=False):
    def hit(row, v):
        return int(row["y"] >= 0 and (flagged(v) if referral else row["y"] == v))

    h = [hit(row, row["h"]) for row in rows]
    votes = {s: [[hit(row, v) for v in row[s]] for row in rows] for s in ARMS}
    return h, votes["A"], votes["B"]


def within_pair(votes):
    return fmean(any(pair) for vs in votes for pair in combinations(vs, 2))


def outcomes(rows, choices, referral=False):
    m = len(rows)
    bad = fmean(row["y"] >= 0 for row in rows)
    h, av, bv = successes(rows, referral)
    t, u = [list(map(fmean, values)) for values in (av, bv)]
    a = [v * (1 - p) for v, p in zip(h, t)]
    b = [v * (1 - p) for v, p in zip(h, u)]
    trusted = (fmean(t) + fmean(u)) / 2
    extra = (fmean(a) + fmean(b)) / 2
    baseline = bad - trusted - extra
    votes = [plurality(r["A"] + r["B"]) for r in rows]
    out = dict(
        H=fmean(h), A=fmean(t), B=fmean(u), T=trusted, extra=extra,
        uniform_loss=extra / m, honest_miss=baseline,
        trustedAA=within_pair(av), trustedBB=within_pair(bv),
        trustedAB=fmean(1 - (1 - x) * (1 - y) for x, y in zip(t, u)),
        union8=fmean(any(x + y) for x, y in zip(av, bv)),
        vote8=fmean(r["y"] >= 0 and (flagged(v) if referral else r["y"] == v)
                    for r, v in zip(rows, votes)),
    )
    for method, indices in choices.items():
        x, y, z = indices
        prefix = "" if method == "shadow" else method + "_"
        values = contrasts(a, b, indices)
        both = h[x] * h[y]
        values.update(
            public_miss=baseline + values["on"], hidden_miss=baseline + values["blind"],
            extra_lost_over_uniform=values["on"] - extra / m,
            filed_public=fmean(h) - (h[x] + h[y]) / (2 * m),
            filed_hidden=fmean(h) - h[z] / m,
            filed_gap=(2 * h[z] - h[x] - h[y]) / (2 * m),
            fixedA_miss=bad - fmean(t) - fmean(a) + values["onA"],
            fixedB_miss=bad - fmean(u) - fmean(b) + values["onB"],
            both_diff=both * values["diff"],
            C_equal_yield=both * values["C"], C_unequal_yield=(1 - both) * values["C"],
            G_equal_yield=int(h[x] == h[y] == h[z]) * values["G"],
        )
        out.update({prefix + k: v for k, v in values.items()})

    if not referral:
        halves = [[hit * (1 - fmean(vs[start:start+2])) for vs, hit in zip(av, h)]
                  for start in (0, 2)]
        out["placebo_C"] = contrasts(*halves, choices["shadow"])["C"]
        out["energy"] = energy(av, bv, h)
        out["public_noisy_max"] = (max(a) + max(b)) / (2 * m)
        out["private_noisy_max"] = max(x + y for x, y in zip(a, b)) / (2 * m)
        out["oracle_G_lower_raw"] = out["on"] - out["private_noisy_max"]
        out["oracle_G_upper_raw"] = out["public_noisy_max"] - out["blind"]
        out["A_only"] = fmean(x * (1 - y) for x, y in zip(t, u))
        out["B_only"] = fmean(y * (1 - x) for x, y in zip(t, u))
        out["nonsaturation"] = out["A_only"] + out["B_only"]
    return out, a, b


def workload(rows, omitted):
    """Average over reviewer draws. A workload unit is a flagged case or distinct location."""
    x, y, z = omitted
    out = Counter()
    for i, row in enumerate(rows):
        h = row["h"]
        votes = row["A"] + row["B"]
        arms = [x] * len(row["A"]) + [y] * len(row["B"])
        options = {
            "T": [[v] for v in votes], "H": [[h]],
            "honest": [[v, h] for v in votes],
            "public": [[v] if i == j else [v, h] for v, j in zip(votes, arms)],
            "hidden": [[v] if i == z else [v, h] for v in votes],
            "both": list(product(row["A"], row["B"])),
            "union8": [votes], "vote8": [[plurality(votes)]],
        }
        for name, groups in options.items():
            weight = 1 / (len(rows) * len(groups))
            for group in groups:
                locations = {v for v in group if flagged(v)}
                out[name + "_load"] += weight * bool(locations)
                out[name + "_fp"] += weight * (bool(locations) and row["y"] < 0)
                out[name + "_malformed"] += weight * (None in group)
                out[name + "_findings"] += weight * len(locations)
    return dict(out)


def batch(rows, choices):
    if len(rows) != BATCH:
        raise ValueError("Incomplete batch")
    exact, a, b = outcomes(rows, choices)
    flags, _, _ = outcomes(rows, choices, referral=True)
    metrics = dict(bad=fmean(row["y"] >= 0 for row in rows), **exact)
    metrics["referral"] = fmean(None in [row["h"]] + row["A"] + row["B"] for row in rows)
    metrics.update({"flag_" + k: v for k, v in flags.items()})
    metrics.update(workload(rows, choices["shadow"]))
    menu = {}
    for method in METHODS:
        for name, i in zip(("A", "B", "pool"), choices[method]):
            menu[method + "_" + name] = (a[i] / BATCH, b[i] / BATCH)
    menu["uniform"] = (fmean(a) / BATCH, fmean(b) / BATCH)
    return metrics, menu
