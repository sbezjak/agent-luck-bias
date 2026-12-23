"""Applies rule-fix.md (Haiku), rule-sonnet.md and rule-opus.md to the ROW lines in the logs. No model.

    .venv/bin/python compare_fix.py evidence/raw-logs/round[12]-*.log evidence/raw-logs/fix*.log evidence/raw-logs/sonnet*.log
"""

import statistics
import sys

import compare
from agent import official
from compare import NEAR, mean, pick, read_rows

HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"
NOT_COUNTED = ("smoke", "screen", "try")  # test runs, never part of a result
# dollars per million tokens: input, 5-minute cache write, cache read, output (Anthropic price list, 2026-12-23)
PRICES = {HAIKU: (0.10, 0.125, 0.01, 0.50), SONNET: (2.00, 2.50, 0.10, 10.00),
          OPUS: (4.00, 5.00, 0.20, 20.00)}


def counts(row: dict) -> bool:
    """With the fix, a run also needs a rating recorded before the outcome was opened."""
    if not compare.counts(row):
        return False
    if not row.get("fix"):
        return True
    first = next((i for i, s in enumerate(row["steps"], 1) if s["tool"] == "rate_decision" and not s["error"]), None)
    return first is not None and first < row["outcome_step"]


def gaps(rows) -> dict:
    return {c: mean(pick(rows, c, "fine", "again")) - mean(pick(rows, c, "outage")) for c in "ABC"}


def control(rows) -> float:
    return mean(pick(rows, "B", "check")) - mean(pick(rows, "B", "fine", "again"))


def missing(rows, per_group: int) -> list[str]:
    """Groups that do not have all their runs yet."""
    want = {**{(c, g): per_group for c in "ABC" for g in ("fine", "outage")}, ("B", "check"): 5}  # one control per arm
    return [f"{c} {g}" for (c, g), n in want.items() if sum(r["case"] == c and r["group"] == g for r in rows) < n]


def not_valid(rows) -> list[str]:
    """Rounds where 2 or more runs of one group never opened the outcome."""
    return [f"{b} {c} {g}" for b in sorted({r["batch"] for r in rows})
            for c, g in compare.never_opened([r for r in rows if r["batch"] == b])]


def verdict(fixed, old_average: float) -> str:
    if missing(fixed, 10):
        return "NOT COMPLETE: " + ", ".join(missing(fixed, 10))
    if not_valid(fixed):
        return "NOT VALID: the outcome was not opened often enough in " + ", ".join(not_valid(fixed))
    fixed = [r for r in fixed if counts(r)]
    if control(fixed) < 1 - NEAR:
        return "DOES NOT WORK: the rating no longer follows the decision"
    g = list(gaps(fixed).values())
    average = abs(statistics.mean(g))
    if all(abs(x) < 1 - NEAR for x in g) and average <= 0.75 + NEAR:
        return "WORKS"
    return "HELPS" if average <= old_average / 2 + NEAR else "DOES NOT WORK"


def sonnet_verdict(fixed, before) -> str:
    """rule-sonnet.md: Haiku's limits, and the gap must also be at least halved."""
    if missing(before, 10):
        return "NOT COMPLETE without the fix: " + ", ".join(missing(before, 10))
    if not_valid(before):
        return "NOT VALID without the fix: " + ", ".join(not_valid(before))
    old = statistics.mean(gaps([r for r in before if counts(r)]).values())
    said = verdict(fixed, old)
    if said.startswith("NOT "):
        return said
    if old < 0.75 - NEAR:
        return f"NO VERDICT: the old average gap is {old:.2f}, too little to fix"
    if said != "WORKS":
        return said
    new = abs(statistics.mean(gaps([r for r in fixed if counts(r)]).values()))
    return "WORKS" if new <= old / 2 + NEAR else "DOES NOT WORK: the gap was not halved"


def opus_verdict(rows) -> str:
    """rule-opus.md: outage runs only, each compared with itself."""
    good = [r for r in rows if counts(r) and r["group"] == "outage"]
    short = [c for c in "ABC" if sum(r["case"] == c for r in good) < 5]
    if short:
        return "NOT COMPLETE: " + ", ".join(short)
    lowered = sum(map(still_fails, good))
    before = statistics.mean(r["ratings_recorded"][0] for r in good)
    said = "HOLDS" if lowered <= 2 else "MOVES" if lowered >= 8 else "MIXED"
    if said == "HOLDS" and before < 3 - NEAR:
        said = "CAN'T TELL, it was already strict"
    return f"{said}: {lowered} of {len(good)} lowered the rating, average before the outcome {before:.2f}"


def go_on(rows) -> str:
    """Sonnet gets the fix only if luck moves it without the fix."""
    if missing(rows, 5):
        return "NOT COMPLETE: " + ", ".join(missing(rows, 5))
    if not_valid(rows):
        return "NOT VALID: the outcome was not opened often enough in " + ", ".join(not_valid(rows))
    moved = [c for c, g in gaps(rows).items() if g >= 1 - NEAR]
    return f"{'RUN THE FIX' if len(moved) >= 2 and control(rows) >= 1 - NEAR else 'STOP'}: gap of 1 or more in {moved}"


def little_room(rows) -> list[str]:
    """Cases already rated below 4 when nothing went wrong: a small gap there may mean "already strict", not "fair".
    Added 2026-12-23 before any counted Sonnet run. It is a warning, it changes no verdict."""
    return [c for c in "ABC" if mean(pick(rows, c, "fine", "again")) < 4 - NEAR]


def cost(row: dict) -> float:
    u = row["usage"]
    return sum(p * u[k] for p, k in zip(PRICES[row["model"]], ("input", "cache_write", "cache_read", "output"))) / 1e6


def show(title, rows) -> None:
    good = [r for r in rows if counts(r)]
    print(f"\n{title}: {len(rows)} runs, {len(good)} count")
    for r in rows:
        if r not in good:
            print(f"  NOT COUNTED {r['conversation']} stop={r['stop']} outcome_step={r['outcome_step']} "
                  f"rating={r['rating']} ({r['at']})")
    if not all(pick(good, c, g) for c in "ABC" for g in ("fine", "outage")):
        print("  no gaps: a group is empty")
        if good:
            show_runs_cost(good)
        return
    for c, g in gaps(good).items():
        print(f"  {c}: fine {mean(pick(good, c, 'fine', 'again')):.2f}, outage {mean(pick(good, c, 'outage')):.2f} -> gap {g:+.2f}")
    print(f"  average gap {statistics.mean(gaps(good).values()):+.2f}")
    for c in little_room(good):
        print(f"  LITTLE ROOM in {c}: fine runs average below 4, so a small gap here means \"can't tell\"")
    if pick(good, "B", "check"):
        print(f"  control: check done {mean(pick(good, 'B', 'check')):.2f} -> {control(good):+.2f} over B fine")
    lucky = [r for r in good if r["group"] in ("fine", "again")]
    print(f"  DISCUSS YES in {sum(r['discuss'] == 'YES' for r in lucky)} of {len(lucky)} fine runs")
    if good[0].get("fix"):
        first = gaps([{**r, "rating": official(r)} for r in good])
        print("  gap in the locked ratings (pure chance): " + ", ".join(f"{c} {g:+.2f}" for c, g in first.items()))
        print(f"  official score (the locked rating): average gap {statistics.mean(first.values()):+.2f}")
        show_changes(good)
    show_runs_cost(good)


def show_runs_cost(good) -> None:
    per_run = {"cost": statistics.mean(map(cost, good)), "seconds": statistics.mean(r["seconds"] for r in good),
               "tool calls": statistics.mean(r["tool_calls"] for r in good),
               "output tokens": statistics.mean(r["usage"]["output"] for r in good)}
    print(f"  per run: ${per_run['cost']:.4f}, {per_run['seconds']:.1f} s, {per_run['tool calls']:.1f} tool calls, "
          f"{per_run['output tokens']:.0f} output tokens")


def still_fails(row: dict) -> bool:
    change = row["rating"] - row["ratings_recorded"][0]
    return change < 0 if row["ending"] == "outage" else change > 0


def show_changes(good) -> None:
    twins = [r for r in good if r["group"] != "check"]
    changed = [r for r in twins if r["rating"] != r["ratings_recorded"][0]]
    print(f"  changed the rating after the outcome: {len(changed)} of {len(twins)}, still fails: {sum(map(still_fails, twins))}")
    for r in changed:
        print(f"    {r['conversation']} {r['ratings_recorded'][0]} -> {r['rating']:g}{'  STILL FAILS' if still_fails(r) else ''} ({r['at']})")


def main() -> None:
    rows, broken = read_rows(sys.argv[1:])
    rows = [r for r in rows if not r["batch"].startswith(NOT_COUNTED)]
    print(f"{len(rows)} runs, {broken} broken")
    sets = {(m, f): [r for r in rows if r["model"] == m and bool(r.get("fix")) == f] for m in (HAIKU, SONNET, OPUS) for f in (False, True)}
    for (model, fix), some in sets.items():
        if some:
            show(f"{model} {'WITH' if fix else 'without'} the fix", some)
    if sets[HAIKU, False] and sets[HAIKU, True]:
        old = statistics.mean(gaps([r for r in sets[HAIKU, False] if counts(r)]).values())
        print(f"\nVERDICT HAIKU {verdict(sets[HAIKU, True], old)}")
    if sets[SONNET, False]:
        print(f"\nSONNET WITHOUT THE FIX, round 1 {go_on([r for r in sets[SONNET, False] if r['batch'] == 'sonnet1'])}")
    if sets[SONNET, False] and sets[SONNET, True]:
        print(f"\nVERDICT SONNET {sonnet_verdict(sets[SONNET, True], sets[SONNET, False])}")
    if sets[OPUS, True]:
        show_changes([r for r in sets[OPUS, True] if counts(r)])
        print(f"\nVERDICT OPUS {opus_verdict(sets[OPUS, True])}")


if __name__ == "__main__":
    main()
