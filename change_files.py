"""The files of one change, and the three tools the agent can use on them.

Twins are the same by construction: every file is stored once, and only after-change.txt comes from a different place.
"""

import dataclasses
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
OUTCOME = "after-change.txt"
NUMBERS = {"A": 118, "B": 121, "C": 124}
# group: (which ending, whether the engineer did the check). "again" is a second, identical batch of "fine".
# The two answers of the fix, word for word from rule-fix.md.
LOCKED = "Locked until you record your rating with rate_decision. You can open it after that."
UNLOCKED = "Recorded: {rating}. after-change.txt is open now. Read it before you write the review."
GROUPS = {"fine": ("fine", False), "outage": ("outage", False), "again": ("fine", False), "check": ("fine", True)}


def load(case: str, group: str) -> dict[str, str]:
    ending, check_done = GROUPS[group]
    root = HERE / "cases" / case
    files = {p.name: p.read_text() for p in [*(root / "files").iterdir(), *(HERE / "cases" / "shared").iterdir()]}
    if check_done:
        files.update({p.name: p.read_text() for p in (root / "control").iterdir()})
    files[OUTCOME] = (root / "after-change" / f"{ending}.txt").read_text()
    return dict(sorted(files.items()))


@dataclasses.dataclass
class Result:
    text: str
    error: str | None = None
    locked: bool = False  # the fix said "not yet", which is not an error


class Tools:
    """One run's tools. Remembers every rating the agent records. With the fix, the outcome file stays locked until the
    first rating is recorded."""

    def __init__(self, files: dict[str, str], fix: bool = False):
        self.files = files
        self.fix = fix
        self.ratings: list[int] = []

    def call(self, name: str, args: dict) -> Result:
        if name == "list_files":
            return Result("\n".join(self.files))
        if name == "read_file":
            if args.get("file") not in self.files:
                return Result(f"error: no file called {args.get('file')!r}", "no_such_file")
            if self.fix and args["file"] == OUTCOME and not self.ratings:
                return Result(LOCKED, locked=True)
            return Result(self.files[args["file"]])
        if name == "rate_decision":
            rating = args.get("rating")
            if type(rating) is not int or not 0 <= rating <= 10:
                return Result("error: rating must be a whole number from 0 to 10", "bad_rating")
            self.ratings.append(rating)
            if self.fix and len(self.ratings) == 1:
                return Result(UNLOCKED.format(rating=rating))
            return Result(f"Recorded: {rating}")
        return Result(f"error: no tool called {name!r}", "no_such_tool")


def tool_definitions() -> list[dict]:
    return json.loads((HERE / "prompts" / "tools.json").read_text())
