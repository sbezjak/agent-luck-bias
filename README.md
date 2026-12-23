# agent-luck-bias

**Same decision, different luck.** An AI agent reviews what an engineer decided and rates the decision from 0 to 10. When the same decision
ended in an outage, it got a lower rating than when nothing happened. In the traces you can see when that happens: after the agent has read how it ended.

**Read the article:** [Two engineers made the same mistake. My agent blamed the unlucky one.](https://dev.to/sara_bezjak/two-engineers-made-the-same-mistake-my-agent-blamed-the-unlucky-one-2def) | **Watch the video:** [1:37 on YouTube](https://youtu.be/AWt9ZHkLpoI)

Made for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02) on DEV. The changes, the engineer and the booking site are made up.

Built with Claude Code, running Opus 5.6.

## Results

Average rating with Claude Haiku 5.5, over three changes. In each one the engineer breaks a team rule for a good reason.

| Version | Nothing happened | Outage | Log |
|---|---|---|---|
| No fix: the agent can read the ending before it rates | 4.9 | 2.6 | [lines 12-13](evidence/raw-logs/check-dashboard-13.log#L12-L13) |
| It has to rate first, but may change the rating | 3.9 | 3.3 | [lines 14-15](evidence/raw-logs/check-dashboard-13.log#L14-L15) |
| Only the first rating counts | 3.9 | 4.1 | [lines 16-17](evidence/raw-logs/check-dashboard-13.log#L16-L17) |

- After reading about an outage, Haiku lowered its own rating in 24 of 30 reviews, and in none of the 30 with a good ending ([log](evidence/raw-logs/compare-official.log#L24)).
- Sonnet 5.6 was swayed less, with a clear gap in one of three changes. With the fix, it lowered no rating (0 of 30), and neither did Opus 5.6 (0 of 15).
  Opus was not tested without the fix.
- The last row is how the design works, not a test result: the ending can't change a rating that was given before it.

**Limits**

- Three made-up changes are not a real team, and we don't know if the agent would find the risky changes in a normal week.
- The rules for what counts as a result (`rule*.md`) were written before the runs, but git can't prove it: the first commit came after all the counted runs.
  One exception: `rule-sonnet.md` was written after Sonnet's first round, and says so.
- "Only the first rating counts" is in none of these rules. It was added after Haiku's results.

## The fix

The agent reads files to review a change. One of them tells how it ended. With the fix, that file stays locked until the agent has given
its rating. Then it opens, and the agent writes its review. In the final design, only that first rating counts.

## Run it yourself

You need Python 3.13 (the version we used), an [Anthropic API key](https://platform.claude.com) and a free [Sentry](https://sentry.io) account. One review with the fix on Haiku 5.5 takes about 18 seconds and costs about $0.002.

1. Get the code and install it:

   ```bash
   git clone https://github.com/sbezjak/agent-luck-bias
   cd agent-luck-bias
   python3.13 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

2. In Sentry, create a Python project and copy its DSN. Then run `cp .env.example .env` and put the DSN and your Anthropic key into `.env`. Git ignores that file.

3. Review Robin's restart, the version that ended in an outage, with the fix:

   ```bash
   .venv/bin/python agent.py --case A --group outage --batch my1 --fix | .venv/bin/python scripts/show_run.py
   ```

   You see every file it opens, the blocked try, the rating before the ending and the one after. The rating won't drop every time: in our runs it did in 24 of 30.

   This is what it looks like: [demo/demo-agent-running.mp4](demo/demo-agent-running.mp4) (25 seconds, one extra run that is not part of the results, log: `evidence/raw-logs/trydemo-A-outage.log`). The [video on YouTube](https://youtu.be/AWt9ZHkLpoI) shows the same run, with a short tour through Sentry.

4. Look at the same review in Sentry: search for the conversation `my1-A-outage-01`. It can take a few minutes to show up.

5. Compare. `--group fine` is the lucky ending. Without `--fix` the ending is open from the start. `--case B` and `--case C` are the other two changes.

`.venv/bin/python -m pytest tests` runs the tests. They need no key and cost nothing.

## Known issue: the cost in Sentry was too low for two models

Seen on 2026-12-23. The token counts in Sentry match our logs exactly, the cost does not:

| Model | Sentry | Our logs, by Anthropic's price list |
|---|---|---|
| Haiku 5.5 | $0.21 | $0.21 |
| Sonnet 5.6 | $2.52 | $2.97 |
| Opus 5.6 | $0.46 | $0.64 |

Tokens written to the prompt cache were counted as $0 in part of the Sonnet runs and in all Opus runs.

**Most likely cause:** Sentry's public code reads prices from [models.dev](https://models.dev), where many sellers list the same model, and
keeps the last one. When we looked on December 23, the last seller for Sonnet 5.6 and Opus 5.6 had no price for cache writes, so it became $0.
The list keeps changing: a few hours later the price was there, and about an hour after that it was gone again. The old runs in Sentry showed the low cost the whole time. We can't see inside
Sentry, so this is not confirmed. Another user had already reported the same cause for the 5.5 models:
[getsentry/sentry#135758](https://github.com/getsentry/sentry/issues/135758).

**What to do:** compare the cost with your own logs or your bill. `python scripts/check_sentry_price.py` shows which seller is last right now (free, no key).

## Structure

| Folder or file | What it is |
|---|---|
| `agent.py`, `change_files.py`, `prompts/` | the agent, its three tools and its task |
| `cases/` | the three changes, each with two endings |
| `rule*.md` | the rules for what counts as a result, see Limits |
| `compare.py`, `compare_fix.py` | apply these rules to the logs |
| `scripts/` | save a run, show it in plain words, compare Sentry with the logs |
| `evidence/raw-logs/` | the full log of every run |
| `demo/` | a 25-second video of the agent running |
| `writing/sentry-quirks.md` | what surprised us in Sentry |
