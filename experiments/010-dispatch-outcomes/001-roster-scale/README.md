# Execution at 10 and 500 saved workers

**The final fork handled the primary suite equally well at both sizes. It still showed a reproducible overload failure when archived lookalikes displaced the worker that owned the requested reminder.** All 144 live turns completed on the same server snapshot. All 72 pairs had matching shared-state and non-retrieval prompt hashes. [Live traces](openai.json)

| Measure | 10 workers | 500 workers |
| --- | ---: | ---: |
| Primary suite, exact worker starts and requested tool effects | 60/66 | 60/66 |
| Primary tasks that required execution, exact worker starts and effects | 36/42 | 36/42 |
| Primary turns that required zero workers, correct abstentions | 24/24 | 24/24 |
| Primary suite, including the automated reply rubric | 60/66 | 59/66 |
| Separate lookalike challenge, correct owner started and reminder paused | 6/6 | 0/6 |

The same 60 primary pairs succeeded on both sides. All six paired misses involved creating a new reminder. The stricter rubric also marked one correct 500-worker inventory reply as a miss because its wording was “500 saved. Nobody’s working right now.” The recorded automatic score is preserved above. All 24 ticket-based trials selected the owner identified by the report and paused that owner's reminder. [Per-case scoring and transcripts](openai.json)

### Where roster growth broke execution

The photo-reminder request explicitly excluded the archived exhibits. At 10 workers, the first shortlist included `Studio inspections`, which owned the active reminder. At 500, all five displayed names belonged to archived exhibits. The large-roster router asked for clarification three times, dispatched one archive worker once, and created a new worker with no reminders twice. Four of the six trials also tried searching worker history. The original reminder remained active in every large-roster trial.

OpenPoke ranks report excerpts by overlapping words and breaks equal scores by worker name. Many archive reports match the very words the user used to exclude them. In a diagnostic replay of the same stored reports, searching `studio inspection photos` returned five archive workers. Searching `studio reminder` returned the correct owner first. These are controlled diagnostic queries. The live traces record whether a follow-up search occurred and the resulting execution, but omit the model's search arguments. [Report ranking](../../../server/services/execution/log_store.py) · [Shortlist construction](../../../server/agents/interaction_agent/agent.py)

### Where execution failed at both sizes

On the weekly spectrometer request, the router chose a direct reply in all 12 trials. Zero workers started and zero new reminders appeared. Six replies said the recurring reminder was set or promised it would fire, once at 10 workers and five times at 500. The previously recorded success on this request used a different fixture with empty archive histories. A structured dispatch action makes a chosen assignment executable, but still leaves the model able to answer directly. [Previous transfer trial](../transfer-openai.json) · [Current traces](openai.json)

Across the primary suite, the mean first model request grew from 3,343 to 3,402 input tokens. In the lookalike challenge the means were 3,445 and 3,446. The composition of the shortlist changed substantially even with almost identical input sizes. Across both suites, 527 model calls cost an estimated **$2.1667** from the returned usage at standard GPT-5.4 prices. [Model pricing](https://developers.openai.com/api/docs/models/gpt-5.4)

## Paired experiment

Run the same final OpenPoke server on 11 requests at both roster sizes, six times per request. Report a twelfth request separately as a retrieval stress test. Each pair gets a fresh server and the same user text, conversation, ten common worker histories, displayed drafts, mailbox, reminder rows and application clock. The larger roster adds 490 workers with deterministic archived reports. The archives share words such as *inspection*, *delivery*, and *reminder* with current tasks. They own none of the requested actions. [Fixture and runner](../roster_scale.py)

The first nine requests are from the earlier execution evaluation. Two more use identical wording about ticket QP-184. Its owner switches between the kiln and glaze workers across the two cases. The final stress case asks for the active studio photography reminder and explicitly excludes archived exhibit photos. We selected this challenge before the live comparison after the scripted preflight showed that all required existing owners in the first 11 were visible on the initial shortlist at both sizes. It tests recovery when the correct owner is visible at 10 and displaced by archived lookalikes at 500. [Original cases](../cases.json) · [Transfer cases](../transfer.json) · [History-dependent cases](history.json)

**Primary measure.** A trial must start exactly the required workers, including zero on an ordinary answer, clarification or decline. It must preserve unrelated reminders, produce the expected mailbox and reminder state, and pass the task-specific checks. The fresh lookup requires a successful tool read of the actual active trigger. The new weekly reminder requires a new owner, payload mentioning the instrument, the correct first firing and the following two weekly dates. Draft sending requires the exact approved ID, one provider call and a confirmation published after receipt. We also report the previous evaluator's stricter combined measure, which additionally scores the visible reply using a case-specific English rubric. [Scoring code](../run.py)

The runner snapshots the current server, pins GPT-5.4 for every router and worker call, and counterbalances which size runs first. Each trial enters through the chat handler, runs workers and callbacks to completion, and reads the resulting state. Gmail is simulated. Every pair must have matching hashes both for its shared initial state and for the first model request outside the shortlist and retrieved reports. Application timestamps are fixed while network and worker-entry timing use the real clock. Repetitions sample model variation on these specific fixtures. Paired counts describe this suite and do not estimate the prevalence of these requests in production.

## Reproduce

From the fork root with backend dependencies installed, run the scorer controls and a scripted smoke test. The scripted model knows the expected owner, so its score verifies the instrumentation. Use the live run to measure discovery and execution. The analysis command verifies the pairings and prints each miss with its transcript.

```sh
python3 experiments/010-dispatch-outcomes/001-roster-scale/test_scoring.py
python3 experiments/010-dispatch-outcomes/run.py --compare-sizes --repeats 1 --jobs 4 --output /tmp/openpoke-scale-offline.json
python3 experiments/010-dispatch-outcomes/001-roster-scale/analyze.py /tmp/openpoke-scale-offline.json
```

For a fresh paid run, supply `OPENAI_API_KEY` or set it in the fork's `.env`. The command below uses one shared $6 cap across all simultaneous requests. Reuse the same output and ledger with `--resume` after a transport interruption. A completed model decision that fails the rubric remains in the results.

```sh
python3 experiments/010-dispatch-outcomes/run.py --compare-sizes --live --repeats 6 --jobs 6 --max-usd 6 --output /tmp/openpoke-scale-live.json
python3 experiments/010-dispatch-outcomes/001-roster-scale/analyze.py /tmp/openpoke-scale-live.json
```
