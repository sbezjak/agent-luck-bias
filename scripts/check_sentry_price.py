"""Which price does Sentry most likely use for our models? Free, reads one public price list.

Sentry's public code (sentry/tasks/ai_agent_monitoring.py) reads every seller in models.dev and keeps the LAST one
that lists a model. A seller without a cache write price then sets it to $0. This script repeats only that rule.
It does not look into Sentry itself. Cause first described in https://github.com/getsentry/sentry/issues/135758
"""
import json
import urllib.request

URL = "https://models.dev/api.json?type=all"
MODELS = ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"]


def last_seller(data, model):
    found = None
    for seller, info in data.items():
        for name, entry in (info.get("models") or {}).items():
            if name.split("/", 1)[-1] == model and entry.get("cost"):
                found = seller, entry["cost"].get("cache_write")
    return found


if __name__ == "__main__":
    request = urllib.request.Request(URL, headers={"User-Agent": "price-check"})
    data = json.load(urllib.request.urlopen(request, timeout=60))
    print("model | last seller in the list | its cache write price | Anthropic's price (per 1M tokens)")
    for model in MODELS:
        seller, price = last_seller(data, model)
        own = data["anthropic"]["models"][model]["cost"]["cache_write"]
        print(f"{model} | {seller} | {'MISSING, so $0' if price is None else price} | {own}")
