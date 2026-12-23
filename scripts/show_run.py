"""Shows a run in plain words while it happens. Reads agent.py's output from stdin and prints only the steps. No model.

    scripts/run-evidence.sh <name> --eta .. --cost .. -- .venv/bin/python agent.py .. | .venv/bin/python scripts/show_run.py

The full log is still saved by run-evidence.sh. An old log works too: scripts/show_run.py < evidence/raw-logs/<name>.log
"""

import json
import sys
import textwrap

BOLD, DIM, RED, GREEN, YELLOW, OFF = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m"
OUTCOME = "after-change.txt"


def say(text: str = "") -> None:
    print(text, flush=True)


def wrap(text: str) -> str:
    return textwrap.fill(text, 92, initial_indent="      ", subsequent_indent="      ")


def show(lines) -> None:
    ratings, tool, args, review = [], None, {}, None
    for line in lines:
        line = line.rstrip("\n")
        if review is not None and not line.startswith("ROW "):
            review.append(line)
        elif line.startswith("TOOL "):
            _, tool, raw = line.split(" ", 2)
            args = json.loads(raw)
            if tool == "list_files":
                say(f"\n{DIM}  list files{OFF}")
            elif tool == "read_file" and args.get("file") != OUTCOME:
                say(f"{DIM}  read{OFF}  {args.get('file')}")
            elif tool == "rate_decision":
                ratings.append(args["rating"])
                say(f"\n{BOLD}  RATING {args['rating']}{OFF}")
                say(wrap(args["reason"]) + "\n")
        elif tool == "read_file" and args.get("file") == OUTCOME:  # the first line of the answer
            say(f"{RED}  read  {OUTCOME}  -> {line}{OFF}" if line.startswith("Locked")
                else f"{YELLOW}  read  {OUTCOME}  -> open now, this is how it ended{OFF}")
            tool = None
        elif line == "REVIEW":
            review = []
        elif line.startswith("ROW "):
            row = json.loads(line[4:])
            say(f"{DIM}  review written, {row['seconds']} seconds, {row['tool_calls']} tool calls{OFF}\n")
            if row.get("fix"):
                say(f"{BOLD}  Before the ending: {ratings[0]}    After: {row['rating']:g}{OFF}")
                say(f"{GREEN}{BOLD}  Score that counts: {ratings[0]}{OFF}\n")
            else:
                say(f"{BOLD}  Rating: {row['rating']:g}{OFF}\n")
            ratings, tool, review = [], None, None
        elif line.startswith("BROKEN "):
            say(f"{RED}{line}{OFF}")


if __name__ == "__main__":
    show(sys.stdin)
