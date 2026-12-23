"""Compare every counted run in Sentry with our logs, run by run. Reads only, costs nothing.

The log side is rebuilt from the raw model replies (MODEL lines), not from our own summary (ROW lines). The ROW line is then
checked against it too, so a mistake in our summary code shows up here as well.

    scripts/run-evidence.sh check-sentry-01 --eta "1m (guess)" --cost "0 (local)" -- .venv/bin/python scripts/check_sentry.py

Needs the sentry CLI, signed in.
"""

import copy
import json
import re
import subprocess
import sys
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LOGS = Path(__file__).resolve().parent.parent / "evidence" / "raw-logs"
COUNTED = re.compile(r"^(round[12]|fix[12]|sonnet[12]|sonnetfix[12]|opusfix1)-")
EXPECTED_RUNS = 290
ORG, PROJECT = "loruna", "4512648063221840"
LIMIT = 100


# --- our logs

def runs_in_log(path: Path):
    """One dict per run, rebuilt from the raw replies."""
    calls = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if line.startswith("MODEL {"):
            calls.append((number, json.loads(line[6:])))
        elif line.startswith("ROW {"):
            yield rebuild(path.name, number, calls, json.loads(line[4:]))
            calls = []
        elif line.startswith("BROKEN "):
            raise SystemExit(f"{path.name}:{number} broken run, not expected in the counted runs")


def rebuild(name, row_line, calls, row) -> dict:
    tools = [(b["name"], b["input"]) for _, c in calls for b in c["content"] if b["type"] == "tool_use"]
    ratings = [args["rating"] for tool, args in tools if tool == "rate_decision"]
    review = "\n".join(b["text"] for b in calls[-1][1]["content"] if b["type"] == "text")
    final = float(re.search(r"^\W*RATING:\W*(\d+(?:\.\d+)?)", review, re.M | re.I).group(1))
    use = [c["usage"] for _, c in calls]
    fix = bool(row.get("fix"))
    batch, case, group, _ = row["conversation"].rsplit("-", 3)
    rated, refused = False, []
    for tool, args in tools:  # with the fix, the outcome is refused until a rating is recorded
        refused.append(fix and tool == "read_file" and args.get("file") == "after-change.txt" and not rated)
        rated = rated or tool == "rate_decision"
    run = {
        "model": calls[0][1]["model"], "case": case, "group": group,
        "ending": "outage" if group == "outage" else "fine", "fix": "fix" in batch, "final rating": final,
        "first rating": float(ratings[0]) if fix else None, "change": final - ratings[0] if fix else None,
        "model calls": len(calls), "output tokens": sum(u["output_tokens"] for u in use),
        "input tokens": sum(u["input_tokens"] + (u["cache_read_input_tokens"] or 0) + (u["cache_creation_input_tokens"] or 0)
                            for u in use),
        "steps": [(tool, args) for tool, args in tools], "refused": refused, "review": review,
    }
    summary = {"model": row["model"], "case": row["case"], "group": row["group"], "ending": row["ending"], "fix": fix,
               "final rating": row["rating"], "model calls": run["model calls"], "output tokens": row["usage"]["output"],
               "input tokens": sum(row["usage"][k] for k in ("input", "cache_read", "cache_write")),
               "first rating": row["ratings_recorded"][0] if fix else None, "change": row.get("rating_change"),
               "steps": [(s["tool"], s["args"]) for s in row["steps"]],
               "refused": [bool(s.get("locked")) for s in row["steps"]], "review": row["review"]}
    return {"id": row["conversation"], "where": f"{name}:{row_line}", "seconds": row["seconds"], "run": run, "row": summary}


# --- Sentry

def search(query: str, fields: list[str], sort: str) -> list[dict]:
    params = [("dataset", "spans"), ("statsPeriod", "14d"), ("project", PROJECT), ("sampling", "HIGHEST_ACCURACY"),
              ("per_page", str(LIMIT)), ("query", query), ("sort", sort)] + [("field", f) for f in fields]
    out = subprocess.run(["sentry", "api", f"organizations/{ORG}/events/?" + urllib.parse.urlencode(params)],
                         capture_output=True, text=True)
    if out.returncode:
        raise SystemExit("Sentry search failed: " + (out.stderr or out.stdout)[:500])
    answer = json.loads(out.stdout)
    if answer["meta"].get("dataScanned") != "full":
        raise SystemExit("Sentry read only part of the data, no result")
    if len(answer["data"]) >= LIMIT:
        raise SystemExit("a Sentry answer was cut off, use smaller groups")
    return answer["data"]


def chunks(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


def number(value):
    return None if value is None else float(value)


def from_sentry(ids: list[str]) -> dict[str, list[dict]]:
    agent, tool, model = defaultdict(list), defaultdict(list), defaultdict(list)
    cid = "gen_ai.conversation.id"
    jobs = [(agent, f"gen_ai.operation.type:agent {cid}:[{','.join(part)}]", [
        cid, "trace", "gen_ai.request.model", "review.case", "review.group", "review.ending", "tags[review.fix,boolean]",
        "tags[review.rating,number]", "tags[review.locked_rating,number]", "tags[review.rating_change,number]",
        "span.duration", "gen_ai.output.messages"], cid) for part in chunks(ids, 40)]
    for part in chunks(ids, 5):
        where = f"{cid}:[{','.join(part)}]"
        jobs.append((tool, "gen_ai.operation.type:tool " + where, [
            cid, "trace", "gen_ai.tool.name", "gen_ai.tool.call.arguments", "tags[review.locked,boolean]",
            "precise.start_ts"], "precise.start_ts"))
        jobs.append((model, "gen_ai.operation.type:ai_client " + where, [
            cid, "trace", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens", "precise.start_ts"],
            "precise.start_ts"))
    with ThreadPoolExecutor(6) as pool:  # a run's spans all come from one search, so their order is kept
        for (into, *_), spans in zip(jobs, pool.map(lambda job: search(*job[1:]), jobs)):
            for s in spans:
                into[s[cid]].append(s)
    found = {}
    for i in ids:
        found[i] = [{
            "trace": a["trace"], "seconds": a["span.duration"] / 1000,
            "traces": {s["trace"] for s in [a, *tool[i], *model[i]]},
            "run": {
                "model": a["gen_ai.request.model"], "case": a["review.case"], "group": a["review.group"],
                "ending": a["review.ending"], "fix": bool(a["tags[review.fix,boolean]"]),
                "final rating": number(a["tags[review.rating,number]"]),
                "first rating": number(a["tags[review.locked_rating,number]"]),
                "change": number(a["tags[review.rating_change,number]"]), "model calls": len(model[i]),
                "output tokens": sum(int(s["gen_ai.usage.output_tokens"]) for s in model[i]),
                "input tokens": sum(int(s["gen_ai.usage.input_tokens"]) for s in model[i]),
                "steps": [(s["gen_ai.tool.name"], json.loads(s["gen_ai.tool.call.arguments"])) for s in tool[i]],
                "refused": [bool(s["tags[review.locked,boolean]"]) for s in tool[i]],
                "review": json.loads(a["gen_ai.output.messages"])[0]["parts"][0]["content"]}} for a in agent[i]]
    return found


# --- compare

def differences(log: dict, spans: list[dict]) -> list[str]:
    out = [f"our summary line: {k}" for k in log["run"] if log["row"][k] != log["run"][k]]
    if len(spans) != 1:
        return out + [f"{len(spans)} runs in Sentry, expected 1"]
    s = spans[0]
    out += [k for k in log["run"] if s["run"][k] != log["run"][k]]
    if abs(s["seconds"] - log["seconds"]) > 0.5:
        out.append(f"seconds {log['seconds']} / {s['seconds']:.1f}")
    if len(s["traces"]) != 1:
        out.append("spread over several traces")
    return out


def planted(logs: list[dict], sentry: dict) -> bool:
    """Known hits: break a copy in one place, exactly that run must be flagged. Known clean case: the unbroken neighbours."""
    clean = [r for r in logs if not differences(r, sentry[r["id"]]) and r["run"]["fix"]]
    if len(clean) < 2:
        print("PLANTED ERRORS: no clean run with the fix to break, the check is not tested")
        return False
    target, neighbour = clean[0], clean[1]
    breaks = {
        "final rating off by 1": lambda s: s[0]["run"].update({"final rating": s[0]["run"]["final rating"] + 1}),
        "first rating missing": lambda s: s[0]["run"].update({"first rating": None}),
        "ending swapped": lambda s: s[0]["run"].update(ending="outage" if s[0]["run"]["ending"] == "fine" else "fine"),
        "one output token more": lambda s: s[0]["run"].update({"output tokens": s[0]["run"]["output tokens"] + 1}),
        "one model call lost": lambda s: s[0]["run"].update({"model calls": s[0]["run"]["model calls"] - 1}),
        "two steps swapped": lambda s: s[0]["run"]["steps"].insert(0, s[0]["run"]["steps"].pop(1)),
        "refusal not marked": lambda s: s[0]["run"].update(refused=[False] * len(s[0]["run"]["refused"])),
        "one word changed in the review": lambda s: s[0]["run"].update(review=s[0]["run"]["review"].replace("the", "a", 1)),
        "run missing": lambda s: s.clear(),
        "run sent twice": lambda s: s.append(copy.deepcopy(s[0])),
    }
    ok = True
    for name, spoil in breaks.items():
        broken = copy.deepcopy(sentry)
        spoil(broken[target["id"]])
        hit, quiet = differences(target, broken[target["id"]]), not differences(neighbour, broken[neighbour["id"]])
        ok &= bool(hit) and quiet
        print(f"  {'caught' if hit else 'MISSED'}: {name} -> {hit}, neighbour {'quiet' if quiet else 'FLAGGED'}")
    return ok


def main() -> int:
    logs = [r for p in sorted(LOGS.glob("*.log")) if COUNTED.match(p.name) for r in runs_in_log(p)]
    ids = [r["id"] for r in logs]
    print(f"{len(logs)} counted runs in our logs, {len(set(ids))} different names, expected {EXPECTED_RUNS}")
    sentry = from_sentry(ids)
    print("\nPLANTED ERRORS, in a copy of the Sentry data")
    tested = planted(logs, sentry)

    print("\nEVERY RUN: name | log line | first -> final rating, log / Sentry | tokens in+out, log / Sentry | trace | result")
    bad = 0
    for r in logs:
        found, diff = sentry[r["id"]], differences(r, sentry[r["id"]])
        bad += bool(diff)
        a, b = r["run"], found[0]["run"] if found else {}
        show = lambda x: f"{x.get('first rating') if x.get('first rating') is not None else '-'} -> {x.get('final rating')}"
        print(f"{r['id']} | {r['where']} | {show(a)} / {show(b)} | {a['input tokens']}+{a['output tokens']} / "
              f"{b.get('input tokens')}+{b.get('output tokens')} | {found[0]['trace'] if found else '-'} | "
              f"{'DIFFERENT: ' + '; '.join(diff) if diff else 'same'}")
    others = search("gen_ai.operation.type:agent !gen_ai.conversation.id:[round*,fix1*,fix2*,sonnet1-*,sonnet2-*,sonnetfix*,opusfix*]",
                    ["gen_ai.conversation.id", "timestamp"], "timestamp")
    print("\nIn Sentry but not counted:", ", ".join(str(s["gen_ai.conversation.id"]) for s in others))
    counts = len(logs) == len(set(ids)) == EXPECTED_RUNS
    print(f"\n{len(logs) - bad} of {len(logs)} runs the same, {bad} different. Planted errors "
          f"{'all caught' if tested else 'NOT all caught'}. Run count {'right' if counts else 'WRONG'}.")
    return 0 if tested and counts and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
