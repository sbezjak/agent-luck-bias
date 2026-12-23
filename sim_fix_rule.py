"""How often would the rule for the fix say WORKS, if the fix left a known share of the old gap? Made-up ratings, no model.

Old gaps per case are the ones measured without the fix, both rounds together (evidence/raw-logs/compare-round2.log).
sim-fix-rule-01.log is the first draft, judged on 5 runs per group: too few, a perfect fix often missed WORKS.
"""
import random
import statistics as st
from concurrent.futures import ProcessPoolExecutor

OLD = {"A": 2.83, "B": 2.77, "C": 1.17}
FINE = {"A": 5.5, "B": 5.1, "C": 4.1}
LEFT = (0, .25, .5, .75, 1)
SPREADS = (0.5, 0.8, 1.0)  # measured: 0.7 to 1.0 for fine, about 0.5 for outage
N = 4000


def gaps(rng, left, sd, n):
    """The gap per case when `left` of the old gap is still there, n runs per group."""
    def mean(mu):
        return st.fmean(min(10, max(0, round(rng.gauss(mu, sd)))) for _ in range(n))
    return [mean(FINE[c]) - mean(FINE[c] - left * OLD[c]) for c in OLD]


def works(g):
    return all(abs(x) < 1 for x in g) and abs(st.fmean(g)) <= 0.75


def helps(g):
    return not works(g) and abs(st.fmean(g)) <= st.fmean(OLD.values()) / 2


def table(sd):
    rng = random.Random(f"fix-{sd}")
    out = [f"\nspread of ratings sd={sd}", f"{'share of the old gap left':28s}" + "".join(f"{s:<8.0%}" for s in LEFT)]
    for n in (5, 10):
        tests = [[gaps(rng, s, sd, n) for _ in range(N)] for s in LEFT]
        for name, rule in (("WORKS", works), ("HELPS", helps)):
            out.append(f"{f'{name}, {n} runs per group':28s}" + "".join(f"{sum(map(rule, t)) / N:<8.3f}" for t in tests))
    return "\n".join(out)


if __name__ == "__main__":
    with ProcessPoolExecutor(3) as pool:
        print("\n".join(pool.map(table, SPREADS)))
