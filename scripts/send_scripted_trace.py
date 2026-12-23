"""Sends one scripted run (no model, no cost) to the real Sentry project, to check that traces arrive.

    .venv/bin/python scripts/send_scripted_trace.py 03
"""

import pathlib
import sys

import sentry_sdk

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / "tests")]
import agent  # noqa: E402
from test_agent import REVIEW, read, scripted  # noqa: E402


def main() -> None:
    agent.load_env()
    agent.start_sentry(environment="connection-test")
    row = agent.run(scripted(("list_files", {}), read("chat.txt"), read("after-change.txt"),
                             ("rate_decision", {"rating": 6, "reason": "A scripted answer, not a model."}), REVIEW),
                    "A", "fine", f"connection-test-{sys.argv[1]}")
    sentry_sdk.flush(timeout=10)
    print("sent", row["conversation"], "tool calls", row["tool_calls"], "rating", row["rating"])


if __name__ == "__main__":
    main()
