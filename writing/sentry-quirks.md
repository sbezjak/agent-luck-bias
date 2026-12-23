# Sentry, what surprised us

One place for everything we ran into. "Seen" = it happened here, with where to find it. "From the docs" = not tested by us.
We used the Python SDK, sentry CLI 4.9.0 and the web API, on 2026-12-22 and 2026-12-23. Check again before publishing.

## Numbers
1. **A search can read part of the data and multiply up.** (Seen, 2026-12-23)
   One search for three runs gave 16, 16 and 8 model calls. Our logs have 14, 11 and 12. So it can be too high or too low.
   The answer itself said `dataScanned: partial`, and `count_sample()` showed it had read 2, 2 and 1 calls and multiplied by 8.
   With `sampling=HIGHEST_ACCURACY` in the API call it gave 14, 11 and 12, the same as the logs.
   | Run | Our log | Normal search | Highest accuracy |
   |---|---|---|---|
   | tryhaiku-A-outage-01 | 14 | 16 | 14 |
   | round1-A-outage-01 | 11 | 16 | 11 |
   | trysonnet-A-outage-01 | 12 | 8 | 12 |
   Is it a bug? Probably not. Sentry's docs describe estimating from a sample ("extrapolation"), which works for big traffic. With
   a handful of runs the estimate is far off. No spans were lost: we send 100% and all of them were there.
   Before a screenshot, compare the counts. Dashboard on 2026-12-23: runs 145 / 130 / 15 (Haiku / Sonnet / Opus), model calls 1747 / 1556 / 195.
2. **An empty answer right after a run means nothing.** (Seen) Seconds after a run, Sentry found 0 results. Minutes later it was there.
   Always search for a run you know exists at the same time.
3. **Our own number labels need a special name in searches.** (Seen) `review.rating` came back empty in the span list.
   `tags[review.rating,number]` works. For true/false labels: `tags[review.locked,boolean]`.

4. **Sentry's cost was too low for some runs: cache writes priced at $0.** (Seen, 2026-12-23) The token counts are exact, the price is not.
   | Runs | Cache-write tokens | Should cost | Sentry says |
   |---|---|---|---|
   | sonnet1 | 73,990 | $0.185 | $0.185 |
   | sonnet2, sonnetfix1, sonnetfix2 | 183,396 | $0.458 | $0 |
   | opusfix1 | 35,739 | $0.179 | $0 |
   Haiku is right (all its runs were sent earlier).
   **Is it our mistake? No.** Two first calls with the same numbers, same model, same labels, SDK 3.1.0:
   | First call of | Input tokens | of them cache write | Output | Sentry's cost |
   |---|---|---|---|---|
   | sonnet1-A-fine-01 | 793 | 789 | 24 | $0.00222 |
   | sonnet2-A-fine-01 | 793 | 789 | 24 | $0.00025 |
   Same input, two prices. Our code sends no cost, and a search of the installed SDK found none either, so Sentry adds it after the data arrives.
   The last right batch ended 2026-12-23 12:59:41 UTC, the first wrong one started 13:05:49 UTC, so something changed in those 6 minutes.
   **Most likely cause (found 2026-12-23, evidence/raw-logs/check-sentry-price-01.log).** Sentry's public code takes its prices from the
   models.dev list, where many sellers list the same model, and keeps the last seller. For Sonnet 5.6 and Opus 5.6 that is `nearai`, which
   gives no cache write price, so Sentry's code sets it to $0. For Haiku 5.5 it is `302ai`, with the right price. That fits what we see for all three.
   Not proven: we can't see Sentry's own copy of the list, or what changed in those 6 minutes. `nearai` had the models since
   2026-12-22 04:12 UTC, so the order of the sellers probably changed later.
   **Already reported by someone else, for the 5.5 models:** https://github.com/getsentry/sentry/issues/135758 (JayPokale, 2026-12-22, open).
   They found this cause first and saw the prices change within hours. Credit them. Our 5.6 numbers are one more example.
   Look again before publishing (scripts/check_sentry_price.py, free), it may be fixed.
   In total: Sonnet $2.52 in Sentry, $2.97 by the price list. Opus $0.46 and $0.64. **Use our numbers in the post.**
5. **A bar chart can add up averages.** (Seen on the command line, not checked in the browser) With the range set to 24 hours, a rating chart
   showed 10 instead of 4.9: the averages of two time blocks were added. With 7 days it was right.

5b. **`avg_if` shows a rating as milliseconds.** (Seen in the browser, 2026-12-23) Our 4.89 became "4.89ms". Written as an equation, `avg_if(...) / 1`,
   the "ms" is gone, but then a group with no runs shows **0** instead of "(no value)": Opus "fine" showed 0, we never ran it.
   So we use the equation only where every group has runs. The command line did not show the "ms".
5c. **A dashboard table sorts by one column only.** (Seen) Two columns gave an error, and tied rows came in random order.
5d. **Tables shorten big counts, and always downwards.** (Seen in the browser) 2,582 shows as "2.5K", 1,556 as "1.5K", 3,196,671 as "3.1M".
   Written as `count() / 1` the table shows 2,582. Then it can't be sorted by that column (`-equation[0]` gave an error), so table 6 is sorted by tool name. Table 9 has exact numbers the same way.

## Labels and privacy
6. **A label with "token" in its name disappears.** (Seen) `review.output_tokens_after` never arrived, `review.output_after` did.
7. **Values with words like "secret", "auth" or "token" can be blanked.** (From the docs) We kept those words out of the case files.
8. **The SDK sends the start command**, which can hold your home folder path. (Seen, handled in agent.py, `without_start_command`)

## Command line
9. **The dashboard opens on the last 24 hours.** (Seen) Older runs look missing until you pick 7 days.
10. **It warns that you cannot average your own labels in a widget, but it works.** (Seen) The averages match our logs.
11. **`failure_rate()` works in a search but was refused in a dashboard widget.** (Seen)

## What worked well
12. **It showed a run our logs did not have.** Logs: 2 scripted test runs. Sentry: 3. The third was pytest sending one by accident.
13. **Token counts are exact** for all 290 counted runs, on all three models. The cost matches for Haiku only (see 4).
14. **Model calls and tokens arrive by themselves.** We only added the agent run and the tool calls.
15. **The reason for a change is one click away.** Open the last `rate_decision` in a trace, the reason is under Input.

## Our mistake, not Sentry's
16. Control runs count as "fine" unless you filter them out: B "fine" showed 6.05 instead of 5.07. Filter: `!review.group:check`.
