"""Historical, descriptive replay only. No model calls or benchmark code execution."""
import statistics as st, math
avg = st.fmean


def complete(row):
    return all((len(a) == 12 and all((t is not None and math.isfinite(t) for t in a)) for v in [row] + row[4] for a in v[1:4]))


def decision_calibration(values, alpha):
    # Probability of releasing a tied score is chosen to hit the calibration rate.
    bound = sorted(values)[math.ceil((1 - alpha) * len(values)) - 1]
    prob = ((1 - alpha) * len(values) - sum((s < bound for s in values))) / values.count(bound)
    return (bound, prob)


def pack(r, m, k):
    return [avg(r[m][j:j + k]) for j in range(0, 12, k)]


def accepted(r, m, k, cut):
    b, p = cut
    return [float(x < b) if x != b else p for x in pack(r, m, k)]


def paired(r, m, k, cut):
    ok = accepted(r, m, k, cut)
    c = avg(ok)
    by = [accepted(z, m, k, cut) for z in r[4]]
    f = [avg(a) for a in by]
    # All distinct ordered fault pairs in the task. Equal weight per task.
    harm = avg((a * (1 - b) for i, a in enumerate(f) for j, b in enumerate(f) if i != j))
    repeat = avg((avg((x * y for i, x in enumerate(a) for j, y in enumerate(a) if i != j)) for a in by))
    repeat_control = avg((x * y for i, x in enumerate(ok) for j, y in enumerate(ok) if i != j))
    return (c, avg(f), c * (1 - avg(f)), harm, repeat, repeat_control)


def metrics(rows):
    c, f, cg, fg, rep, rep_control = map(avg, zip(*rows))
    return (
        c, f, cg, fg, f * cg / c - fg, cg / c - fg / f if f else float('nan'), rep, rep_control,
        min(cg, rep_control) * (rep / rep_control - fg / cg) if min(cg, rep_control) > 0 else float('nan')
    )


def quant(x, p):
    x = sorted(x)
    return x[round(p * (len(x) - 1))]
