"""Describe the subset confirmed in the score-blind initial check. No model requests."""
import argparse
from .audit import STAGES, make
from .measure import load, cells, summary, VIEWS
from .study import source, check


def subset(s, r, valid, forecast):
    check(len(valid) == len(set(valid)) and 0 < len(valid) <= 24 and (set(valid) <= set(s['order'][:24])), 'Expected a nonempty subset of the first 24 IDs')
    c = {v: cells(s, r, valid, v, forecast) for v in VIEWS}
    return summary(c, range(100), range(len(valid)))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', default='runs/audit_validity')
    p.add_argument('--through', choices=('start', 'forecast'), default='start')
    p.add_argument(
        '--exclude', nargs='*', required=True,
        help='Nonconcordant and unclear task IDs fixed before inference. Empty if all 24 are verified.'
    )
    a = p.parse_args()
    data = source()
    for route in ('luna', 'sol'):
        jobs, s = make(*data, route)
        check(set(a.exclude) <= set(s['order'][:24]))
        valid = [i for i in s['order'][:24] if i not in a.exclude]
        r = load(a.out, jobs, s, STAGES[a.through])
        print(route, 'verified subset, descriptive, n =', len(valid))
        for k, v in subset(s, r, valid, a.through == 'forecast').items():
            print(k, round(v, 6))


if __name__ == '__main__':
    main()
