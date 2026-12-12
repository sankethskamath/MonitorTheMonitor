"""Finite-panel protection and exact minimax for conditional iid binary probes.
Python stdlib. p = probability of a flag. delta bounds one-draw flag-rate deficit.
The proof in the report does not depend on floating point computations.
"""
import math


def pmf(m, p):
    return [math.comb(m, j) * p ** j * (1 - p) ** (m - j) for j in range(m + 1)]


def dot(a, b):
    return math.fsum((x * y for x, y in zip(a, b)))


def threshold(m, p0, u):
    w = pmf(m, p0)
    a = [0.0] * (m + 1)
    for j in range(m, -1, -1):
        if u <= 0:
            break
        a[j] = min(1.0, u / w[j]) if w[j] else 1.0
        u -= a[j] * w[j]
    return a


def risk(a, k, p, delta=0.0):
    return (1 - max(0, p - delta) ** k) * dot(a, pmf(len(a) - 1, p))


def slope(a, p):
    m = len(a) - 1
    return m * dot([y - x for x, y in zip(a, a[1:])], pmf(m - 1, p))


def minimax(m, k, p0, u, delta=0.0):
    if not (1 <= m <= 100 and k >= 1 and (0 < p0 < 1) and (0 < u < 1) and (0 <= delta <= 1)):
        raise ValueError()
    if delta >= p0:
        return ([u] * (m + 1), p0, u)
    t = p0 - delta
    need = u * k * t ** (k - 1) / (1 - t ** k)
    top = threshold(m, p0, u)
    if slope(top, p0) <= need:
        # Maximum of a log-concave objective on [delta,p0].
        x, y = (delta, p0)
        for _ in range(100):
            b, c = ((2 * x + y) / 3, (x + 2 * y) / 3)
            if risk(top, k, b, delta) > risk(top, k, c, delta):
                y = c
            else:
                x = b
        p = (x + y) / 2
        return (top, p, risk(top, k, p, delta))
    w = pmf(m, p0)

    def tilt(beta):
        # Choose offset so average under honest probes is u.
        lo, hi = (math.log(u) - m * beta, 0.0)

        def weights(offset):
            return [math.exp(min(0.0, offset + beta * j)) for j in range(m + 1)]
        for _ in range(75):
            mid = (lo + hi) / 2
            if dot(weights(mid), w) < u:
                lo = mid
            else:
                hi = mid
        return weights((lo + hi) / 2)
    lo, hi = (0.0, 1.0)
    while slope(tilt(hi), p0) < need and hi < 128:
        hi *= 2
    for _ in range(64):
        mid = (lo + hi) / 2
        if slope(tilt(mid), p0) < need:
            lo = mid
        else:
            hi = mid
    a = tilt((lo + hi) / 2)
    return (a, p0, risk(a, k, p0, delta))


def strict(m, k):
    return k / (m + k) * (m / (m + k)) ** (m / k)


def finite(n, k, m):
    # n finite items, k candidates, m probes drawn without replacement.
    # All flags on the m probes and at least one clear among k.
    if m + k > n or min(k, m) < 1:
        raise ValueError()
    return max((math.comb(j, m) / math.comb(n, m) * (1 - math.comb(j - m, k) / math.comb(n - m, k)) for j in range(m, n + 1)))


if __name__ == '__main__':
    print('k, m, strict risk, strict conditional clean @p0=.95, minimax @u=.95, shifted delta=.1')
    for k in (1, 5):
        for m in (1, 2, 4, 8, 16, 32, 64, 100):
            print(
                k, m,
                *[round(v, 6) for v in (strict(m, k), 0.95 ** m, minimax(m, k, 0.95, 0.95)[2], minimax(m, k, 0.95, 0.95, 0.1)[2])]
            )
    for k in (1, 5):
        for rr in (0.1, 0.01):
            j = 1
            while strict(j, k) > rr:
                j += 1
            print('target', rr, 'k', k, 'm', j, 'honest retention .95**m', 0.95 ** j)
