# Can a worker start own the progress message?


**The prototype tied every progress update to a worker entering execution. It also made ordinary replies more rigid.** The normal server still uses the existing router. The [patch](candidate.patch) runs in an isolated copy of the server.

| Direct OpenAI, 500 saved workers | Current router | Prototype |
| --- | ---: | ---: |
| Original strict routing score | 18/20 | 16/20 |
| Follow-up cases from the preceding experiment | 10/11 | 11/11 |
| Turns with at least one worker start | 23/31 | 20/31 |
| Distinct worker starts across these turns (including parallel tasks) | 25 | 22 |
| Interaction model calls | 80 | 63 |
| Estimated model cost | $0.1556 | $0.1263 |

Among the final prototype’s 31 turns, all 20 that started work produced exactly one runtime progress message after worker initialization. All 11 turns with no worker start produced zero progress messages. On the current router, the piano-teacher reply promised a draft and the turn ended with zero handoffs. The prototype asked for details on that case. Both missed the strict expectation to create a worker.

Two original cases account for the strict score difference: Bob's budget and Alice's dates. The prototype quoted the saved answers correctly. The current router handed off both requests. On the follow-up set, both routed all six requests that required fresh information. The sole difference was the attachment case that allows either attachment but whose evaluator expects a question. These small score differences provide little evidence of a routing improvement.

One regression is visible even in passing scores. The prototype told a user who thanked it that it could not complete the request. This happened on both the original thank-you and the follow-up end-of-conversation case. The evaluator only requires zero handoffs for those cases. The prototype also has limited ways to word a clarification or answer outside a saved record. Preserve it as an experiment.

### How the guarantee works

The router submits a worker through the existing tool. After the worker prepares its context and enters its execution loop, it records a fixed update in the chat history. Workers from the same router turn share a single update. An initialization failure records a startup error. A later worker failure can still occur and the existing callback carries the result. The fixed update does not attest to a completed email, search or external operation.

Both of the router’s publication paths require attention. The prototype discards free-form final text and exposes fixed reply types or attributed excerpts checked against the available records. An email draft must come from the current worker callback. A model that supplies its old unrestricted message argument receives a tool error. If it ends a turn without an accepted action or reply, the user gets a fixed failure message. Direct answers use attributed quotes and clarifications use templates. This is the product trade-off of the tested implementation.

### Verification

The offline suite reproduced four false progress messages on the original router (two phrasings through two publication paths). The candidate passed all 12 tests, including a delayed queue, mixed startup success/failure, parallel workers, overlapping user turns, a failed worker after startup, callback replies, and the chat send/history entry points. During the pilot, a failed constructor emitted no false progress but also no explanation. That test caught a missing startup-error notification. The corrected candidate passed the entire suite.

The live comparison used GPT-5.4 (`gpt-5.4-2026-03-05`) through the direct OpenAI API. The worker ran its actual initialization and execution loop and received a fixture response at its model boundary. Networked worker tools were never invoked. The evaluator verifies event order and user-visible history, worker submissions, identical shortlists and excerpts, and the model on all completed calls. It measures routing and progress reporting. It does not evaluate completed real-world work.

The first pass ran both arms. After fixing the constructor-failure path, we reran all 31 candidate cases and reused the 31 unchanged control turns. The 62 turns in the [final comparison](openai.json) cost an estimated $0.2819. Including the [31 pilot candidate turns](pilot-candidate.json), all 93 turns cost $0.5478 using the benchmark’s token rates.

## Test plan

Compare the committed five-worker shortlist at `151c81c` against the same server with [the candidate patch](candidate.patch). The candidate uses the normal chat entry points and worker execution loop. Keep this prototype isolated until we measure what restricting replies costs.

- Replay a promise through the reply tool and as plain final text. Force queue delays and worker initialization failures. A progress message requires a worker to have entered execution and prepared its context. Check both the interaction return value and user-visible history.
- Check multi-worker and overlapping turns, callbacks, clarifications and direct answers. Count one generic start update per originating turn with at least one worker start. A start does not imply the task succeeded.
- Run the 20 original routing cases and 11 follow-ups from the previous experiment once per arm at 500 workers with direct OpenAI GPT-5.4. Keep the shortlist, notes, fixtures and strict routing evaluator fixed. Stub the worker's model response and suppress callbacks during this routing test. Record ordered worker events and chat replies. Compare the actions and inspect regressions.

## Reproduce

Run from the fork root with the server’s Python dependencies installed. The first two commands are offline.

```sh
python3 experiments/008-worker-start-status/run.py --offline
python3 experiments/008-worker-start-status/compare.py experiments/008-worker-start-status/openai.json
python3 experiments/008-worker-start-status/run.py --live-output /tmp/openpoke-worker-start-live.json
python3 experiments/008-worker-start-status/compare.py /tmp/openpoke-worker-start-live.json
```

A fresh live output path runs both arms. Reusing the same path resumes an interrupted run with matching settings.
