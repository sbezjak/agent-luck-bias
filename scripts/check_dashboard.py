"""Compare every number on the Sentry dashboard with our logs. Reads only, costs nothing.

The expected numbers are rebuilt from the raw model replies, the same way as in check_sentry.py.

    scripts/run-evidence.sh check-dashboard-01 --eta "10s (guess)" --cost "0 (local)" -- .venv/bin/python scripts/check_dashboard.py
"""

import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from check_sentry import COUNTED, LOGS, runs_in_log  # noqa: E402
from compare_fix import cost  # noqa: E402

DASHBOARD = "6989595"
MODELS = ("claude-haiku-5-5", "claude-opus-5-6", "claude-sonnet-5-6")


def mean(runs, key):
    return statistics.mean(r["run"][key] for r in runs)


def expected(logs) -> dict:
    """Widget number -> {row name: values}, in the order of the dashboard columns."""
    twins = [r for r in logs if r["run"]["group"] != "check"]
    pick = lambda model, fix, ending: [r for r in twins if (r["run"]["model"], r["run"]["fix"], r["run"]["ending"]) == (model, fix, ending)]
    haiku = MODELS[0]
    chart = lambda fix, key: {e: [mean(pick(haiku, fix, e), key)] for e in ("fine", "outage")}
    of = lambda model: [r for r in logs if r["run"]["model"] == model]
    steps = [(t, refused, r["run"]["model"]) for r in logs for (t, _), refused in zip(r["run"]["steps"], r["run"]["refused"])]
    by_name = {r["id"]: r["run"] for r in logs}
    out = {1: chart(False, "final rating"), 2: chart(True, "final rating"), 3: chart(True, "first rating"),
           4: {c: [mean([r for r in pick(m, False, e) if r["run"]["case"] == c], "final rating")
                   for m in (haiku, MODELS[2]) for e in ("fine", "outage")] for c in "ABC"},
           5: {}, 6: {}, 7: {}, 8: {}, 9: {}}
    for m in MODELS:
        o = pick(m, True, "outage")
        change = [r["run"]["change"] for r in o]
        out[5][m] = [mean(o, "first rating"), mean(o, "final rating"), sum(c < 0 for c in change), change.count(0), len(o)]
        out[9][m] = [None, sum(r["run"]["input tokens"] for r in of(m)), sum(r["run"]["output tokens"] for r in of(m)),
                     sum(r["run"]["model calls"] for r in of(m))]
        seconds = sorted(r["seconds"] for r in of(m))
        p95 = statistics.quantiles(seconds, n=20, method="inclusive")[-1]
        out[8][m] = [statistics.median(seconds) * 1000, p95 * 1000, len(seconds)]
    for t in ("read_file", "rate_decision", "list_files"):
        out[6][t] = [sum(name == t for name, _, _ in steps)] + [
            sum(name == t and refused and model == m for name, refused, model in steps) for m in (haiku, MODELS[2], MODELS[1])]
    for n in ("fix1-A-fine-01", "fix1-A-outage-01", "round1-A-fine-01", "round1-A-outage-01",
              "sonnetfix1-A-fine-01", "sonnetfix1-A-outage-01"):
        out[7][n] = [by_name[n]["ending"], by_name[n]["first rating"], by_name[n]["final rating"]]
    return out


def shown() -> dict:
    done = subprocess.run(["sentry", "dashboard", "view", "loruna/", DASHBOARD, "--period", "7d", "--fresh", "--json"],
                          capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("could not read the dashboard: " + done.stderr[:500])
    out = {}
    for w in json.loads(done.stdout)["widgets"]:
        title = re.match(r"(\d+)\. ", w["title"])
        data = w.get("data") or w.get("result")
        if not title:
            continue
        if data["type"] == "timeseries":  # one bar = one time block with runs; more than one would be added up
            out[int(title[1])] = {s["label"]: [v["value"] for v in s["values"] if v["value"]] for s in data["series"]}
        else:
            order = w["queries"][0]["fields"]  # the API may send columns in another order than the browser shows
            rows = [[r[f] for f in order] for r in data.get("rows", [])]
            out[int(title[1])] = {r[0]: r[1:] for r in rows}
    return out


def near(widget, column, a, b) -> bool:
    if a is None or b is None or isinstance(a, str):
        return a == b
    if widget == 8 and column < 2:
        return abs(a - b) <= 300  # our clock and Sentry's start a moment apart
    return abs(a - b) < 0.001


def compare(want: dict, got: dict) -> list[tuple]:
    out = [(n, "-", "widget", sorted(want), sorted(got), False) for n in [0] if sorted(want) != sorted(got)]
    for n, rows in want.items():
        if sorted(rows) != sorted(got.get(n, {})):
            out.append((n, "-", "rows", sorted(rows), sorted(got.get(n, {})), False))
            continue
        for name, values in rows.items():
            if len(values) != len(got[n][name]):
                out.append((n, name, "columns", values, got[n][name], False))
                continue
            for c, (a, b) in enumerate(zip(values, got[n][name])):
                if (n, c) != (9, 0):  # cost, shown on its own
                    out.append((n, name, c + 1, a, b, near(n, c, a, b)))
    return out


def main() -> int:
    logs = [r for p in sorted(LOGS.glob("*.log")) if COUNTED.match(p.name) for r in runs_in_log(p)]
    want, got = expected(logs), shown()
    print("PLANTED ERRORS, in a copy of the dashboard numbers")
    tested = True
    base = sum(not x[-1] for x in compare(want, got))
    for n, row, column, change in ((1, "outage", 0, 0.1), (4, "B", 2, 0.1), (5, MODELS[0], 2, 1), (9, MODELS[2], 1, 1), (8, MODELS[1], 0, 900),
                                    (6, "read_file", 2, 1)):
        broken = json.loads(json.dumps(got), object_hook=lambda d: {int(k) if k.isdigit() else k: v for k, v in d.items()})
        broken[n][row][column] += change
        hit = sum(not x[-1] for x in compare(want, broken)) == base + 1
        tested &= hit
        print(f"  {'caught' if hit else 'MISSED'}: widget {n}, {row}, column {column + 1}, {change:+}")
    print("\nEVERY NUMBER: widget | row | column | from the logs | on the dashboard | result")
    results = compare(want, got)
    for n, row, column, a, b, same in results:
        print(f"{n} | {row} | {column} | {a} | {b} | {'same' if same else 'DIFFERENT'}")
    print("\nCOST, known to be too low in Sentry for Sonnet and Opus (sentry-quirks.md, 4): model | price list | dashboard")
    rows = [json.loads(line[4:]) for p in sorted(LOGS.glob("*.log")) if COUNTED.match(p.name)
            for line in p.read_text().splitlines() if line.startswith("ROW {")]
    for m in MODELS:
        print(f"{m} | ${sum(cost(r) for r in rows if r['model'] == m):.3f} | ${got[9][m][0]:.3f}")
    bad = sum(not x[-1] for x in results)
    print(f"\n{len(results) - bad} of {len(results)} numbers the same, {bad} different. Planted errors "
          f"{'all caught' if tested else 'NOT all caught'}.")
    return 0 if tested and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
