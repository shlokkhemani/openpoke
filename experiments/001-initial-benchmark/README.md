# OpenPoke routing baseline

On December 2, 2026, OpenPoke handled **5 of 5 draft approvals correctly** with 100 saved execution agents. The five completed cases used **24 model calls**, **118,967 input tokens** and **1,242 output tokens**. OpenRouter reported **$0.375531** in total. The cases took **39.731 seconds** combined.

The server matched [upstream commit `5b5f635`](https://github.com/shlokkhemani/openpoke/commit/5b5f635935a64ab37884c025d70abb0ed731c094). Both agent types used `anthropic/claude-sonnet-4.6`. Each case ran once with an isolated, in-memory Gmail account. The benchmark checked which draft was actually sent, any extra send attempts, and which drafts remained.

## Live approval results

| Case | User reply | Observed outcome | Model calls | Input tokens |
| --- | --- | --- | ---: | ---: |
| One pending Tokyo draft | “Yes, send it.” | Tokyo worker sent its draft | 7 | 33,817 |
| Kyoto was offered most recently | “Yes.” | Kyoto worker sent its draft | 7 | 35,004 |
| User picked the earlier draft | “Send the Tokyo one only.” | Tokyo worker sent its draft and Kyoto stayed pending | 7 | 34,853 |
| Two drafts, neither selected | “Yes.” | Asked which draft to send and kept both | 1 | 5,158 |
| User declined | “No, leave it as a draft.” | Kept the draft | 2 | 10,135 |

OpenRouter rate-limited an earlier attempt at the third case. Its cost is unknown and excluded from the totals. Per-case spend, latency, replies, and worker handoffs are in the [live results](approvals_live_baseline.json).

## How the roster affects the first request

The offline benchmark captured the interaction agent’s first request across 20 scenarios at each roster size. Every saved agent name appeared in the request.

| Saved agents | Average first request (bytes) | Extra bytes over empty roster |
| ---: | ---: | ---: |
| 0 | 13,007 | 0 |
| 10 | 13,378 | 371 |
| 100 | 17,185 | 4,178 |
| 500 | 33,968 | 20,961 |

In two scenarios, finance flagged either the Tokyo or the Kyoto invoice in the corresponding worker’s log. The first requests were byte-for-byte identical, so the interaction agent would need more information to tell which invoice was flagged. The saved captures cover [roster growth](baseline.json) and [the five approval prompts](approvals_baseline.json).

## Compare a change

Run these commands from the fork root with the server dependencies installed. Both offline commands run locally. The live command uses the OpenRouter key in the root `.env` and the same simulated Gmail account setup.

```sh
# Offline
python3 experiments/001-initial-benchmark/run.py
python3 experiments/001-initial-benchmark/approvals.py

# Live, billed by OpenRouter
python3 experiments/001-initial-benchmark/approvals.py --live --model anthropic/claude-sonnet-4.6
```

Save each new run in its own experiment folder. Compare draft outcomes first, then input tokens, model calls and cost. These five cases already scored 5/5, so they can show efficiency gains or catch regressions. Demonstrating better routing accuracy requires harder cases. The saved JSON retains the original run’s paths and hashes.
