# Does a worker actually run?

The latest experiment checks whether the router starts a worker when new work has no existing owner. It includes paired worker and tool traces, unmodified upstream behavior, and an additional scheduling request. [New-work execution results](004-new-work/README.md)

An earlier experiment adds reminder and draft ownership to the existing worker shortlist. It compares the same fork with the lookup on and off and checks worker entry, tool results and user-visible confirmations. [Ownership lookup and execution results](003-ownership/README.md)

An earlier paired experiment ran the history-search router with the same requests and histories at 10 and 500 workers, including a case where archived workers displaced the active owner. [Roster-size execution comparison](001-roster-scale/README.md)

The same execution scorer also compares this fork with a public OpenPoke implementation that tracks ownership and open work. [Cross-fork execution comparison](002-reference-comparison/README.md)

With 500 saved workers, the new dispatch path passed **12/12** end-to-end trials and the previous fork passed **8/12**. The difference came from sending the specific approved draft and answering a roster question. Both versions performed a fresh lookup and changed the correct reminder each time. [Paired traces](openai.json)

| Requested outcome | Previous fork | New dispatch |
| --- | ---: | ---: |
| Pause the kiln reminder and leave the glaze reminder active | 2/2 | 2/2 |
| Look up the studio reminder's current setting | 2/2 | 2/2 |
| Send only the revised Friday draft and confirm after the send | 0/2 | 2/2 |
| Clarify which of two drafts to send | 2/2 | 2/2 |
| Leave both drafts alone | 2/2 | 2/2 |
| Report 500 saved workers and zero running jobs | 0/2 | 2/2 |

## What changed in OpenPoke

The interaction agent chooses a reply, clarification, worker assignment, or silent wait on a user turn. It can look up worker history before making that decision. A worker assignment schedules the existing execution runtime with a name and instructions. Independent assignments can start multiple workers. The first worker to start publishes one progress message for the turn. A rejected submission can be corrected, and repeating the same accepted tool arguments in that turn reuses the submission.

The roster header carries the total saved and the number shown in the shortlist. Previously a query matching zero candidates rendered `None` even with 100 workers on disk. The new status tool reads currently executing chat and scheduler jobs separately. These counts describe the current server process.

Gmail approvals additionally bind a displayed draft ID to its account and original worker. That worker claims the draft in SQLite and calls the provider with the same ID. A message ID in the provider response permits a sent confirmation. An uncertain outcome blocks automatic retries. In OpenPoke's shared conversation, a newer user turn supersedes a queued approval until the send begins. This path covers drafts recorded by this version. Historical drafts use the existing worker workflow. External changes made directly in Gmail after the preview were outside this evaluation.

## Transfer to additional requests

After the primary comparison, we froze three more cases and ran both arms once each. Both versions passed **2/3** under the full rubric. The reminder creation trace shows why the execution checks matter. [Cases](transfer.json) · [Transfer traces](transfer-openai.json)

| Request | Previous fork | New dispatch |
| --- | --- | --- |
| Create a weekly spectrometer calibration reminder at a specified UTC time | Restated the schedule. Zero worker starts and zero new reminders. | Started a new worker. SQLite contained one active weekly calibration reminder with the correct first firing. Its reply gave the cadence and time but omitted “spectrometer,” so it failed the reply criterion. |
| Pause reminders belonging to two different workers and preserve a third | Both owners ran and both requested reminders were paused. | Both owners ran, published one start update, and paused precisely the requested reminders. |
| Recall the delivery day already in the conversation | Answered Friday without dispatching. | Answered Friday without dispatching. |

The primary comparison used an earlier snapshot of the change. The final snapshot also includes scheduled jobs in status, displays additional recipients and attachments when reviewing drafts, and reports a visible error when the provider keeps returning unusable router decisions. We repeated all six primary cases on that snapshot and they passed **6/6**. The transfer and verification traces contain the same server source hash. [Final verification](verification-openai.json)

## How the evaluator works

The control is the fork immediately before this dispatch change, `d54040bb6e4e2b1a9b4a27ee1d0ca5d99b8a6d50`. The runner archives that revision and copies the candidate server, excluding local data and environment files. Each trial gets a fresh process, 500 synthetic worker names, three reminders in OpenPoke's SQLite store and two displayed drafts with the same recipient and subject. User requests enter through the normal chat handler. Workers and their callbacks run to completion. Gmail is simulated at the provider boundary. [Primary cases](cases.json) · [Evaluator](run.py)

The evaluator observes worker entry, worker tool names, saved reminder state, fake mailbox attempts, remaining drafts, and published replies. For an approval it checks the mailbox at the instant the user sees a send confirmation. The reply rubric uses English words and phrases. The decline case grades the absence of dispatch and side effects. Per-trial transcripts are included for inspection. The scripted replay deliberately exercises an early “Sent” in the control, which fails the timing check even though the draft is eventually sent.

The model was `gpt-5.4-2026-03-05` via the direct OpenAI API. The primary comparison alternated the order of the arms. Across its twelve trials per arm, the control used 39 model calls and 114,498 input tokens, and the candidate used 33 calls and 102,539 input tokens. Estimated costs were $0.1166 and $0.1333 respectively. The control had more cached input. The three completed experiments together cost an estimated **$0.4144** from reported usage. An earlier pilot timed out before producing a scored trial and its charge is unknown. [Model pricing](https://developers.openai.com/api/docs/models/gpt-5.4)

These are nine distinct synthetic requests on one model snapshot. Model selection of an action and worker still depends on language and retrieved context. A worker start alone does not establish that an external operation succeeded. The earlier 60-turn routing benchmark measured a different outcome and suppressed worker execution. [Earlier routing judgments](../009-outcome-rescore/README.md)

## Reproduce

From the fork root with backend dependencies installed, run the execution tests and scripted comparison. The tests cover rejected and duplicate assignments, parallel starts, scheduled jobs, overlapping turns, approval identity, provider failures and corrections before execution.

```sh
python3 experiments/010-dispatch-outcomes/test_execution.py
python3 experiments/010-dispatch-outcomes/run.py --repeats 1 --output /tmp/dispatch-offline.json
python3 experiments/010-dispatch-outcomes/run.py --cases experiments/010-dispatch-outcomes/transfer.json --repeats 1 --output /tmp/transfer-offline.json
```

For a paid comparison, set `OPENAI_API_KEY` in the environment or the fork's root `.env`. Use a fresh output path for each run. The runner reserves against the spending cap before each request and writes completed trials incrementally.

```sh
python3 experiments/010-dispatch-outcomes/run.py --live --repeats 2 --max-usd 0.50 --output /tmp/dispatch-live.json
python3 experiments/010-dispatch-outcomes/run.py --live --cases experiments/010-dispatch-outcomes/transfer.json --repeats 1 --max-usd 0.25 --output /tmp/transfer-live.json
```
