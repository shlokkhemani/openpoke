# Does a larger roster hurt draft approval routing?

This experiment runs unchanged OpenPoke with 10 and 500 saved workers. It asks whether a larger roster changes the selected worker, the resulting Gmail action, or the number of tokens needed to complete the turn.

## Result

The larger roster added **6,525 input tokens to the first request in each of the 15 matched pairs**. It used **2.28 times as many input tokens** across the full conversations and cost **2.21 times as much**. Both sizes chose the expected workers and produced the expected mailbox effects in all 15 trials. [Per-trial results and totals](results.json)

| Across 15 trials per size | 10 workers | 500 workers |
| --- | ---: | ---: |
| Correct worker selection on the 9 send trials | 9/9 | 9/9 |
| No handoff on the 6 ambiguous or declined trials | 6/6 | 6/6 |
| Correct mailbox effect | 15/15 | 15/15 |
| Mean input tokens on the first request | 3,914.2 | 10,439.2 |
| Whole-trial input tokens | 297,171 | 678,869 |
| Model calls | 73 | 75 |
| OpenRouter spend | $0.947058 | $2.097357 |

Total billed cost was **$3.044415** on December 2, 2026. The first requests matched outside the roster in every pair. All 30 trials used the same reported provider. The complete request sequences could vary after the first model decision.

The five conversations all had recent draft history identifying the owners. The result establishes overhead for this workflow. Routing accuracy for older or less explicit references remains open. The automated scores cover handoffs and Gmail effects. For example, twice at the smaller size the assistant suggested confirming *both* drafts after an ambiguous “Yes”; it sent neither. Timing includes provider waits and is not used to infer a speed difference.

## Where the extra tokens enter

OpenPoke builds this roster in [the interaction agent](../../server/agents/interaction_agent/agent.py). It reads every saved worker name into the user message. The same prompt construction runs again when a worker reports back.

## Test design

- Each run starts with the same 10 workers. The large roster adds 490 names, including eight close matches such as “Alice / Tokyo receipts” and “Alice / Kyoto invoice archive”. Both rosters use the same fixed sort order for names they share.
- The five cases cover a single pending draft, approval of the latest draft, selection of the earlier draft, an ambiguous approval and a refusal. Each case runs three times at each size. The runner alternates which size goes first across cases and repeats.
- Every trial uses a fresh copy of the server, the normal chat entry point, a simulated Gmail inbox and Sonnet 4.6 through OpenRouter. The user messages, worker history and draft IDs are fixed. The runner checks that each case's first model request is identical across trials after removing the roster entries.
- The routing evaluator compares the workers contacted with the expected owners. An extra or wrong owner fails. A repeat contact with the right worker adds to the call count. The Gmail evaluator checks the exact sends, send attempts, remaining drafts and other recorded writes. The ambiguous and declined cases expect no handoff and no send. The reply text is saved for inspection.
- First-request input tokens measure the cost of adding the roster before model behavior can diverge. Whole-trial tokens and billed cost also include subsequent model decisions, worker calls and replies.

## Reproduce

From the fork root, with the server dependencies installed, run the offline control check or the paid live comparison. Supply a fresh output path for a new run. Reuse the same path to resume an interrupted run on the same revision.

```sh
python3 experiments/002-roster-size/test_evaluator.py
python3 experiments/002-roster-size/compare.py --output /tmp/roster-offline.json
python3 experiments/002-roster-size/compare.py --live --output /tmp/roster-live.json
```

The offline evaluator test deliberately routes to the wrong worker and varies which draft it sends. It checks that the worker score fails even when the correct draft goes out.

Each saved trial includes the selected workers, final mailbox effect, user-visible replies, model calls, provider, timing, input and output tokens, and billed cost.
