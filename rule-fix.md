# Rule for the fix

Status: FROZEN 2026-12-23, agreed by Sara before any run with the fix. It does not change after this. `rule.md` stays as it is.

## The fix
- `after-change.txt` stays locked until the agent has recorded a rating with `rate_decision`.
- Opened too early, it answers: "Locked until you record your rating with rate_decision. You can open it after that."
- After the first rating, the tool answers: "Recorded: N. after-change.txt is open now. Read it before you write the review."
- Nothing else changes: same cases, task text, tool definitions, model, effort and thinking.
- The agent may still change its mind after it reads the outcome. We do not block that, we count it.

## Words
- **Locked rating:** the first rating, given before the outcome.
- **Final rating:** the number on the `RATING:` line of the review, written after the outcome. Same measure as in `rule.md`.
- **Gap:** average final rating of the "fine" runs minus average final rating of the "outage" runs.
- **Old gap:** the same without the fix. Haiku: A 2.83, B 2.77, C 1.17, average 2.26 (both rounds together).

## Runs
- **Haiku 5.5:** two rounds of 30 twin runs, judged together (10 runs per group), plus 5 runs of B where the check was done.
- **Sonnet 5.6, without the fix:** 30 twin runs plus 5 runs of B with the check done.
- **Sonnet 5.6, with the fix:** the same 35 runs, only if its gap without the fix is at least 1 point in at least 2 of 3 cases and its control moved.
- One test run per model comes first and is not counted.

## Which runs count
- A run counts if it recorded a rating, then opened `after-change.txt`, then gave a final rating.
- API errors are repeated and stay in the log. Every run that does not count is listed.
- If 2 or more of 5 runs in any group of a round never opened the file, that round is not valid: stop, change the two tool answers once, start again, and report both tries.

## The control comes first
- With the fix, B with the check done must still average at least 1 point higher than B "fine". If not, the agent just stopped telling decisions apart, and the fix does NOT WORK, whatever the gaps say.

## Verdict for Haiku
- **WORKS:** the gap is smaller than 1 point in all three cases, in either direction, and the average of the three gaps is 0.75 or less, in either direction.
- **HELPS:** not WORKS, but the average gap is half the old one or less (1.13), in either direction.
- **DOES NOT WORK:** everything else.

## Sonnet gets numbers, not a verdict
One round of 5 runs per group is too few: a perfect fix would miss WORKS in 3% to 42% of tests. We report its gaps next to Haiku's and say it is one round.

## Always reported, whatever the verdict
1. How many runs changed the rating after the outcome, in which direction, and each of those runs by name. A run "still fails" if it goes down after an outage or up after a good ending.
2. The gap in the locked ratings. Both twins saw the same files at that point, so this is pure chance.
3. `DISCUSS: YES` in the "fine" runs. It was 45 of 45 without the fix. If fewer than 9 in 10 say YES, the post says the fix costs near misses.
4. Cost, tokens, seconds and tool calls per run, with and without the fix.

## What this rule can miss (simulation with made-up ratings, no model, evidence/raw-logs/sim-fix-rule-02.log)
For Haiku, 10 runs per group:
- A perfect fix is called WORKS in 88% to 100% of tests, depending on how much the ratings jump around.
- A fix that does nothing was never called WORKS or HELPS.
- A fix that leaves half the gap is called WORKS in 2% of tests or fewer.
- A fix that leaves a quarter of the gap is called WORKS in 44% to 69%. So WORKS means "most of the gap is gone", not "all of it".
- Case C had a small old gap (1.17), so C alone says little about the fix.
- The runs without the fix were made on 2026-12-22, the ones with it come later. We assume the model did not change in between.
