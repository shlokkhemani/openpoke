# Does a same-turn dispatch instruction help?

The added instruction showed no improvement over the current prompt. Both dispatched the correct worker on all 12 fresh requests that required one. On the original cases, the current prompt scored 20/20 and the candidate scored 19/20. The candidate remains in the experiment runner. The server uses the current prompt.

| At 500 saved workers | Current prompt | Added instruction |
| --- | ---: | ---: |
| Fresh requests requiring a worker (6 cases × 2) | 12/12 | 12/12 |
| Fresh requests answerable from history (2 × 2) | 4/4 | 4/4 |
| Fresh requests scored as needing clarification (2 × 2) | 2/4 | 2/4 |
| Fresh end-of-conversation control (1 × 2) | 2/2 | 2/2 |
| Original strict routing benchmark (20 × 1) | 20/20 | 19/20 |
| Model calls across all 42 turns per prompt | 111 | 108 |
| Input tokens | 335,345 | 329,234 |
| Estimated direct OpenAI cost | $0.2331 | $0.2329 |

The original Bob budget case passed with both prompts. The new control had the same first request as the earlier three shortlist runs that missed it. On the piano-teacher case the candidate told the user it would draft an email, called only `send_message_to_user`, and ended the turn. The current prompt contacted a worker. Adding the sentence did not reliably prevent the behavior it targeted.

Both prompts asked which booking to extend. Both failed the strict attachment clarification case on both passes. On inspection, its setup explicitly allowed either attachment. The candidate selected one worker each time and the current prompt contacted both. The strict scores above retain the predeclared expectation. A user's delegated choice is a different case from a missing preference.

The original Kyoto draft case also illustrates a limit of the original score. Both prompts reached the expected worker. The current prompt requested the draft for review. The candidate instructed the worker to send it if ready. The fixture only says that a draft exists. It contains no prior message showing the draft text. The evaluator counts both handoffs as correct. No email was sent by this benchmark.

The 84 completed turns cost an estimated $0.4660 using the benchmark's token rates. The scored handoffs are successful submissions to simulated workers. No worker result or external action is measured. [Live traces](openai.json)

## Test plan

Compare the committed five-worker shortlist at `151c81c` with the same server plus one sentence in its interaction-agent prompt. Both use 500 saved workers and direct OpenAI GPT-5.4 (`gpt-5.4-2026-03-05`). Keep the original 20 cases, evaluator, tool schemas and histories fixed for the regression run. The only experimental variable within a pair is the prompt.

- Run the 11 fresh cases twice per prompt. Six need up-to-date information missing from the notes and must dispatch only to the designated owner. Two have an answer already visible, two require a choice and one ends the conversation. For the five controls, require zero handoffs. For the answer and choice cases also check the reply. Inspect replies and handoffs to distinguish promises from grounded answers.
- Run the original 20 cases once per prompt, including the budget failure. Preserve the old strict routing score. Separately inspect the budget reply because a grounded answer citing the known approval is useful even if the strict scorer expects a handoff.
- Before considering another provider, look for an improvement on requests requiring action, clean controls and at least the earlier 19/20 full-roster reference on the original benchmark. If the fresh control is already at ceiling, record that the fresh cases cannot establish an improvement. Small repeated samples describe these fixtures only.
- Alternate prompt order across cases and reverse it on the second fresh pass. Isolate each turn. Count successful worker submissions in that turn. Worker execution and callbacks are simulated, as in the original benchmark.

## Reproduce

From the fork root, with the server dependencies installed, verify the saved results offline.

```sh
python3 experiments/007-same-turn-dispatch/test_evaluator.py
python3 experiments/007-same-turn-dispatch/compare.py experiments/007-same-turn-dispatch/openai.json
```

For a new direct OpenAI run, use a fresh output path. Reuse that path to resume an interruption. Omit `--live` for an offline capture. The comparison verifies identical shortlists and notes, the earlier control request hashes, the model/provider on every live call, and correspondence between successful dispatch tools and worker submissions.

```sh
python3 experiments/007-same-turn-dispatch/run.py --live --output /tmp/openpoke-same-turn-live.json
python3 experiments/007-same-turn-dispatch/compare.py /tmp/openpoke-same-turn-live.json
```
