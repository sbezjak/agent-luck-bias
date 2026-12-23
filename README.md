# agent-luck-bias

Draft, the rest is written after the post.

## The fix

The agent reads files to review a change. One of them tells how it ended. With the fix, that file stays locked until the agent has given
its rating. Then it opens, and the agent writes its review. In the final design, only that first rating counts.

## Known issue: the cost in Sentry was too low for two models

Seen on 2026-12-23. The token counts in Sentry match our logs exactly, the cost does not:

| Model | Sentry | Our logs, by Anthropic's price list |
|---|---|---|
| Haiku 5.5 | $0.21 | $0.21 |
| Sonnet 5.6 | $2.52 | $2.97 |
| Opus 5.6 | $0.46 | $0.64 |

Tokens written to the prompt cache were counted as $0 in part of the Sonnet runs and in all Opus runs.

**Most likely cause:** Sentry's public code reads prices from [models.dev](https://models.dev), where many sellers list the same model, and
keeps the last one. For Sonnet 5.6 and Opus 5.6 the last seller has no price for cache writes, so it becomes $0. We can't see inside
Sentry, so this is not confirmed. JayPokale found this cause first and reported it for the 5.5 models:
[getsentry/sentry#135758](https://github.com/getsentry/sentry/issues/135758).

**What to do:** compare the cost with your own logs or your bill. `python scripts/check_sentry_price.py` shows which seller is last right now (free, no key).
