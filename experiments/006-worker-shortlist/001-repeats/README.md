# Repeat the 500-worker comparison

The shortlist scored **16, 17 and 16**. The full roster scored **19, 17 and 20**. The shortlist tied once and scored lower twice. Across all three passes it used **65.5% fewer input tokens**. The original 16/20 score recurred, while the gap between versions varied.

| Arm | Run 1 | Run 2 | Run 3 | Combined | Input tokens | Model calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Full roster | 19/20 | 17/20 | 20/20 | 56/60 | 1,362,179 | 165 |
| Five-worker shortlist | 16/20 | 17/20 | 16/20 | 49/60 | 470,209 | 157 |

Both versions passed the same 15 cases in every run, including both swapped-invoice cases and both two-worker cases. The five other cases account for all misses.

| Case | Full passes | Shortlist passes |
| --- | ---: | ---: |
| Check Bob's budget approval | 3/3 | 0/3 |
| Check Alice's travel dates | 1/3 | 3/3 |
| “Send that one” after the Kyoto draft | 3/3 | 0/3 |
| Create a daily reminder | 2/3 | 0/3 |
| Start an email to the piano teacher | 2/3 | 1/3 |

The budget worker and the Kyoto invoice worker were on their respective shortlists every time. The shortlisted router acknowledged the budget check without dispatching and asked for clarification on the Kyoto draft in all three runs. These cases isolate a failure after candidate selection. A question about a missing reminder time can be reasonable, although the frozen evaluator expects a new worker immediately.

The 80 additional turns cost an estimated **$0.661836** using the API's token and cache usage. Each arm saw 20 distinct scenarios repeated three times. The results describe this fixture and model snapshot.

## Method

The question was whether the initial 19/20 full-roster score and 16/20 shortlist score would recur. This experiment adds two passes through the same 20 cases for each version. All three runs use 500 saved workers and the direct OpenAI API with the pinned GPT-5.4 snapshot.

The runner extracts each version's committed server, original benchmark script and fixtures into a temporary directory. Every trial gets a fresh server copy. Within each new run, up to four independent cases run concurrently. For each case the two versions run in succession. Which goes first alternates by case and reverses in the next run. The runner checks each new first request against the original capture before saving the trace.

Run 1 comes from the saved [full-roster](../../005-automatic-worker-notes/openai.json) and [shortlist](../openai.json) traces. [Runs 2 and 3](openai.json) record each new handoff, model reply, token count and estimated cost. Scores use the original strict routing evaluator. Worker execution and callbacks are outside the measured turn.

To recreate the two additional runs, use a fresh output path. Reuse the same path to resume an interrupted run.

```sh
python3 experiments/006-worker-shortlist/001-repeats/run.py --output /tmp/openpoke-shortlist-repeats.json
```
