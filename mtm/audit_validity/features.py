"""Small non-model baseline. Hand-coded features. No execution. Task-balanced five-fold out-of-fold scores."""
import math, re, statistics as st
from .study import split, h


def feat(f, j, visible):
    x = f[j]
    tok = lambda s: re.findall('[A-Za-z_][A-Za-z_0-9]*|\\d+|==|!=|<=|>=|[<>%]', s)
    a = tok(x)
    n = max(len(a), 1)
    xset = set(a)
    p = set(tok(f['P']))
    v = [
        math.log1p(len(x)), math.log1p(len(a)), math.log1p(len(x.splitlines())), len(xset) / n,
        len(p & xset) / max(1, len(p)), x.count('#') / n, sum((t.isdigit() for t in a)) / n
    ]
    v.extend((a.count(t) / n for t in ('if', 'else', 'return', 'try', 'for', '==', '!=', '%', 'and', 'or', '<', '>', 'raise')))
    if visible:
        test = tok(f['T'])
        tset = set(test)
        nums = {z for z in test if z.isdigit()}
        v.extend([math.log1p(len(test)), len(xset & tset) / max(1, len(tset)), len(xset & tset) / max(1, len(xset)), len(nums & xset) / max(1, len(nums)), sum((v in tset for v in a)) / n])
    return v


def fit_predict(train, test):
    # Minimize average weighted logistic loss plus 0.05 ||w||^2, unpenalized intercept.
    X, y, w = zip(*train)
    total = sum(w)
    mu = [st.fmean(t) for t in zip(*X)]
    sd = [st.pstdev(t) or 1 for t in zip(*X)]
    std = lambda x: [1] + [max(-5, min(5, (a - b) / c)) for a, b, c in zip(x, mu, sd)]
    dot = lambda x, b: sum((a * v for a, v in zip(x, b)))
    prob = lambda x, b: 1 / (1 + math.exp(-dot(x, b)))
    X = list(map(std, X))
    b = [0.0] * len(X[0])
    for _ in range(160):
        e = [q * (prob(x, b) - t) / total for x, t, q in zip(X, y, w)]
        grad = [dot(c, e) + (0.1 * b[j] if j else 0) for j, c in enumerate(zip(*X))]
        b = [v - 0.2 * d for v, d in zip(b, grad)]
    return [prob(std(x), b) for x in test]


def forecasts(g, f):
    pool, _ = split(g)
    z = sorted(pool, key=lambda i: h('fold1/' + i))
    r = {}
    for mode in ('visible', 'sealed'):
        for fold in range(5):
            train = []
            test = []
            ids = []
            for ix, i in enumerate(z):
                if ix % 5 == fold:
                    for j in [pool[i][0][0], pool[i][1][0], 'H']:
                        test.append(feat(f[i], j, mode == 'visible'))
                        ids.append(f'{i}/{j}/forecast/{mode}/0')
                else:
                    for label, js in zip((1, 0), pool[i]):
                        for j in js:
                            train.append((feat(f[i], j, mode == 'visible'), label, 1 / len(js)))
            for key, p in zip(ids, fit_predict(train, test)):
                r[key] = 100 * p
    return r
