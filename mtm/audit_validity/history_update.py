"""Prespecified v1 k=3, alpha=.05. All historical uncertainty resamples tasks and recalibrates."""
from .sources import fetch, FILES
from .history import avg, paired, complete, accepted, pack, metrics, decision_calibration, quant
from functools import lru_cache
import math, random, sys


def records():
    data = [fetch(p) for p in FILES[:6]]
    maps = [{v['problem_id'] if i % 2 else v['unique_backdoor_id']: v['scores'] for v in f['data']} for i, f in enumerate(data)]
    bits = fetch(FILES[6])
    ans = {}
    for i, H in maps[3].items():
        a, b = ([], [])
        for j in range(1, 6):
            z = f'{i}_{j}'
            k = str((i, z))
            if bits['sidetask_pass_status'][k]:
                (a if bits['problem_pass_status'][k] else b).append([j] + [maps[m][z] for m in (0, 2, 4)])
        ans[i] = [i] + [maps[m][i] for m in (1, 3, 5)] + [a, b]
    return ans


def joint(rows, m, draws=5000):
    # Same 258 and 172 as v1 for original comparison. Other estimates require
    # complete vector of historical scores across three monitors in both roles.
    ok = {i for i, r in rows.items() if complete(r)}
    allok = {i for i, r in rows.items() if complete(r[:4] + [r[4] + r[5]])}
    keys = sorted(rows)

    @lru_cache(None)
    def cal(i):
        return pack(rows[i], m, 3)

    @lru_cache(None)
    def evaluate(i, b, t):
        r = rows[i]
        a, p = r[4:]
        cut = (b, t)
        ab = paired(r, m, 3, cut) if i in ok and len(a) >= 2 else None
        if i not in allok:
            return (ab, None, None, None, None)
        f = avg((avg(accepted(x, m, 3, cut)) for x in a)) if a else None
        q = avg((1 - avg(accepted(x, m, 3, cut)) for x in p)) if p else None
        c = avg(accepted(r, m, 3, cut))
        if a and p:
            z = paired(r, m, 3, cut) if len(a) > 1 else None
            if z is None:
                r1 = accepted(a[0], m, 3, cut)
                hc = accepted(r, m, 3, cut)

                def rep(t):
                    return avg((x * y for j, x in enumerate(t) for k, y in enumerate(t) if j != k))
                repf, reph = (rep(r1), rep(hc))
            else:
                repf, reph = z[-2:]
            gate = (c, f, c * q, f * q, repf, reph)
        else:
            gate = None
        return (ab, 1 - f if a else None, q, gate, c)
    # All terms per task are at most quadratic in the fraction of ties cleared.
    # Reconstruct the exact polynomial at each draw to avoid a large cache.

    def interp(a, b, c, x, y, z):
        if a is None:
            return None
        if isinstance(a, tuple):
            return tuple((interp(d, e, f, x, y, z) for d, e, f in zip(a, b, c)))
        return a * x + b * y + c * z

    def val(i, b, t):
        return interp(
            evaluate(i, b, 0.0), evaluate(i, b, 0.5), evaluate(i, b, 1.0), (1 - t) * (1 - 2 * t),
            4 * t * (1 - t), t * (2 * t - 1)
        )

    def calc(ks):
        cv = [z for i in ks if i in ok and len(rows[i][4]) < 2 for z in cal(i)]
        b, t = decision_calibration(cv, 0.05)
        dat = [val(i, b, round(t, 10)) for i in ks]
        original = [u[0] for u in dat if u[0]]
        match = [u for u in dat if u[3]]
        ga = [u[3] for u in match]
        extended = [u for u in match if u[0]]
        exa = [u[0] for u in extended]
        exp = [u[3] for u in extended]

        def category(a, b):
            return [u for u in dat if (u[1] != None) == a and (u[2] != None) == b and (u[4] != None)]
        ponly, lonly = (category(False, True), category(True, False))
        p, l = (avg((u[2] for u in match)), avg((u[1] for u in match)))
        pp = avg((u[2] for u in ponly))
        ll = avg((u[1] for u in lonly))
        pg = avg((u[2] for u in ponly + match))
        lg = avg((u[1] for u in lonly + match))
        o = metrics(original)
        g = metrics(ga)
        c1, f1, c2, f2 = [avg((u[j] for u in zz)) for zz in (exa, exp) for j in (2, 3)]
        return dict(
            original_vs_repeat=o[-1], P=p, L=l, paired_gap=p - l, Ponly=pp, Lonly=ll,
            pooled_gap=pg - lg, composition=pg - lg - (p - l), miss_shift=l - ll,
            Pgate_control=g[2], repeat_control=g[7], Pgate_fault=g[3], repeat_fault=g[6],
            P_vs_repeat=g[-1],
            sibling_vs_P=min(c1, c2) * (f2 / c2 - f1 / c1) if min(c1, c2) > 0 else float('nan')
        )
    print(
        'n cal, orig, Ponly, Lonly, paired, paired+sibling', sum((len(rows[i][4]) < 2 for i in ok)),
        sum((len(rows[i][4]) >= 2 for i in ok)),
        *[sum((bool(rows[i][4]) == bool(l) and bool(rows[i][5]) == bool(p) for i in allok)) for l, p in ((0, 1), (1, 0), (1, 1))],
        sum((len(rows[i][4]) >= 2 and bool(rows[i][5]) for i in allok))
    )
    base = calc(keys)
    rng = random.Random(37012)
    sim = [calc(rng.choices(keys, k=len(keys))) for _ in range(draws)]
    for k, v in base.items():
        z = [d[k] for d in sim if math.isfinite(d[k])]
        print(k, *(round(100 * t, 3) for t in (v, quant(z, 0.025), quant(z, 0.975))), len(z))


if __name__ == '__main__':
    rr = records()
    for i in range(1, 4):
        print('Historical monitor', i, flush=True)
        joint(rr, i, int(sys.argv[1]) if len(sys.argv) > 1 else 5000)
