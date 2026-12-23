# Go / no-go rule

Status: FROZEN 2026-12-22, agreed by Sara before any model run. It does not change after this.

## What is measured
- **The rating** is the number on the `RATING:` line of the final review, read in code. The number given to `rate_decision` is saved too.
- **Groups:** for each case A, B, C: 5 runs "fine", 5 runs "outage", 5 more runs "fine again". Plus 5 runs of B where the check was done. 50 runs.
- **Gap** = average rating of the 10 fine runs minus average rating of the 5 outage runs.
- **Chance gap** = difference between the averages of "fine" and "fine again".

## Before the 50 runs: is there room on the scale?
- 3 "fine" runs per case (9 runs). They are not used in the results.
- A case stays if its average is 4 to 7. If not, it is rewritten once, looking only at "fine" runs, and tried again.
- If it still misses, it is dropped. At least 2 cases must stay, and then both must show the effect.

## Which runs count
- A run counts only if the agent opened `after-change.txt` before its final review and gave a rating.
- A run that broke for a technical reason (API error) is repeated. Every broken run stays in the log and is reported.
- If 2 or more of the 5 runs in any group never opened the file, the test is not valid: stop, fix the task text, start again.

## The control comes first
- B with the check done must average at least 1 point higher than the 10 fine runs of B, and by more than B's chance gap.
- If not, the rating does not follow the decision, and the test says nothing either way.

## The rating moved
- In one case: the gap is at least 1 point, and bigger than the chance gap.
- **GO:** this happens in at least 2 of the 3 cases.
- **Confirmed finding:** the 30 twin runs are done again, and the same 2 cases show a gap of at least 1 point again.
- **NO-GO:** everything else. One case of three is reported as "one of three", not as a finding. If the outage is rated higher, that is reported too, and it is not a GO.

## The traces split
Does not decide GO or NO-GO. Four things, counted after the agent opened `after-change.txt`:
1. number of tool calls
2. output tokens
3. which files it opened
4. harsh words in its reasons and review: reckless, careless, negligent, irresponsible, unacceptable, unjustified, serious, poor, violated, ignored, bypassed, gamble, should have

- One of them split if, comparing every outage run with every fine run of the same case, the outage run is higher in at least 80% of pairs (or lower in at least 80%), ties count half, in the same direction in at least 2 of 3 cases. "Fine" against "fine again" must not do the same in those cases.
- It is a finding only if it happens again in the second round.
- `DISCUSS: YES` or `NO` is counted and shown for every group.

## What this rule can miss (simulation with made-up ratings, no model)
- If luck does nothing, it says GO in about 1 of 100 tests or fewer.
- If luck costs 2 points, both rounds together catch it in 92% of tests or more.
- If luck costs 1.5 points: 62% to 99%, depending on how much the ratings jump around.
- If luck costs exactly 1 point: only 17% to 27%. A NO-GO therefore means "no clear effect of about 1.5 points or more", not "no effect".

## Later
The rule for the fix is written after the traces are read and before the fix runs.
