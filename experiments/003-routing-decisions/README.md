# Routing decisions at 10 and 500 saved workers

## Results

On December 2, 2026, the small roster matched the expected routing decision in **15/20** scenarios and the large roster in **16/20**. The same 15 cases passed at both sizes. Each of the 20 first requests grew by **6,527 input tokens** when the roster gained 490 names. Total OpenRouter spend for the 40 turns was **$2.372226**. [Per-turn handoffs, instructions, replies and usage](results.json)

| Measure | 10 workers | 500 workers |
| --- | ---: | ---: |
| Reuse the expected owner | 11/14 | 11/14 |
| Contact both expected owners | 2/2 | 2/2 |
| Create a new worker | 0/2 | 1/2 |
| Ask which draft the user means | 1/1 | 1/1 |
| Make no handoff after a thank-you | 1/1 | 1/1 |
| Interaction-agent model calls | 48 | 55 |
| Interaction-agent input tokens | 185,728 | 570,654 |
| OpenRouter spend | $0.608169 | $1.764057 |

Three owner-reuse cases missed at both sizes. For the unread-mail digest, the small roster prompted OpenPoke to ask the user which digest handled unread mail. The large-roster run queried both digest workers. The Friday worker's history identified it as the owner. In the two flagged-invoice cases, three runs asked the user a question and one queried both invoice workers. None directly selected the worker whose history contained the flag. All four first-request hashes confirmed that swapping the private flag left the router's input unchanged within each size.

The basil reminder accounted for the one score difference. With 10 workers OpenPoke asked what time the user wanted. With 500 it created a worker and suggested a default time. Both sizes also asked what to say to the piano teacher. These clarifications can serve the user even though the fixture expects immediate creation.

This single pass shows higher cost and gives no evidence that a larger roster reduced routing accuracy. It also identifies a concrete test for a fix: when the fact identifying the owner moves between worker logs, the router should be able to discover it and route the follow-up accordingly.

## What the benchmark measures

The same [20 scenarios](../001-initial-benchmark/cases.json) run once at each roster size. The 500-worker roster contains the original 10 workers and 490 synthetic distractors. The two sizes alternate which goes first. Worker histories, timestamps, conversation text, tool schemas and model are fixed within each pair. The runner verifies that removing the roster entries makes both first requests identical.

OpenPoke's interaction agent processes the user turn with Sonnet 4.6. It can acknowledge the user, dispatch several workers in the same call or on subsequent calls, ask questions and wait. Its real dispatch tool creates or reuses worker names and records instructions. The harness substitutes a completed submission for background worker execution and suppresses callbacks. This measures initial routing and its model spend. It cannot establish the final quality of an email, reminder or any other worker task.

## How to read the scores

| Expected decision | Passing condition |
| --- | --- |
| Reuse (14 cases) | All handoffs go to the one existing owner and that owner receives at least one handoff. |
| Multiple owners (2 cases) | Both expected workers receive a handoff and no extra worker does. |
| Create (2 cases) | The router creates one distinct worker and contacts no other worker. This tests the creation decision. |
| Clarify (1 case) | The router asks which draft to send and makes no handoff. A deterministic phrase check scores the question. The exact reply is saved for inspection. |
| No handoff (1 case) | The router sends no worker an instruction. A brief acknowledgement is allowed. |

The two finance-flag cases swap a fact between the Tokyo and Kyoto workers' private logs. The user message, shared history and entire first request are identical within each roster size. Asking both workers to check their logs can be sensible. It misses the strict single-owner score and may still lead to a good final outcome after worker replies. A similar limitation applies when the user gives only a thread ID that appears in a worker's history.

## Reproduce

Run from the fork root with the server dependencies installed. The first two commands run offline. The third reproduces the original run and uses the OpenRouter key from the root `.env`. Use a fresh output path for a new comparison, or reuse it to resume an interrupted run.

```sh
python3 experiments/003-routing-decisions/test_evaluator.py
python3 experiments/003-routing-decisions/benchmark.py --output /tmp/openpoke-routing-offline.json
python3 experiments/003-routing-decisions/benchmark.py --live --provider openrouter --output /tmp/openpoke-routing-live.json
```
