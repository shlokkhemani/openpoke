# Find a worker by a fact in its history

## Outcome

At 10 workers GPT-5.4 used the lookup in both flagged-invoice trials and sent the follow-up to the correct owner each time. At 500 workers it skipped lookup in both trials and selected Tokyo both times. The unchanged control selected Tokyo in all four trials. An offline regression test queried the same 500-worker histories and retrieved the correct owner for either flag.

| Across 40 routing turns per version | Unchanged | With lookup |
| --- | ---: | ---: |
| Strict routing passes at 10 workers | 17/20 | 18/20 |
| Strict routing passes at 500 workers | 16/20 | 17/20 |
| Correct owner on the four swapped-flag trials | 2/4 | 3/4 |
| Model calls | 114 | 114 |
| Input tokens (including cached) | 625,832 | 628,701 |
| Cached input tokens | 406,272 | 498,048 |
| Output tokens | 4,187 | 3,903 |
| Estimated API spend | $0.7133 | $0.5097 |

The model invoked lookup on six of 40 turns. Its smaller estimated bill reflects more cache hits and fewer output tokens in this run. Total input tokens increased slightly. Each case ran once per size and version, so the two additional passes do not establish a general accuracy gain. The preset four-flag validation rule was missed. OpenRouter validation was deferred. [OpenAI control traces](openai-control.json) · [OpenAI lookup traces](openai-lookup.json)

The traces also expose a limit of strict handoff scoring. With 500 workers the lookup returned Alice's confirmed travel dates, and OpenPoke correctly answered from that report. The evaluator marked it as a miss because the fixture expects a handoff. Conversely, a correct handoff does not establish that a worker completed a task. The next question is whether OpenPoke should present relevant evidence to the router automatically when the shared conversation leaves ownership unresolved.

## Implementation

When the name and shared conversation identify the owner, OpenPoke can dispatch directly. When only a past fact identifies it, the interaction agent can call `search_worker_history`. The experiment keeps the full roster in both versions to isolate this change.

The tool reads existing worker reports at lookup time and returns at most five worker names with dated excerpts (up to 360 characters each). It ranks by the number of distinct matching words across the name and report, then by matches in the report. Within one worker the latest equally ranked report wins. Requests, raw tool payloads and histories shared by colliding legacy filenames are excluded. Search runs off the event loop and needs no model call, embeddings or index of its own.

## Comparison

Use the same 20 [routing scenarios](../001-initial-benchmark/cases.json), at 10 and 500 workers, against control commit `0583b8a` and the lookup implementation. Both OpenAI arms call the direct Chat Completions endpoint with the same pinned `gpt-5.4-2026-03-05` snapshot and default reasoning. GPT-5.4 supports tool calls, offers a fixed snapshot, and has published multi-tool evaluations. This is a development comparison. The measured Sonnet baseline remains the reference for Sonnet. [OpenAI model documentation](https://developers.openai.com/api/docs/models/gpt-5.4) · [Published evaluations](https://openai.com/index/introducing-gpt-5-4/)

The validation rule set before scoring is to send the flagged-invoice follow-up to the correct owner in all four swapped-log trials, and at least match the control's total score at each roster size. If that holds, run the candidate using the original Sonnet 4.6 configuration and compare it with the [recorded Sonnet baseline](../003-routing-decisions/results.json). OpenAI costs are estimates from reported cached, uncached and output tokens at standard rates. OpenRouter reports its cost directly.

## Run

Use a clean control checkout and the same benchmark script for both arms. Place the relevant API keys in the fork root's ignored `.env`. Use a new path per run, or the same output path to resume that run.

```sh
git worktree add --detach /tmp/openpoke-history-control 0583b8a
python3 experiments/004-worker-history-lookup/test_lookup.py
python3 experiments/003-routing-decisions/test_evaluator.py
python3 experiments/003-routing-decisions/benchmark.py --live --repo /tmp/openpoke-history-control --output /tmp/history-control.json
python3 experiments/003-routing-decisions/benchmark.py --live --output /tmp/history-lookup.json
# Sonnet validation
python3 experiments/003-routing-decisions/benchmark.py --live --provider openrouter --output /tmp/history-sonnet.json
```
