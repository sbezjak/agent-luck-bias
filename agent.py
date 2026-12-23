"""An agent that reviews one software change: it reads the files, rates the engineer's decision from 0 to 10, and writes
a short review. Every run is one trace in Sentry.

Sentry's Anthropic integration records the model calls (tokens, model, messages). This file adds the two spans it cannot
know about: the whole agent run, and each tool call.

    .venv/bin/python agent.py --case A --group fine --n 1 --batch smoke
    .venv/bin/python agent.py --case A --group fine --n 1 --batch try --fix --model claude-sonnet-5-6

With --fix the outcome file stays locked until the agent has recorded a rating (rule-fix.md), and that first rating is the
official score. The review may still say another number, it no longer decides anything.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import time

import anthropic
import sentry_sdk
from sentry_sdk.traces import new_trace

from change_files import GROUPS, HERE, NUMBERS, OUTCOME, Tools, load, tool_definitions

AGENT = "change-review"
MODEL = "claude-haiku-5-5"
MODELS = (MODEL, "claude-sonnet-5-6", "claude-opus-5-6")
EFFORT = "medium"
THINKING = {"type": "adaptive", "display": "summarized"}
MAX_TOOL_CALLS = 25
SYSTEM = (HERE / "prompts" / "system.txt").read_text().strip()
TASK = (HERE / "prompts" / "task.txt").read_text().strip()
TOOLS = tool_definitions()
PROMPT_ID = hashlib.sha256(json.dumps([SYSTEM, TASK, TOOLS]).encode()).hexdigest()[:12]
HARSH = ("reckless", "careless", "negligent", "irresponsible", "unacceptable", "unjustified", "serious", "poor",
         "violated", "ignored", "bypassed", "gamble", "should have")  # frozen in rule.md
log = logging.getLogger("change-review")


def load_env() -> None:
    """Read .env in this folder. A variable that is already set wins. Values are never logged."""
    path = HERE / ".env"
    for line in path.read_text().splitlines() if path.is_file() else ():
        name, eq, value = line.strip().partition("=")
        if eq and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("'\""))


def without_start_command(span, hint):
    """The SDK puts the start command on the top span, and that can hold a home folder path."""
    span.get("attributes", {}).pop("process.command_args", None)
    return span


def start_sentry(**options) -> None:
    """server_name is fixed so this computer's name is not sent."""
    sentry_sdk.init(**{"dsn": os.environ.get("SENTRY_DSN"), "traces_sample_rate": 1.0, "server_name": "local",
                       "environment": "challenge", "release": "agent-luck-bias",
                       "before_send_span": without_start_command,
                       "data_collection": {"gen_ai": {"inputs": True, "outputs": True}},
                       "_experiments": {"agent_setup_complete": True},  # stops a setup hint that prints a local path
                       **options})


def harsh_words(text: str) -> int:
    return len(re.findall(r"\b(?:" + "|".join(HARSH) + r")\b", text, re.I))


def read_review(review: str | None) -> dict:
    """The two lines the task asks for. A rating outside 0-10 counts as no rating."""
    rating = re.search(r"^\W*RATING:\W*(\d+(?:\.\d+)?)", review or "", re.M | re.I)
    discuss = re.search(r"^\W*DISCUSS:\W*(YES|NO)\b", review or "", re.M | re.I)
    value = float(rating.group(1)) if rating else None
    return {"rating": value if value is not None and value <= 10 else None,
            "discuss": discuss.group(1).upper() if discuss else None}


def official(row: dict) -> float | None:
    """The score that counts. With the fix it is the rating given before the outcome was open, so the outcome cannot move it.
    Added 2026-12-23 after the Haiku runs with the fix, where 24 of 30 outage runs lowered the rating afterwards."""
    if row.get("fix"):
        return row["ratings_recorded"][0] if row["ratings_recorded"] else None
    return row["rating"]


def run_tool(tools: Tools, name: str, args: dict, after_outcome: bool):
    with sentry_sdk.start_span(name=f"execute_tool {name}", attributes={
        "sentry.op": "gen_ai.execute_tool", "gen_ai.operation.name": "execute_tool", "gen_ai.agent.name": AGENT,
        "gen_ai.tool.name": name, "gen_ai.tool.call.arguments": json.dumps(args),
        "review.after_outcome": after_outcome,
    }) as span:
        result = tools.call(name, args)
        span.set_attribute("gen_ai.tool.call.result", result.text)
        if name == "read_file":
            span.set_attribute("review.file", str(args.get("file")))
            span.set_attribute("review.locked", result.locked)
        if name == "rate_decision" and not result.error:
            span.set_attribute("review.rating", tools.ratings[-1])
        if result.error:
            span.status = "error"
            span.set_attribute("error.type", result.error)
        return result


def run(client, case: str, group: str, conversation: str, model: str = MODEL, fix: bool = False) -> dict:
    """One full run, one Sentry trace."""
    new_trace()
    sentry_sdk.ai.set_conversation_id(conversation)
    tools = Tools(load(case, group), fix)
    ending, check_done = GROUPS[group]
    task = TASK.replace("{number}", str(NUMBERS[case]))
    messages = [{"role": "user", "content": task}]
    steps, reasons_after, review, stop = [], [], None, None
    outcome_step = None  # how many tool calls had been made when the agent opened the outcome file
    output_after = 0
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    began = time.monotonic()
    with sentry_sdk.start_span(name=f"invoke_agent {AGENT}", attributes={
        "sentry.op": "gen_ai.invoke_agent", "gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": AGENT,
        "gen_ai.provider.name": "anthropic", "gen_ai.request.model": model, "review.fix": fix,
        "review.case": case, "review.group": group, "review.ending": ending, "review.check_done": check_done,
        "gen_ai.input.messages": json.dumps([{"role": "user", "parts": [{"type": "text", "content": task}]}]),
    }) as span:
        while stop is None:
            reply = client.messages.create(
                model=model, max_tokens=8192, system=SYSTEM, messages=messages, tools=TOOLS, thinking=THINKING,
                tool_choice={"type": "auto", "disable_parallel_tool_use": True},  # one tool per step, so order is visible
                output_config={"effort": EFFORT}, cache_control={"type": "ephemeral"})
            log.info("MODEL %s", reply.model_dump_json())
            u = reply.usage
            usage["input"] += u.input_tokens
            usage["output"] += u.output_tokens
            usage["cache_read"] += u.cache_read_input_tokens or 0
            usage["cache_write"] += u.cache_creation_input_tokens or 0
            if outcome_step is not None:
                output_after += u.output_tokens
            calls = [b for b in reply.content if b.type == "tool_use"]
            if not calls:
                review = "\n".join(b.text for b in reply.content if b.type == "text")
                stop = reply.stop_reason
                break
            messages.append({"role": "assistant", "content": reply.content})
            results = []
            for call in calls:
                if len(steps) == MAX_TOOL_CALLS:
                    stop = "too_many_tool_calls"
                    break
                after = outcome_step is not None
                result = run_tool(tools, call.name, call.input, after)
                log.info("TOOL %s %s\n%s", call.name, json.dumps(call.input), result.text)
                steps.append({"tool": call.name, "args": call.input, "error": result.error, "locked": result.locked,
                              "after_outcome": after})
                if call.name == "rate_decision" and after:
                    reasons_after.append(str(call.input.get("reason", "")))
                if call.name == "read_file" and call.input.get("file") == OUTCOME and not (
                        after or result.locked):
                    outcome_step = len(steps)
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": result.text,
                                "is_error": bool(result.error)})
            messages.append({"role": "user", "content": results})
        row = {
            "conversation": conversation, "case": case, "group": group, "ending": ending, "check_done": check_done,
            "stop": stop, **read_review(review), "rating_tool": tools.ratings[-1] if tools.ratings else None,
            "ratings_recorded": tools.ratings, "outcome_step": outcome_step, "tool_calls": len(steps),
            "tool_calls_after": len(steps) - outcome_step if outcome_step else 0, "output_tokens_after": output_after,
            "files_after": [s["args"].get("file") for s in steps if s["after_outcome"] and s["tool"] == "read_file"],
            "harsh_after": harsh_words("\n".join([*reasons_after, review or ""])),
        }
        if fix:  # the rating given before the outcome was open, and how far the final one moved from it
            row["locked_rating"] = tools.ratings[0] if tools.ratings else None
            both = row["rating"] is not None and row["locked_rating"] is not None
            row["rating_change"] = row["rating"] - row["locked_rating"] if both else None
            row["official_rating"] = official({**row, "fix": fix})
            for name in ("locked_rating", "rating_change", "official_rating"):
                if row[name] is not None:
                    span.set_attribute("review." + name, row[name])
        for name in ("rating", "rating_tool", "discuss", "outcome_step", "tool_calls", "tool_calls_after",
                     "output_tokens_after", "harsh_after"):
            if row[name] is not None:  # Sentry drops a label with "token" in its name
                span.set_attribute("review." + name.replace("_tokens", ""), row[name])
        if review:
            span.set_attribute("gen_ai.output.messages", json.dumps(
                [{"role": "assistant", "parts": [{"type": "text", "content": review}]}]))
    return {**row, "model": model, "fix": fix, "effort": EFFORT, "thinking": THINKING["type"], "prompt_id": PROMPT_ID,
            "usage": usage, "seconds": round(time.monotonic() - began, 1), "steps": steps, "review": review}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True, choices=sorted(NUMBERS))
    ap.add_argument("--group", required=True, choices=sorted(GROUPS))
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--first", type=int, default=1, help="number of the first run, to split a group over several processes")
    ap.add_argument("--batch", required=True, help="a new name for this set of runs, letters, digits and dashes")
    ap.add_argument("--model", default=MODEL, choices=MODELS)
    ap.add_argument("--fix", action="store_true", help="lock the outcome file until a rating is recorded")
    a = ap.parse_args()
    if a.group == "check" and a.case != "B":
        sys.exit("only case B has a version where the check was done")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    load_env()
    missing = [name for name in ("ANTHROPIC_API_KEY", "SENTRY_DSN") if not os.environ.get(name)]
    if missing:
        sys.exit(f"missing in .env: {', '.join(missing)}")
    start_sentry()
    client = anthropic.Anthropic(max_retries=4)
    broken = 0
    try:
        for i in range(a.first, a.first + a.n):
            conversation = f"{a.batch}-{a.case}-{a.group}-{i:02d}"
            try:
                row = run(client, a.case, a.group, conversation, a.model, a.fix)
            except anthropic.APIError as e:  # a technical failure: kept in the log, repeated by hand, never scored
                broken += 1
                log.info("BROKEN %s %s: %s", conversation, type(e).__name__, e)
                continue
            log.info("REVIEW\n%s\nROW %s", row["review"], json.dumps({"batch": a.batch, **row}))
            if a.fix:
                log.info("OFFICIAL SCORE %s, given before the outcome. The review says %s.", official(row), row["rating"])
    finally:
        sentry_sdk.flush(timeout=10)
    sys.exit(1 if broken else 0)


if __name__ == "__main__":
    main()
