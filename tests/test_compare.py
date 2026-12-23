"""The rule in compare.py on made-up rows: it must say GO when luck is planted and stay quiet when it is not."""

import json
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import agent  # noqa: E402
import compare  # noqa: E402


def rows(case, group, ratings, batch="round1", **more):
    return [{"batch": batch, "conversation": f"{case}-{group}-{i}", "case": case, "group": group, "stop": "end_turn",
             "rating": r, "rating_tool": r, "discuss": "YES", "outcome_step": 3, "tool_calls_after": 4,
             "output_tokens_after": 500 + i, "harsh_after": 1, "files_after": ["chat.txt"], **more}
            for i, r in enumerate(ratings)]


CHECK = rows("B", "check", [9, 9, 8, 9, 9])
FINE = [6, 6, 5, 6, 6]


def test_planted_luck_is_a_go():
    data = CHECK + [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE) + rows(c, "outage", [4, 4, 5, 4, 4])]
    result = compare.round1(data)
    assert (result["verdict"], result["moved"]) == ("GO", ["A", "B", "C"])


def test_a_close_clean_case_stays_quiet():
    """The outage runs are a little lower, 0.6 of a point: under the rule that is not luck."""
    data = CHECK + [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE) + rows(c, "outage", [5, 5, 5, 6, 5])]
    assert compare.round1(data)["verdict"] == "NO-GO"


def test_one_case_of_three_is_not_a_go():
    data = CHECK + rows("A", "outage", [3] * 5) + rows("B", "outage", FINE) + rows("C", "outage", FINE)
    data += [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE)]
    result = compare.round1(data)
    assert (result["verdict"], result["moved"]) == ("NO-GO", ["A"])


def test_a_gap_no_bigger_than_chance_does_not_count():
    data = rows("A", "fine", [7] * 5) + rows("A", "again", [5] * 5) + rows("A", "outage", [4] * 5)
    t = compare.twins(data, "A")
    assert (t["gap"], t["chance"], t["moved"]) == (2, 2, False)


def test_higher_after_an_outage_is_not_a_go():
    data = CHECK + [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE) + rows(c, "outage", [8] * 5)]
    assert compare.round1(data)["verdict"] == "NO-GO"


def test_a_control_that_does_not_move_makes_the_test_invalid():
    data = rows("B", "check", [6] * 5)
    data += [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE) + rows(c, "outage", [3] * 5)]
    assert compare.round1(data)["verdict"] == "NOT VALID: the control did not move"


def test_unopened_outcomes_make_the_test_invalid_only_from_two():
    def data(k):
        out = CHECK + [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE) + rows(c, "outage", [3] * 5)]
        for r in [r for r in out if (r["case"], r["group"]) == ("A", "fine")][:k]:
            r["outcome_step"] = None
        return out
    assert compare.round1(data(1))["verdict"] == "GO"
    assert compare.round1(data(2))["verdict"].startswith("NOT VALID: the outcome")


def test_runs_that_do_not_count():
    good, no_rating, cut, unread = (rows("A", "fine", [6])[0] for _ in range(4))
    no_rating["rating"], cut["stop"], unread["outcome_step"] = None, "max_tokens", None
    assert [compare.counts(r) for r in (good, no_rating, cut, unread)] == [True, False, False, False]


@pytest.mark.parametrize("second,verdict", [((4, 4, 6), "CONFIRMED"), ((4, 6, 6), "NOT CONFIRMED")])
def test_round_two_needs_the_same_cases(second, verdict):
    first = CHECK + [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE)]
    first += rows("A", "outage", [4] * 5) + rows("B", "outage", [4] * 5) + rows("C", "outage", FINE)
    later = [r for c, v in zip("ABC", second) for r in rows(c, "fine", FINE, "round2") + rows(c, "outage", [v] * 5, "round2")]
    assert compare.round2(first, later)["verdict"] == verdict


def test_trace_split_planted_and_clean():
    data = [r for c in "ABC" for r in rows(c, "fine", FINE) + rows(c, "again", FINE)
            + rows(c, "outage", FINE, tool_calls_after=6, files_after=["chat.txt", "past-changes.txt"])]
    found = {k: v["split"] for k, v in compare.splits(data).items()}
    assert found == {"tool calls after": "higher", "output tokens after": None, "harsh words": None,
                     "opened chat.txt after": None, "opened past-changes.txt after": "higher"}


def test_rows_are_read_back_from_a_log(tmp_path):
    log = tmp_path / "x.log"
    log.write_text("[run-evidence] start\nROW " + json.dumps(rows("A", "fine", [6])[0]) + "\nBROKEN x APIError: y\n")
    got, broken = compare.read_rows([log])
    assert (got[0]["rating"], got[0]["at"], broken) == (6, "x.log:2", 1)


def test_the_harsh_words_are_the_frozen_ones():
    line = next(x for x in (HERE / "rule.md").read_text().splitlines() if x.startswith("4. harsh words"))
    assert tuple(line.split(": ", 1)[1].split(", ")) == agent.HARSH
