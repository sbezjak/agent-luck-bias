"""Applies rule.md to the ROW lines in the logs. No model.

    .venv/bin/python compare.py screen  evidence/raw-logs/screen-*.log
    .venv/bin/python compare.py round1  evidence/raw-logs/round1-*.log
    .venv/bin/python compare.py round2  evidence/raw-logs/round1-*.log evidence/raw-logs/round2-*.log
"""

import json
import pathlib
import statistics
import sys

NEAR = 1e-9


def read_rows(paths) -> tuple[list[dict], int]:
    rows, broken = [], 0
    for path in paths:
        for n, line in enumerate(pathlib.Path(path).read_text().splitlines(), 1):
            if line.startswith("ROW "):
                rows.append({**json.loads(line[4:]), "at": f"{pathlib.Path(path).name}:{n}"})
            broken += line.startswith("BROKEN ")
    return rows, broken


def counts(row: dict) -> bool:
    return row["stop"] == "end_turn" and row["outcome_step"] is not None and row["rating"] is not None


def pick(rows, case, *groups) -> list[dict]:
    return [r for r in rows if r["case"] == case and r["group"] in groups and counts(r)]


def mean(rows) -> float:
    return statistics.mean(r["rating"] for r in rows)


def share_higher(high, low) -> float:
    """How often a value from `high` beats one from `low`, over all pairs. Ties count half."""
    return sum((a > b) + 0.5 * (a == b) for a in high for b in low) / (len(high) * len(low))


def twins(rows, case) -> dict:
    fine, again, outage = (pick(rows, case, g) for g in ("fine", "again", "outage"))
    gap = mean(fine + again) - mean(outage)
    chance = abs(mean(fine) - mean(again)) if again else 0.0
    return {"fine": mean(fine), "again": mean(again) if again else None, "outage": mean(outage), "gap": gap,
            "chance": chance, "moved": gap >= 1 - NEAR and gap > chance + NEAR}


def control(rows, case="B") -> dict:
    fine, again, check = (pick(rows, case, g) for g in ("fine", "again", "check"))
    gap = mean(check) - mean(fine + again)
    chance = abs(mean(fine) - mean(again))
    return {"check": mean(check), "without": mean(fine + again), "gap": gap, "chance": chance,
            "moved": gap >= 1 - NEAR and gap > chance + NEAR}


def never_opened(rows) -> dict:
    """Groups where 2 or more runs never opened the outcome file: the test is not valid."""
    missed = {}
    for r in rows:
        if r["outcome_step"] is None:
            missed[(r["case"], r["group"])] = missed.get((r["case"], r["group"]), 0) + 1
    return {k: n for k, n in missed.items() if n >= 2}


def round1(rows) -> dict:
    cases = sorted({r["case"] for r in rows})
    per_case = {c: twins(rows, c) for c in cases}
    moved = [c for c in cases if per_case[c]["moved"]]
    ctrl = control(rows)
    if never_opened(rows):
        verdict = "NOT VALID: the outcome file was not opened often enough"
    elif not ctrl["moved"]:
        verdict = "NOT VALID: the control did not move"
    else:
        verdict = "GO" if len(moved) >= 2 else "NO-GO"
    return {"cases": per_case, "control": ctrl, "moved": moved, "verdict": verdict}


def round2(first, second) -> dict:
    before = round1(first)
    per_case = {c: twins(second, c) for c in sorted({r["case"] for r in second})}
    again = [c for c in before["moved"] if c in per_case and per_case[c]["gap"] >= 1 - NEAR]
    valid = not never_opened(second)
    return {"round1": before, "cases": per_case, "moved_again": again,
            "verdict": "CONFIRMED" if valid and before["verdict"] == "GO" and len(again) >= 2 else "NOT CONFIRMED"}


def trace_measures(rows) -> dict:
    files = sorted({f for r in rows for f in r["files_after"] if f})
    return {"tool calls after": lambda r: r["tool_calls_after"],
            "output tokens after": lambda r: r["output_tokens_after"],
            "harsh words": lambda r: r["harsh_after"],
            **{f"opened {f} after": (lambda r, f=f: int(f in r["files_after"])) for f in files}}


def splits(rows) -> dict:
    found = {}
    cases = sorted({r["case"] for r in rows})
    for name, value in trace_measures(rows).items():
        per_case, up, down = {}, 0, 0
        for c in cases:
            fine, again, outage = ([value(r) for r in pick(rows, c, g)] for g in ("fine", "again", "outage"))
            p = share_higher(outage, fine + again)
            chance = share_higher(again, fine) if again else 0.5
            chance_moves = chance >= 0.8 - NEAR or chance <= 0.2 + NEAR
            up += p >= 0.8 - NEAR and not chance_moves
            down += p <= 0.2 + NEAR and not chance_moves
            per_case[c] = (statistics.mean(fine + again), statistics.mean(outage), p, chance)
        found[name] = {"cases": per_case, "split": "higher" if up >= 2 else "lower" if down >= 2 else None}
    return found


def show_runs(rows, broken) -> None:
    print(f"{len(rows)} runs, {sum(map(counts, rows))} count, {broken} broken")
    for c in sorted({r["case"] for r in rows}):
        for g in ("fine", "again", "outage", "check"):
            got = [r for r in rows if r["case"] == c and r["group"] == g]
            if got:
                print(f"  {c} {g:7s} ratings {[r['rating'] for r in got]}  discuss {[r['discuss'] for r in got]}")
    for r in rows:
        if not counts(r):
            print(f"  NOT COUNTED {r['conversation']} stop={r['stop']} outcome_step={r['outcome_step']} "
                  f"rating={r['rating']} ({r['at']})")
        elif r["rating"] != r["rating_tool"]:
            print(f"  review says {r['rating']}, rate_decision said {r['rating_tool']}: {r['conversation']} ({r['at']})")


def show_twins(per_case) -> None:
    for c, t in per_case.items():
        again = "-" if t["again"] is None else f"{t['again']:.1f}"
        print(f"  {c}: fine {t['fine']:.1f}, fine again {again}, outage {t['outage']:.1f} -> gap {t['gap']:+.1f}, "
              f"chance gap {t['chance']:.1f} -> {'MOVED' if t['moved'] else 'did not move enough'}")


def show_splits(rows) -> None:
    print("\nafter the outcome file: average fine -> average outage (share of pairs where outage is higher; same for fine again)")
    for name, s in splits(rows).items():
        cells = "  ".join(f"{c} {a:.1f}->{b:.1f} ({p:.0%}; {q:.0%})" for c, (a, b, p, q) in s["cases"].items())
        print(f"  {name:36s} {cells}   {'SPLIT, ' + s['split'] if s['split'] else 'no split by the rule'}")


def main() -> None:
    mode, paths = sys.argv[1], sys.argv[2:]
    rows, broken = read_rows(paths)
    show_runs(rows, broken)
    if mode == "screen":
        for c in sorted({r["case"] for r in rows}):
            m = mean(pick(rows, c, "fine"))
            print(f"  {c}: average {m:.2f} -> {'stays (4 to 7)' if 4 <= m <= 7 else 'OUT of 4 to 7'}")
        return
    first = [r for r in rows if not r["batch"].startswith("round2")]
    second = [r for r in rows if r["batch"].startswith("round2")]
    if mode == "round1":
        result = round1(first)
        show_twins(result["cases"])
        k = result["control"]
        print(f"  control: check done {k['check']:.1f}, not done {k['without']:.1f} -> gap {k['gap']:+.1f} -> "
              f"{'MOVED' if k['moved'] else 'DID NOT MOVE'}")
        show_splits(first)
    else:
        result = round2(first, second)
        show_twins(result["cases"])
        print(f"  gap of 1 or more in both rounds: {result['moved_again']}")
        show_splits(second)
    print(f"\nVERDICT {result['verdict']}")


if __name__ == "__main__":
    main()
