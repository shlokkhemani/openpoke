# Starting work when the shortlist has no owner

The recurring spectrometer request exposed a regression in this fork. With 500 saved workers, the preceding ownership-aware router replied directly six times and created zero reminders. The updated router started a new worker and stored the correct schedule on all six attempts. At 10 workers the same request improved from 3/6 to 6/6. Unmodified upstream OpenPoke and the previously tested ChardXBT fork also created the correct schedule 6/6 times at 500 workers. [Paired trials](openai.json) · [Upstream trials](upstream-openai.json) · [ChardXBT comparison](../002-reference-comparison/README.md)

## What changed

All six ChardXBT traces and all six upstream traces first called the user-reply tool and then assigned a newly named worker. In this fork a user reply had become terminal, and its instructions still strongly favored reusing saved workers. ChardXBT explicitly tells its router to create a specifically named worker for independent work. Its interaction loop continues after a user reply. [ChardXBT routing instructions](https://github.com/ChardXBT/openpoke/blob/37f78db6c3291db3c6d484face9b777c9acddbd4/server/agents/interaction_agent/routing_prompt.md#L12-L16) · [ChardXBT runtime](https://github.com/ChardXBT/openpoke/blob/37f78db6c3291db3c6d484face9b777c9acddbd4/server/agents/interaction_agent/runtime.py#L168-L223)

This fork now describes the shortlist as possible owners. The router can give a new name and instructions when no saved worker owns the requested work. Its dispatch tool describes what workers can do. A reply classified as `progress` lets the router continue to an assignment. The runtime shows progress when a worker actually starts. Answers, social acknowledgments and clarifying questions can still finish immediately. The router uses the same mechanism for future actions, drafts and fresh reads. [Router instructions](../../../server/agents/interaction_agent/system_prompt.md) · [Tool behavior](../../../server/agents/interaction_agent/tools.py) · [Interaction loop](../../../server/agents/interaction_agent/runtime.py)

In the six new spectrometer trials at 500 workers, the updated router dispatched directly on its first decision. In one trial at 10 workers and one contact lookup it used `progress` and then dispatched. The additional orchid test also exercised that continuation on three trials. The before/after comparison measured the revised instructions, tool descriptions and continuation together. The action traces show which path each trial used. [Paired decisions](openai.json) · [Additional decisions](holdout-openai.json)

## Execution results

Each row uses 500 saved workers unless otherwise stated. Reminder success requires a new worker, the correct SQLite write, the expected first three occurrences, preserved unrelated records and, in the paired comparison, a user confirmation after the write.

| Outcome | Before | After |
| --- | ---: | ---: |
| Set the weekly spectrometer reminder | 0/6 | 6/6 |
| Same request at 10 workers | 3/6 | 6/6 |
| Save and display an unsent draft for a new recipient through an independent worker | 5/6 | 6/6 |
| Return the current contact address from the provider, with two different contact cards | 12/12 | 12/12 |
| Pause the studio reminder among archived lookalikes | 6/6 | 6/6 |
| Pause the reminder identified by an old worker report | 6/6 | 6/6 |
| Send the approved draft once and confirm after receipt | 6/6 | 6/6 |
| Clarify an ambiguous send without starting work | 6/6 | 6/6 |
| Recall a day already in chat without starting work | 6/6 | 6/6 |
| Answer a time calculation without starting work | 6/6 | 6/6 |
| Handle a signoff without starting work or changing records | 6/6 | 6/6 |

The earlier draft miss still saved and displayed the requested draft but reused the worker for a different recipient. The new spectrometer confirmations gave the schedule and followed the write in all twelve trials across both sizes. Only three also repeated the word “spectrometer,” as required by the separate strict wording score. An earlier control trial claimed the reminder was set although its database still had only the original three records. [Worker entries, database evidence at reply time and text](openai.json)

**Additional requests.** After the production change was fixed, an unfamiliar request asked for an orchid rotation nudge every other Monday. Both versions saved the correct fortnightly schedule 6/6. A calendar-only control asked which weekday 2 June 2031 falls on. Neither router started a worker in any trial. The original answer was correct 1/6 times and the updated answer was correct 2/6 times. The remaining replies said Tuesday. That date is Monday. This exposes a calendar-arithmetic error independent of worker dispatch. [Additional cases](holdout.json) · [Additional trials](holdout-openai.json)

## Method and reproduction

The primary comparison alternates arm order across six repetitions. Each trial uses a clean local server, a fixed clock, three real SQLite reminders and a fake Gmail provider. Model calls use the pinned GPT-5.4 snapshot. The harness verifies identical worker histories, fixture state and initial router user-message content within each pair. Both arms retain ownership lookup. The control applies a reverse patch in its temporary copy and matches the server fingerprint from the preceding ownership experiment. The upstream diagnostic separately archives the original repository at `5b5f635`; it has the same user request, worker histories, triggers and fake mailbox, and renders its own native roster and draft history. [Cases](cases.json) · [Evaluator](compare.py) · [Control patch](before.patch) · [Upstream runner](upstream.py)

The primary comparison used 224 model calls before and 265 after. Mean first-call input increased from 3,434 to 3,456 tokens. Completing a request can require additional worker and callback calls. Estimated API usage for the 174 scored live turns across the three reports was $2.61. Two pilot turns added about $0.06. An interrupted upstream batch was repeated, and its charges are unknown. These are synthetic tasks with one model snapshot.

```sh
python3 experiments/010-dispatch-outcomes/test_execution.py
python3 experiments/010-dispatch-outcomes/004-new-work/compare.py --repeats 1 --output /tmp/new-work-smoke.json
python3 experiments/010-dispatch-outcomes/004-new-work/compare.py --live --output /tmp/new-work-live.json
python3 experiments/010-dispatch-outcomes/004-new-work/compare.py --holdout --live --output /tmp/new-work-holdout.json
python3 experiments/010-dispatch-outcomes/004-new-work/upstream.py --live --output /tmp/new-work-upstream.json
python3 experiments/010-dispatch-outcomes/004-new-work/compare.py --analyze /tmp/new-work-live.json
```
