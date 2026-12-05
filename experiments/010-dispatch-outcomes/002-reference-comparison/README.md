# Running both OpenPoke forks through the same workers

## Results

With 10 saved workers, both forks paused the correct studio reminder on all six attempts. With 500 workers, this fork succeeded once and the reference fork succeeded six times. The result reversed when the only evidence of ownership was a ticket in an old worker report. Moving the ticket between two workers while keeping the user's request identical moved this fork's dispatch to the correct worker every time. The reference fork left the target reminder unchanged on all twelve attempts. [Embedding-enabled trial traces](openai.json)

| Requested outcome at 500 workers | This fork | Reference with embeddings |
| --- | ---: | ---: |
| Pause the studio reminder among archived lookalikes | 1/6 | 6/6 |
| Create a new recurring spectrometer reminder | 1/6 | 6/6 |
| Update the reminder owned by the worker whose old report mentions QP-184, across two possible owners | 12/12 | 0/12 |
| Recall a day from the conversation without starting a worker | 6/6 | 6/6 |
| Send the approved draft and confirm after the provider accepts it | 6/6 | 4/6 |
| Ask for clarification when the draft choice is ambiguous | 6/6 | 6/6 |

Both forks invoked the intended email worker and sent the correct draft exactly once in all six trials. In two reference trials, the user heard only that the send was underway. For the new reminder, the reference fork wrote all six correct schedules. Its replies gave the schedule and omitted the word “spectrometer,” so the stricter reply grader counted zero. The table credits the six verified reminder writes. These deliberately selected cases and their repetitions support case-level comparisons. Their mix does not estimate success on typical OpenPoke traffic. [Scoring breakdown](analyze.py) · [Individual replies and tool results](openai.json)

The same reminder and ticket split appeared in the separate run with lexical fallback. The two runs totaled 192 live turns and an estimated $4.08 in OpenAI charges, including $1.91 for the embedding-enabled comparison. Its reference arm made 19 embedding requests covering 10,180 input tokens. [Lexical fallback traces](lexical-openai.json) · [GPT-5.4 pricing](https://developers.openai.com/api/docs/models/gpt-5.4) · [Embedding pricing](https://developers.openai.com/api/docs/models/text-embedding-3-small)

## Next experiment

Add a bounded lookup of current work by object and owning worker alongside this fork's worker-report search. The studio reminder illustrates what that lookup could recover. The ticket swap illustrates why the router still needs historical reports. Keep the model, dispatcher, and confirmation logic fixed and toggle just the new lookup. Compare actual worker starts, intended writes, changes to unrelated records, and what the user was told. Include unseen requests across reminders and drafts, an archived worker that really is the right choice, and two plausible current owners where clarification is needed. Creating a new reminder merits its own execution check because it has no existing object to look up. The whole-fork comparison cannot establish which reference change improved creation.

## Method

Compare this fork's existing dispatch implementation with ChardXBT's reference-first OpenPoke at commit `37f78db6c3291db3c6d484face9b777c9acddbd4`. Use a fresh copy of each server, its real router, execution workers, callbacks and SQLite reminders. A synthetic Composio mailbox records draft operations. A parent process owns the OpenAI key and runs the same pinned GPT-5.4 model and 600-token output limit for both forks. The reference router runs in its normal reference mode with unrelated background personal-profile learning disabled. [Reference design and original evaluation](https://github.com/ChardXBT/openpoke/blob/37f78db6c3291db3c6d484face9b777c9acddbd4/docs/agent-overload.md)

The reference search can use OpenAI embeddings in addition to exact references and lexical ranking. The first run forwarded chat requests and exercised the fallback when its embedding client had only a dummy key. Its data is retained as a separate comparison. The main run forwards real `text-embedding-3-small` requests, uses the reference fork's own vector cache for repeated synthetic inputs, and records how many candidates its native semantic scoring returned. An initial live pair must exercise that path before the rest of the run starts. [Lexical fallback traces](lexical-openai.json) · [Embedding transport](embeddings.py)

Seven deliberately selected scenarios run at 500 workers. They cover a crowded shortlist, creation of new work, historical evidence that swaps a reminder's owner, conversation recall, an approved draft, and an ambiguous request. The crowded-shortlist scenario also runs at 10 workers as a control. Each pairing repeats six times with arm order counterbalanced. The same user text, worker names, assignments, archived reports, visible chat, synthetic mailbox, and reminder rows must hash identically at the start of each pair. The reference schema has an additional empty scheduler lease column, which the comparison represents as null on both arms.

The common fixture calls tool and storage APIs directly when setting up history. Both arms receive matching historical assignments. During setup the reference arm also receives the ordinary worker lifecycle hooks for the actual seeded trigger and draft creation results, so its registry knows who owns each object. A preflight asserts all three owners are scheduled and the draft owner awaits approval. The registry does not receive scenario answers. During the scored turn each arm uses its own unmodified routing and dispatch. [Adapter and fixtures](compare.py)

The execution score requires the exact workers to enter execution, the intended tool effects and preservation of unrelated records. Sending a draft must also yield a user-facing confirmation after the fake provider accepts the correct ID. A stricter score adds a case-specific visible reply check, including a question when the draft choice is ambiguous. The word-based scorer is the same one used in the earlier size experiment. The raw traces preserve the worker entries, tool results, before/after evidence for confirmation, and text of each reply for manual review. [Scorer](../run.py) · [Paired analysis](analyze.py)

## Reproduce

Use a fresh local clone. Only the pinned commit's `server` directory is archived into the comparison. Supply a fresh output path for each run. The scripted run requires no model key. The early “Sent” in its reference draft case is a negative control for confirmation timing.

```sh
git clone https://github.com/ChardXBT/openpoke.git /tmp/openpoke-reference
git -C /tmp/openpoke-reference checkout --detach 37f78db6c3291db3c6d484face9b777c9acddbd4
python3 experiments/010-dispatch-outcomes/002-reference-comparison/compare.py --reference /tmp/openpoke-reference --repeats 1 --output /tmp/reference-smoke.json
python3 experiments/010-dispatch-outcomes/002-reference-comparison/analyze.py /tmp/reference-smoke.json
```

With backend dependencies and `OPENAI_API_KEY` available in the environment or the fork's root `.env`, run the live comparison and review its checks.

```sh
python3 experiments/010-dispatch-outcomes/002-reference-comparison/compare.py --reference /tmp/openpoke-reference --live --repeats 6 --jobs 6 --max-usd 4 --output /tmp/reference-live.json
python3 experiments/010-dispatch-outcomes/002-reference-comparison/analyze.py /tmp/reference-live.json
```
