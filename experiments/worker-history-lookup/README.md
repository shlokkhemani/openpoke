# Find a worker by a fact in its history

When the name and shared conversation identify the owner, OpenPoke can dispatch directly. When only a past fact identifies it, the interaction agent can call `search_worker_history`. The experiment keeps the full roster in both versions to isolate this change.

The tool reads existing worker reports at lookup time and returns at most five worker names with dated excerpts (up to 360 characters each). It ranks by the number of distinct matching words across the name and report, then by matches in the report. Within one worker the latest equally ranked report wins. Requests, raw tool payloads and histories shared by colliding legacy filenames are excluded. Search runs off the event loop and needs no model call, embeddings or index of its own.

## Comparison

Use the same 20 [routing scenarios](../initial-benchmark/cases.json), at 10 and 500 workers, against control commit `0583b8a` and the lookup implementation. Both OpenAI arms call the direct Chat Completions endpoint with the same pinned `gpt-5.4-2026-03-05` snapshot and default reasoning. GPT-5.4 supports tool calls, offers a fixed snapshot, and has published multi-tool evaluations. This is a development comparison. The measured Sonnet baseline remains the reference for Sonnet. [OpenAI model documentation](https://developers.openai.com/api/docs/models/gpt-5.4) · [Published evaluations](https://openai.com/index/introducing-gpt-5-4/)

The validation rule set before scoring is to send the flagged-invoice follow-up to the correct owner in all four swapped-log trials, and at least match the control's total score at each roster size. If that holds, run the candidate using the original Sonnet 4.6 configuration and compare it with the [recorded Sonnet baseline](../routing-decisions/results.json). OpenAI costs are estimates from reported cached, uncached and output tokens at standard rates. OpenRouter reports its cost directly.

## Run

Use a clean control checkout and the same benchmark script for both arms. Place the relevant API keys in the fork root's ignored `.env`. Use a new path per run, or the same output path to resume that run.

```sh
git worktree add --detach /tmp/openpoke-history-control 0583b8a
python3 experiments/worker-history-lookup/test_lookup.py
python3 experiments/routing-decisions/test_evaluator.py
python3 experiments/routing-decisions/benchmark.py --live --repo /tmp/openpoke-history-control --output /tmp/history-control.json
python3 experiments/routing-decisions/benchmark.py --live --output /tmp/history-lookup.json
# Sonnet validation
python3 experiments/routing-decisions/benchmark.py --live --provider openrouter --output /tmp/history-sonnet.json
```
