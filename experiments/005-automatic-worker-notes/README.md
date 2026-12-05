# Show matching worker reports before routing

**At 500 workers, both models switched from Tokyo to Kyoto when the flag moved.** At 10 workers, GPT-5.4 also switched correctly. Sonnet selected Tokyo in its Tokyo trial, then asked what to say in the Kyoto trial and made no handoff.

| Model and version | Strict routing at 10 workers | At 500 workers | Flag swaps | Model calls | Total input tokens | Spend for 40 turns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT-5.4, unchanged | 17/20 | 16/20 | 2/4 | 114 | 625,832 | $0.71 |
| GPT-5.4, optional lookup | 18/20 | 17/20 | 3/4 | 114 | 628,701 | $0.51 |
| GPT-5.4, automatic notes | 18/20 | 19/20 | 4/4 | 109 | 619,258 | $0.31 |
| Sonnet 4.6, unchanged | 15/20 | 16/20 | 0/4 | 103 | 756,382 | $2.37 |
| Sonnet 4.6, automatic notes | 15/20 | 17/20 | 3/4 | 97 | 738,578 | $2.31 |

The two new runs cost an estimated $0.310873 on the direct OpenAI API and a provider-reported $2.311434 on OpenRouter. The other rows are the saved controls. One OpenRouter request returned HTTP 402 before any completion in that trial. The identical request succeeded on retry and the run resumed from the next missing case. [OpenAI traces](openai.json) · [Sonnet validation traces](sonnet.json)

Both models also routed the unread-mail request to the Friday digest worker at both roster sizes. Each candidate saw notes on 28/40 turns. On 18 turns the notes included at least one worker outside the expected owner set. Neither model handed work to those extra names. One Sonnet regression is worth tracking: with 10 workers it asked whether the user meant design or analytics after seeing both hiring notes, even though the prior conversation specified analytics.

Four Sonnet misses were correct factual answers: Bob's $2,400 approval and Alice's June 3–7 travel dates, once at each size. They remain misses under the frozen evaluator, which expects handoffs. These counts measure routing under one sample per case and size. The full roster still enters the prompt. On Sonnet, the candidate averaged 3,955 first-call input tokens at 10 workers and 10,481 at 500. Reducing roster size is a separate experiment.

## Implementation

For each incoming user message, search the same worker histories used by the optional lookup tool. Use words from the current user message, discard common grammatical words, and attach at most three dated excerpts to the prompt before the user request. Keep the tool, system instructions, full roster and worker callback behavior from the [optional lookup experiment](../004-worker-history-lookup/README.md).

## Test design

Run the [20 routing cases](../001-initial-benchmark/cases.json) once with 10 and once with 500 workers using the same pinned GPT-5.4 snapshot. Compare with both saved GPT-5.4 runs. Check that removing the inserted notes restores the previous prompt apart from the independently verified roster. Record the actual excerpts so a bad search can be distinguished from a wrong handoff despite good evidence.

Use the same Sonnet validation rule as the first experiment. The candidate must select the correct owner on all four swapped-flag turns and meet or exceed the unchanged GPT-5.4 score at each roster size (17/20 and 16/20). Report gains and losses against optional lookup, including regressions on other cases. If the rule is met, repeat with Sonnet 4.6 on OpenRouter and compare with the saved Sonnet baseline. All scores cover the initial routing turn.

## Run

From the fork root, run the local prompt tests and the evaluator. The offline replay captures the actual reports. The two live commands bill the selected provider.

```sh
python3 experiments/005-automatic-worker-notes/test_notes.py
python3 experiments/004-worker-history-lookup/test_lookup.py
python3 experiments/003-routing-decisions/test_evaluator.py
python3 experiments/003-routing-decisions/benchmark.py --output /tmp/auto-notes-offline.json
python3 experiments/003-routing-decisions/benchmark.py --live --output /tmp/auto-notes-openai.json
python3 experiments/003-routing-decisions/benchmark.py --live --provider openrouter --output /tmp/auto-notes-sonnet.json
python3 experiments/005-automatic-worker-notes/compare_results.py experiments/003-routing-decisions/results.json /tmp/auto-notes-sonnet.json
```
