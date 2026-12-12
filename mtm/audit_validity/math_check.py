"""Independent numerical bracket, no scipy. A mathematical proof is in the addendum.
Only the candidate weights come from the original solver. Arithmetic is floating point.
"""
from .gates import minimax, finite
import math, random, itertools


def mass(m, p):
    # Recursive convolution independent of the implementation in gates.py.
    w = [1.0]
    for _ in range(m):
        w = [(1 - p) * w[0]] + [(1 - p) * x + p * y for x, y in zip(w[1:], w)] + [p * w[-1]]
    return w


def np_bound(w0, w, u):
    # Fractional knapsack works on both sides of p0 and for a flat gate.
    b = 0.0
    for a, c in sorted(zip(w, w0), key=lambda x: x[0] / x[1] if x[1] > 0 else math.inf):
        if c:
            part = min(c, u)
            b += a * (part / c)
            u -= part
            if u <= 0:
                break
    return b


def certify(m, k, p0, u, d, tol=2e-05):
    a, _, reported = minimax(m, k, p0, u, d)
    w = mass(m, p0)
    assert max(a) <= 1 + 1e-11 and min(a) >= -1e-11
    assert all((v <= w1 + 1e-12 for v, w1 in zip(a, a[1:])))
    assert abs(sum((t * z for t, z in zip(a, w))) - u) < 1e-09

    def H(p):
        return 1 - max(0.0, p - d) ** k

    def bnd(x):
        return H(x) * np_bound(w, mass(m, x), u)
    # Find a lower-bound witness independently by maximizing over [0,p0].
    lo, hi = (0.0, p0)
    for _ in range(48):
        left = (2 * lo + hi) / 3
        right = (2 * hi + lo) / 3
        if bnd(left) > bnd(right):
            hi = right
        else:
            lo = left
    lb = max(bnd(lo), bnd(hi), bnd(p0), bnd(0.0))
    # For any interval [x,y], G(p) <= G(y) by monotone weights.
    # Evaluate by independent binomial expectation, with H(p) <= H(x).
    stack = [(0.0, 1.0)]
    ub = 0.0
    coeff = [v * math.comb(m, i) for i, v in enumerate(a)]
    while stack:
        x, y = stack.pop()
        high = H(x) * math.fsum((c * y ** i * (1 - y) ** (m - i) for i, c in enumerate(coeff)))
        if high <= lb + tol:
            ub = max(ub, high)
            continue
        assert y - x > 1e-10, (m, k, p0, u, d, lb, high)
        mid = (x + y) / 2
        stack.extend([(x, mid), (mid, y)])
    assert lb - 1e-07 <= reported <= ub + 1e-07
    return ub - lb


def panel():
    count = 0
    for n in range(2, 9):
        for k in range(1, n):
            for m in range(1, n - k + 1):
                # Enumerate every binary flag vector against a fixed assignment
                # and condition on its count. This is the dual lower witness.
                z = [0] * (n + 1)
                for v in itertools.product([0, 1], repeat=n):
                    z[sum(v)] += all(v[:m]) and (not all(v[m:m + k]))
                assert abs(finite(n, k, m) - max((t / math.comb(n, j) for j, t in enumerate(z)))) < 1e-11
                count += 1
    return count


def main():
    rng = random.Random(8888)
    cases = [(m, k, 0.95, 0.95, d) for m, k, d in itertools.product((1, 2, 4, 8, 16, 32, 64, 100), (1, 5), (0, 0.1))]
    cases += [(rng.choice([1, 2, 3, 7, 13, 31]), rng.randint(1, 10), rng.uniform(0.08, 0.98), rng.uniform(0.1, 0.99), rng.choice([0, 0.06, 0.25, 0.8])) for _ in range(68)]
    print('Finite panel cases (dual)', panel())
    print('Count gate cases, maximum numerical bracket width', len(cases), max((certify(*case) for case in cases)))


if __name__ == '__main__':
    main()
