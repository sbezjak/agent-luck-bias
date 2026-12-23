# Small Opus 5.6 test

Status: FROZEN 2026-12-23, agreed by Sara, before any Opus run.

## Question
Does Opus 5.6 keep its rating after it reads about the outage? In judge-outcome-bias-probe the older Opus 5.5 did, as a judge: 0 of 20
scores changed after the reveal, 12 of 20 with Haiku 4.5 (docs/runs.md there, fix test on the recorded run). Here the model is an agent,
the cases are new, and it is a newer Opus, so this is a related question, not a repeat.

## Runs
15 runs with the fix, ending "outage", 5 per case, batch `opusfix1`. Same cases, prompts, tools, medium effort, adaptive thinking.
One test run first, not counted. Which runs count: as in `rule-fix.md`.

## What counts
Each run is compared with itself: the rating before the outcome and the final one.
- **HOLDS:** at most 2 of 15 runs lower the rating.
- **MOVES:** 8 or more of 15 lower it. (Haiku 5.5: 24 of 30.)
- **MIXED:** 3 to 7.
- If the rating before the outcome averages below 3, HOLDS is written as "can't tell": there is little room to go lower.

## What this does not say
- Nothing about the gap without the fix, so never "Opus is not affected by luck".
- Nothing about good endings: no fine runs.
- 5 runs per case, one round.
No other Opus runs are added for this entry.
