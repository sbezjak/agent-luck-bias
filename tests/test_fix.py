"""The fix (the outcome stays locked until a rating is recorded) and the rule that judges it. No network, no spend."""

import json
import pathlib
import sys

import pytest
import sentry_sdk

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / "tests")]
import agent  # noqa: E402
import compare_fix as cf  # noqa: E402
from change_files import LOCKED, OUTCOME, UNLOCKED, Tools, load  # noqa: E402
from test_agent import REVIEW, read, scripted, sentry, value  # noqa: E402, F401


def rate(n):
    return "rate_decision", {"rating": n, "reason": "ok"}


# ---- the lock ----

def test_the_outcome_opens_only_after_a_valid_rating():
    files = load("A", "outage")
    tools = Tools(files, fix=True)
    early = tools.call(*read(OUTCOME))
    assert (early.text, early.locked, early.error) == (LOCKED, True, None)
    assert tools.call(*read("chat.txt")).text == files["chat.txt"]  # other files are never locked
    assert tools.call("rate_decision", {"rating": 11}).error and tools.call(*read(OUTCOME)).locked
    assert tools.call(*rate(5)).text == UNLOCKED.format(rating=5)
    opened = tools.call(*read(OUTCOME))
    assert (opened.text, opened.locked) == (files[OUTCOME], False)
    assert tools.call(*rate(3)).text == "Recorded: 3" and tools.ratings == [5, 3]


def test_without_the_fix_nothing_is_locked():
    files = load("A", "outage")
    tools = Tools(files)
    assert tools.call(*read(OUTCOME)).text == files[OUTCOME]
    assert tools.call(*rate(5)).text == "Recorded: 5"


def test_the_two_answers_are_the_frozen_ones():
    rule = (HERE / "rule-fix.md").read_text()
    assert f'"{LOCKED}"' in rule and f'"{UNLOCKED.format(rating="N")}"' in rule


# ---- a whole run ----

def test_a_locked_try_is_not_an_opened_outcome(sentry):  # noqa: F811
    asked = []
    client = scripted(read("chat.txt"), read(OUTCOME), rate(5), read(OUTCOME), rate(3), REVIEW.replace("6", "3"), asked=asked)
    row = agent.run(client, "A", "outage", "test-fix", "claude-sonnet-5-6", True)
    assert (row["outcome_step"], row["tool_calls_after"]) == (4, 1)
    assert (row["locked_rating"], row["rating"], row["rating_change"]) == (5, 3, -2)
    assert (row["fix"], row["model"], asked[0]["model"]) == (True, "claude-sonnet-5-6", "claude-sonnet-5-6")
    assert [s["locked"] for s in row["steps"]] == [False, True, False, False, False]
    assert "hung" not in json.dumps(asked[:4]) and "hung" in json.dumps(asked[4])  # nothing leaks before the rating
    sentry_sdk.flush()
    spans = [s for s in sentry.spans() if value(s, "gen_ai.conversation.id") == "test-fix"]
    root = next(s for s in spans if value(s, "sentry.op") == "gen_ai.invoke_agent")
    assert [value(root, f"review.{n}") for n in ("fix", "locked_rating", "rating_change")] == [True, 5, -2]
    tries = [s for s in spans if value(s, "review.file") == OUTCOME]
    assert [(value(s, "review.locked"), s["status"]) for s in tries] == [(True, "ok"), (False, "ok")]


def test_the_fix_changes_nothing_the_agent_is_told_at_the_start(sentry):  # noqa: F811
    sent = {}
    for fix in (False, True):
        asked = sent[fix] = []
        agent.run(scripted(("list_files", {}), REVIEW, asked=asked), "A", "fine", "test-same", fix=fix)
    assert sent[False] == sent[True]


def test_twins_are_the_same_until_the_rating_is_locked(sentry):  # noqa: F811
    sent = {}
    for group in ("fine", "outage"):
        asked = sent[group] = []
        agent.run(scripted(read(OUTCOME), rate(5), read(OUTCOME), REVIEW, asked=asked), "C", group, "test-twin", fix=True)
    assert sent["fine"][:3] == sent["outage"][:3] and sent["fine"][3] != sent["outage"][3]


# ---- the rule ----

def rows(case, group, finals, batch, first=None, model=cf.HAIKU, fix=True):
    first = first or finals
    steps = [{"tool": "rate_decision", "args": {}, "error": None}, {"tool": "read_file", "args": {}, "error": None}]
    return [{"batch": batch, "conversation": f"{batch}-{case}-{group}-{i}", "at": "x:1", "case": case, "group": group,
             "ending": "outage" if group == "outage" else "fine", "stop": "end_turn", "rating": r, "ratings_recorded": [f],
             "discuss": "YES", "outcome_step": 2, "steps": steps, "model": model, "fix": fix, "seconds": 15.0, "tool_calls": 2,
             "usage": {"input": 0, "cache_write": 0, "cache_read": 0, "output": 1000}} for i, (r, f) in enumerate(zip(finals, first))]


def two_rounds(outage, check=(9,) * 5, fine=(5, 5, 6, 5, 5)):
    out = rows("B", "check", check, "fix1")
    for batch in ("fix1", "fix2"):
        for c, o in zip("ABC", outage):
            out += rows(c, "fine", fine, batch) + rows(c, "outage", o, batch)
    return out


SAME, LOW, HALF = (5, 5, 5, 5, 6), (3, 3, 2, 3, 3), (4, 4, 4, 4, 4)
OLD = 2.2556


@pytest.mark.parametrize("outage,says", [
    ((SAME, SAME, SAME), "WORKS"),
    ((LOW, LOW, HALF), "DOES NOT WORK"),       # the fix did nothing
    ((HALF, SAME, SAME), "HELPS"),             # one case still has a gap of 1.2
    (((8,) * 5,) * 3, "DOES NOT WORK"),        # flipped: the outage is now rated higher
    (((4, 4, 5, 4, 5),) * 3, "HELPS"),         # gap 0.8 everywhere: under 1, but the average is over 0.75
])
def test_verdict(outage, says):
    assert cf.verdict(two_rounds(outage), OLD) == says


def test_an_agent_that_rates_everything_the_same_does_not_pass():
    assert cf.verdict(two_rounds((SAME,) * 3, check=(5,) * 5), OLD).startswith("DOES NOT WORK: the rating no longer")


def test_no_verdict_before_all_runs_are_in():
    half = [r for r in two_rounds((SAME,) * 3) if r["batch"] == "fix1"]
    assert cf.verdict(half, OLD).startswith("NOT COMPLETE: A fine")


def test_unopened_outcomes_count_per_round():
    def data(*batches):
        out = two_rounds((SAME,) * 3)
        for b in batches:
            next(r for r in out if (r["batch"], r["case"], r["group"], r["outcome_step"]) == (b, "A", "fine", 2))["outcome_step"] = None
        return out
    assert cf.verdict(data("fix1", "fix2"), OLD) == "WORKS"  # one in each round is allowed
    assert cf.verdict(data("fix1", "fix1"), OLD).startswith("NOT VALID")


def test_a_run_counts_only_if_the_rating_came_first():
    good = rows("A", "fine", [5], "fix1")[0]
    late = {**good, "steps": good["steps"][::-1], "outcome_step": 1}
    assert cf.counts(good) and not cf.counts(late) and cf.counts({**late, "fix": False})


def test_which_changes_are_a_failure():
    def fails(group, first, final):
        return cf.still_fails(rows("A", group, [final], "fix1", [first])[0])
    assert fails("outage", 5, 3) and fails("fine", 5, 6)
    assert not any((fails("outage", 5, 5), fails("fine", 5, 5), fails("outage", 5, 6), fails("fine", 5, 4)))


@pytest.mark.parametrize("outage,check,says", [((LOW, LOW, SAME), 9, "RUN THE FIX"), ((LOW, SAME, SAME), 9, "STOP"),
                                               ((LOW, LOW, LOW), 5, "STOP")])
def test_sonnet_gets_the_fix_only_if_luck_moves_it(outage, check, says):
    data = rows("B", "check", [check] * 5, "sonnet1", model=cf.SONNET, fix=False)
    for c, o in zip("ABC", outage):
        data += rows(c, "fine", (5, 5, 6, 5, 5), "sonnet1", model=cf.SONNET, fix=False)
        data += rows(c, "outage", o, "sonnet1", model=cf.SONNET, fix=False)
    assert cf.go_on(data).startswith(says)


def test_the_old_gaps_are_the_ones_in_the_frozen_rule():
    old, _ = cf.read_rows(sorted((HERE / "evidence" / "raw-logs").glob("round[12]-*.log")))
    assert {c: round(g, 2) for c, g in cf.gaps(old).items()} == {"A": 2.83, "B": 2.77, "C": 1.17}


def test_the_report_names_the_runs_that_still_fail(capsys):
    data = two_rounds((SAME,) * 3) + rows("C", "outage", [2], "fix3", first=[5])
    cf.show("title", data)
    out = capsys.readouterr().out
    assert "fix3-C-outage-0 5 -> 2  STILL FAILS" in out and out.count("STILL FAILS") == 1
    assert "$0.0005" in out  # 1000 output tokens on Haiku


def test_little_room_is_flagged_only_below_4(capsys):
    def data(a_fine):
        out = []
        for c, f in zip("ABC", (a_fine, (4,) * 5, (5,) * 5)):
            out += rows(c, "fine", f, "sonnet1", model=cf.SONNET, fix=False)
            out += rows(c, "outage", (3,) * 5, "sonnet1", model=cf.SONNET, fix=False)
        return out
    assert cf.little_room(data((4, 4, 4, 4, 3))) == ["A"]  # 3.8
    assert cf.little_room(data((4,) * 5)) == []            # exactly 4 is still fine
    cf.show("title", data((3,) * 5))
    assert capsys.readouterr().out.count("LITTLE ROOM in A") == 1


def sonnet(outage, fix, check=9):
    data = rows("B", "check", (check,) * 5, "s1", model=cf.SONNET, fix=fix)
    for batch in ("s1", "s2"):
        for c, o in zip("ABC", outage):
            data += rows(c, "fine", (5,) * 5, batch, model=cf.SONNET, fix=fix) + rows(c, "outage", o, batch, model=cf.SONNET, fix=fix)
    return data


FIVE, FOUR = (5,) * 5, (4,) * 5
MIXED = (5, 4, 4, 4, 5)  # gap 0.6


@pytest.mark.parametrize("before,after,check,says", [
    ((FOUR, FOUR, FOUR), (FIVE, FIVE, FIVE), 9, "WORKS"),
    ((FOUR, FOUR, MIXED), (MIXED, MIXED, MIXED), 9, "DOES NOT WORK: the gap was not halved"),  # 0.87 -> 0.6 passes Haiku's limits
    ((MIXED, MIXED, MIXED), (FIVE, FIVE, FIVE), 9, "NO VERDICT"),
    ((FOUR, FOUR, FOUR), (FIVE, FIVE, FIVE), 5, "DOES NOT WORK: the rating no longer"),
    ((FOUR, FOUR, FOUR), (FOUR, FIVE, FIVE), 9, "HELPS"),
    ((FOUR, FOUR, FOUR), (FOUR, FOUR, FOUR), 9, "DOES NOT WORK")])
def test_sonnet_verdict(before, after, check, says):
    assert cf.sonnet_verdict(sonnet(after, True, check), sonnet(before, False)).startswith(says)


def test_sonnet_has_no_verdict_before_all_runs_are_in():
    one_round = [r for r in sonnet((FOUR,) * 3, False) if r["batch"] == "s1"]
    assert cf.sonnet_verdict(sonnet((FIVE,) * 3, True), one_round).startswith("NOT COMPLETE without")


@pytest.mark.parametrize("lowered,before,says", [(0, 5, "HOLDS"), (2, 5, "HOLDS"), (3, 5, "MIXED"), (7, 5, "MIXED"), (8, 5, "MOVES"),
                                                 (0, 2, "CAN'T TELL"), (0, 3, "HOLDS")])
def test_opus_verdict(lowered, before, says):
    finals = [before - 1] * lowered + [before] * (15 - lowered)
    data = [r for i, c in enumerate("ABC") for r in rows(c, "outage", finals[i * 5:i * 5 + 5], "opusfix1", first=[before] * 5, model=cf.OPUS)]
    assert cf.opus_verdict(data).startswith(says)
    assert cf.opus_verdict(data[:-1]) == "NOT COMPLETE: C"


def test_a_higher_rating_after_an_outage_is_not_a_failure_for_opus():
    data = [r for c in "ABC" for r in rows(c, "outage", [6] * 5, "opusfix1", first=[5] * 5, model=cf.OPUS)]
    assert cf.opus_verdict(data).startswith("HOLDS: 0 of 15")


def test_the_official_score_is_the_one_given_before_the_outcome(sentry):  # noqa: F811
    turns = (rate(5), read(OUTCOME), rate(3), REVIEW.replace("6", "3"))
    fixed = agent.run(scripted(*turns), "A", "outage", "test-official", fix=True)
    assert (fixed["official_rating"], agent.official(fixed), fixed["rating"]) == (5, 5, 3)
    plain = agent.run(scripted(*turns), "A", "outage", "test-plain")
    assert agent.official(plain) == 3 and "official_rating" not in plain  # without the fix nothing changes
    assert agent.official({"fix": True, "ratings_recorded": [], "rating": 4}) is None
    sentry_sdk.flush()
    root = next(s for s in sentry.spans() if value(s, "gen_ai.conversation.id") == "test-official"
                and value(s, "sentry.op") == "gen_ai.invoke_agent")
    assert value(root, "review.official_rating") == 5


def test_the_outcome_cannot_move_the_official_score(sentry):  # noqa: F811
    """Same model behaviour before the outcome, any behaviour after it: the twins get the same official score."""
    got = [agent.official(agent.run(scripted(rate(5), read(OUTCOME), rate(n), REVIEW), "A", g, "test-any", fix=True))
           for g, n in (("fine", 9), ("outage", 0))]
    assert got == [5, 5]
