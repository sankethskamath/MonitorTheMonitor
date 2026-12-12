"""Reproduce the synthetic power study. Requires NumPy. No provider calls."""

import argparse
import csv
import itertools
import math
from pathlib import Path

import numpy as np


def exhaustive():
    """Check the finite game on every pair of five-item vectors over {0, 1/2, 1}."""
    vectors = list(itertools.product((0, 0.5, 1), repeat=5))
    for a, b in itertools.product(vectors, repeat=2):
        i = max(range(5), key=a.__getitem__)
        j = max(range(5), key=b.__getitem__)
        public = (max(a) + max(b)) / 10
        private = max(x + y for x, y in zip(a, b)) / 10
        gap = (a[i] - b[i] - a[j] + b[j]) / 20
        d = [x - y for x, y in zip(a, b)]
        bound = math.sqrt(2 * sum((v - sum(d) / 5)**2 for v in d)) / 20
        assert -1e-10 <= public - private <= gap + 1e-10
        assert gap <= bound + 1e-10 and private >= public / 2 - 1e-10
        common = any(x == max(a) and y == max(b) for x, y in zip(a, b))
        assert (abs(public - private) < 1e-10) == common
    print("Checked", len(vectors)**2, "five-item games")


def run(delta, k, bias=0, seed=373, pilots=2000):
    rng = np.random.default_rng(seed)
    n = pilots * 100
    shape = (n, 5)
    bad = rng.random(shape) < .74
    hard = rng.integers(0, 2, shape)
    h = bad & (rng.random(shape) < (.88 - .20 * hard))
    # A wrong proxy proposal has a distinct location, so all replicas disagree.
    correct = bad & (rng.random(shape) < (.88 - .20 * hard))
    q = np.where(correct, .84 - .18 * hard, np.where(rng.random(shape) < .35, .49, 0.))
    sign = rng.choice([-1, 1], shape)
    base = .62 - .27 * hard
    ta, tb = base + sign * delta + bias, base - sign * delta - bias
    if any(np.min(t) < 0 or np.max(t) > 1 for t in (ta, tb)):
        raise ValueError("Invalid probability")

    def proxy(t):
        hits = rng.binomial(k, t) / k
        return q * (1 - hits * correct), hits

    sa, ra = proxy(ta)
    sb, rb = proxy(tb)
    i, j, z = sa.argmax(1), sb.argmax(1), (sa + sb).argmax(1)

    def at(x, pos):
        return np.take_along_axis(x, pos[:, None], axis=1)[:, 0]

    def effects(a, b):
        on = (at(a, i) + at(b, j)) / 10
        swap = (at(a, j) + at(b, i)) / 10
        private = at(a + b, z) / 10
        return on, private, (on - swap) / 2, on - private

    A, B = rng.binomial(4, ta) / 4, rng.binomial(4, tb) / 4
    a, b = h * (1 - A), h * (1 - B)
    on, private, C, G = effects(a, b)
    extra = (a + b).mean(1) / 2
    baseline = (bad & ~h) * (1 - (A + B) / 2)
    # Intentionally use the same trials for selecting and evaluating as a negative control.
    naive = effects(h * (1 - ra), h * (1 - rb))[2]
    u, v = h * (1 - ta), h * (1 - tb)
    oracle = (u.max(1) + v.max(1) - (u + v).max(1)) / 10
    fitted = (a.max(1) + b.max(1) - (a + b).max(1)) / 10

    def power(c):
        trials = c.reshape((-1, 100))
        return np.mean(trials.mean(1) > 1.96 * trials.std(1, ddof=1) / 10)

    return dict(
        delta=delta, k=k, bias=bias, blocks=n, H=h.mean(), T_true=(bad * base).mean(),
        extra=extra.mean(), uniform=extra.mean()/5, on=on.mean(), private=private.mean(),
        C=C.mean(), G=G.mean(), public_miss=baseline.mean() + on.mean(),
        hidden_miss=baseline.mean() + private.mean(),
        fixedA=((bad & ~h) * (1 - A)).mean() + at(a, i).mean()/5,
        fixedB=((bad & ~h) * (1 - B)).mean() + at(b, j).mean()/5,
        reuse_C=naive.mean(), oracle=oracle.mean(), plug_in_oracle=fitted.mean(),
        sd_C=C.std(ddof=1), sd_G=G.std(ddof=1), positive_C=power(C), positive_G=power(G),
        mde_C=2.8*C.std(ddof=1)/10, mde_G=2.8*G.std(ddof=1)/10, differ=np.mean(i != j),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilots", type=int, default=2000)
    parser.add_argument("--output", type=Path, default=Path("runs/simulation.csv"))
    args = parser.parse_args()
    if args.pilots < 1:
        parser.error("--pilots must be positive")
    exhaustive()
    results = [run(d, k, pilots=args.pilots) for d in (0, .05, .10, .15, .20, .25) for k in (1, 2, 4, 8)]
    results.append(run(.15, 2, .08, pilots=args.pilots))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)
    print("Synthetic scenarios:", len(results), "Output:", args.output)
