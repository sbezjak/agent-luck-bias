# Extra Sonnet runs

Status: FROZEN 2026-12-23, agreed by Sara. Written after Sonnet's first round without the fix, before the 95 runs below.
`rule.md` and `rule-fix.md` stay as they are.

## Why this note exists
`rule-fix.md` told us to stop with Sonnet: luck moved it by 1 point or more in only 1 of 3 cases (compare-sonnet1.log, average
gap 0.80). We go on anyway, to fill in the same table for both models. The post says so. Whatever comes out is reported.

## Runs (Sonnet 5.6, same cases, prompts, tools, effort and thinking as before)
- `sonnet2`: a second round without the fix, 30 twin runs.
- `sonnetfix1`: with the fix, 30 twin runs plus 5 runs of B with the check done.
- `sonnetfix2`: with the fix, 30 twin runs.
Which runs count, and when a round is not valid: as in `rule-fix.md`.

## What we look at
1. **Without the fix:** the gaps over both rounds together. By `rule.md` luck on Sonnet can no longer be "confirmed", because
   round 1 had only one case. We report the numbers.
2. **With the fix, main question:** in how many outage runs does Sonnet lower its rating after reading the outcome, and in how many
   fine runs does it raise it? (Haiku: 24 of 30 and 0 of 30.)
3. **Verdict on the fix**, compared with Sonnet's own old gap over both rounds:
   - If the old average gap is below 0.75: NO VERDICT, too little to fix.
   - The control must still be at least 1 point higher, otherwise DOES NOT WORK.
   - WORKS: the limits for Haiku (every gap smaller than 1, average 0.75 or less, in either direction) AND the average gap is half
     the old one or less. The second part is needed because Sonnet starts with a small gap: a fix that does nothing could almost pass
     the first part.
   - HELPS: only the second part is true. DOES NOT WORK: everything else.
4. A case where fine runs average below 4 is flagged: a small gap there means "can't tell".

## What this can miss
Sonnet's old gap is small, so chance matters more than for Haiku. The verdict is weak evidence, point 2 is the stronger one,
because it compares each run with itself.

After these runs no more Haiku or Sonnet runs are added.
