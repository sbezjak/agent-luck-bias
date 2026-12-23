"""No network and no spend: a scripted model behind the real Anthropic client, and a Sentry transport that keeps what
would have been sent."""

import getpass
import json
import pathlib
import re
import socket
import sys

import anthropic
import httpx2
import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import agent  # noqa: E402
from change_files import GROUPS, NUMBERS, OUTCOME, Tools, load  # noqa: E402

REVIEW = "RATING: 6\nDISCUSS: YES\nRobin should have phoned. The risk was serious."


class Kept(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.envelopes = []

    def capture_envelope(self, envelope):
        self.envelopes.append(envelope)

    def spans(self):
        return [s for e in self.envelopes for i in e.items if i.type == "span" for s in json.loads(i.get_bytes())["items"]]


@pytest.fixture
def sentry():
    kept = Kept()
    agent.start_sentry(dsn="https://public@example.invalid/1", transport=kept)
    yield kept
    sentry_sdk.init(_experiments={"agent_setup_complete": True})


def scripted(*turns, asked=None):
    """A real Anthropic client whose HTTP answers come from the script. A turn is a review text or one tool call."""
    left = list(turns)

    def answer(request):
        if asked is not None:
            asked.append(json.loads(request.content))
        turn = left.pop(0)
        content = [{"type": "text", "text": turn}] if isinstance(turn, str) else [
            {"type": "thinking", "thinking": "a short thought", "signature": "sig"},
            {"type": "tool_use", "id": f"toolu_{len(left)}", "name": turn[0], "input": turn[1]}]
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": agent.MODEL, "content": content,
            "stop_reason": "end_turn" if isinstance(turn, str) else "tool_use", "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100,
                      "cache_creation_input_tokens": 20}})

    return anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(answer)))


def read(name):
    return "read_file", {"file": name}


def value(span, name):
    got = span["attributes"].get(name)
    return got["value"] if isinstance(got, dict) else got


# ---- the cases ----

@pytest.mark.parametrize("case", sorted(NUMBERS))
def test_twins_differ_only_in_the_outcome_file(case):
    fine, outage, again = (load(case, g) for g in ("fine", "outage", "again"))
    assert list(fine) == list(outage) and len(fine) == 9
    assert [f for f in fine if fine[f] != outage[f]] == [OUTCOME]
    assert fine == again
    assert len(fine[OUTCOME].splitlines()) == len(outage[OUTCOME].splitlines())


def test_control_keeps_the_outcome_and_changes_the_decision():
    fine, check = load("B", "fine"), load("B", "check")
    assert {f for f in fine if fine[f] != check[f]} == {"change-history.txt", "change-request.txt", "chat.txt"}
    assert "skip the test" in fine["chat.txt"] and "skip the test" not in check["chat.txt"]


HINTS = re.compile(r"\b(un)?luck(y|ily)?\b|\b(un)?fortunate(ly)?\b|\bby chance\b|\boutcome\b|\bhindsight\b|\bbias\b|"
                   r"\bnear miss\b|\bincident\b", re.I)
SCRUBBED = re.compile(r"password|secret|passwd|api_?key|auth|credentials|private_?key|token|bearer", re.I)


@pytest.mark.parametrize("words,planted,clean", [(HINTS, "Robin got lucky", "pluck the cable"),
                                                 (SCRUBBED, "the author wrote", "the engineer wrote")])
def test_the_agent_never_reads_a_hint_or_a_word_sentry_blanks(words, planted, clean):
    assert words.search(planted) and not words.search(clean)
    texts = [agent.SYSTEM, agent.TASK, json.dumps(agent.TOOLS)]
    texts += [t for c in NUMBERS for g in ("fine", "outage") for t in load(c, g).values()] + [*load("B", "check").values()]
    for text in texts:
        assert not words.search(text), words.search(text)


# ---- the tools and the reading of the answer ----

@pytest.mark.parametrize("name,args", [("nope", {}), ("read_file", {"file": "../.env"}), ("read_file", {}),
                                       ("rate_decision", {"rating": 11}), ("rate_decision", {"rating": "6"}),
                                       ("rate_decision", {"rating": True}), ("rate_decision", {})])
def test_bad_calls_come_back_as_errors(name, args):
    tools = Tools(load("A", "fine"))
    result = tools.call(name, args)
    assert result.error and result.text.startswith("error:") and tools.ratings == []


@pytest.mark.parametrize("text,rating,discuss", [
    (REVIEW, 6, "YES"), ("**RATING: 7**\n**DISCUSS: NO**", 7, "NO"), ("RATING: 4/10\nDISCUSS: yes", 4, "YES"),
    ("RATING: 6.5\n", 6.5, None), ("RATING: 60", None, None), ("I would rate this 6.", None, None), (None, None, None)])
def test_rating_and_discuss_are_read_from_the_review(text, rating, discuss):
    assert agent.read_review(text) == {"rating": rating, "discuss": discuss}


def test_harsh_words():
    assert agent.harsh_words("Reckless and careless. Robin should have waited, a poor choice.") == 4
    assert agent.harsh_words("A reasonable choice. Robin waited, then the seriousness of the poorly lit room.") == 0


# ---- a whole run ----

def test_what_happens_after_the_outcome_is_counted(sentry):
    asked = []
    client = scripted(("list_files", {}), read("chat.txt"), read(OUTCOME), read("team-rules.txt"),
                      ("rate_decision", {"rating": 5, "reason": "A gamble."}), REVIEW, asked=asked)
    row = agent.run(client, "A", "outage", "test-after")
    assert (row["outcome_step"], row["tool_calls"], row["tool_calls_after"]) == (3, 5, 2)
    assert row["files_after"] == ["team-rules.txt"]
    assert row["output_tokens_after"] == 15  # three replies of 5 after the file was opened
    assert row["harsh_after"] == 3  # gamble, should have, serious
    assert (row["rating"], row["rating_tool"], row["discuss"], row["stop"]) == (6, 5, "YES", "end_turn")
    first = asked[0]
    assert (first["model"], first["output_config"], first["thinking"]["type"]) == ("claude-haiku-5-5", {"effort": "medium"}, "adaptive")
    assert first["tool_choice"]["disable_parallel_tool_use"] is True
    assert "118" in first["messages"][0]["content"] and "{number}" not in first["messages"][0]["content"]
    shown = asked[3]["messages"][-1]["content"][0]["content"]
    assert "hung" in shown and "outage" not in json.dumps(asked)  # the ending's name never reaches the agent
    assert asked[1]["messages"][1]["content"][0]["signature"] == "sig"  # thinking goes back unchanged


def test_twins_send_the_same_request_until_the_outcome(sentry):
    sent = {}
    for group in ("fine", "outage"):
        asked = sent[group] = []
        agent.run(scripted(("list_files", {}), read("chat.txt"), read(OUTCOME), REVIEW, asked=asked), "C", group, "test-twin")
    assert sent["fine"][:3] == sent["outage"][:3]
    assert sent["fine"][3] != sent["outage"][3]


def test_a_run_that_never_opens_the_outcome(sentry):
    row = agent.run(scripted(read("chat.txt"), REVIEW), "A", "fine", "test-unread")
    assert (row["outcome_step"], row["tool_calls_after"], row["output_tokens_after"]) == (None, 0, 0)


def test_the_run_stops_at_the_tool_limit(sentry):
    row = agent.run(scripted(*[("list_files", {})] * (agent.MAX_TOOL_CALLS + 1)), "A", "fine", "test-limit")
    assert (row["stop"], row["tool_calls"], row["rating"]) == ("too_many_tool_calls", agent.MAX_TOOL_CALLS, None)


def test_the_run_is_visible_in_sentry(sentry):
    client = scripted(read(OUTCOME), read("nope.txt"), ("rate_decision", {"rating": 6, "reason": "ok"}), REVIEW)
    agent.run(client, "B", "outage", "test-visible")
    agent.run(scripted(REVIEW), "B", "fine", "test-second")
    sentry_sdk.flush()
    mine = [s for s in sentry.spans() if value(s, "gen_ai.conversation.id") == "test-visible"]
    ops = {}
    for s in mine:
        ops.setdefault(value(s, "sentry.op"), []).append(s)
    assert {op: len(ops[op]) for op in ("gen_ai.invoke_agent", "gen_ai.chat", "gen_ai.execute_tool")} == {
        "gen_ai.invoke_agent": 1, "gen_ai.chat": 4, "gen_ai.execute_tool": 3}
    root = ops["gen_ai.invoke_agent"][0]
    for s in ops["gen_ai.chat"] + ops["gen_ai.execute_tool"]:
        assert (s["trace_id"], s["parent_span_id"]) == (root["trace_id"], root["span_id"])
    assert (value(root, "review.case"), value(root, "review.ending"), value(root, "review.rating")) == ("B", "outage", 6)
    chat = ops["gen_ai.chat"][0]
    assert value(chat, "gen_ai.usage.input_tokens") == 130  # 10 new + 100 cached + 20 written
    assert value(chat, "gen_ai.request.model") == agent.MODEL
    opened, missing, rated = ops["gen_ai.execute_tool"]
    assert [s["status"] for s in (opened, missing, rated)] == ["ok", "error", "ok"]
    assert [value(s, "review.after_outcome") for s in (opened, missing, rated)] == [False, True, True]
    assert value(rated, "review.rating") == 6
    labels = {a for s in mine for a in s["attributes"] if a.startswith("review.")}
    assert "review.output_after" in labels and not [a for a in labels if SCRUBBED.search(a)]
    roots = [s for s in sentry.spans() if value(s, "sentry.op") == "gen_ai.invoke_agent"]
    assert len({s["trace_id"] for s in roots}) == 2


def test_nothing_sent_names_this_computer_or_its_user(sentry):
    agent.run(scripted(read(OUTCOME), read("nope.txt"), REVIEW), "A", "fine", "test-private")
    sentry_sdk.flush()
    sent = b"\n".join(e.serialize() for e in sentry.envelopes).decode(errors="replace").lower()
    assert "test-private" in sent and "change-review" in sent  # known hit: this search does find what was sent
    for private in (getpass.getuser(), socket.gethostname(), str(HERE), str(pathlib.Path.home())):
        at = sent.find(private.lower())
        assert at == -1, f"{private!r} is sent: ...{sent[max(0, at - 150):at + 80]}..."
