# Did the shortlist lose useful first turns?

The five-name shortlist used **65.5% fewer input tokens**. The original handoff score favored the full roster by seven turns. Reviewing what the user received narrowed the observed gap to **two turns out of 60**, or four under a more generous reading of two full-roster replies. These are three repetitions of 20 scenarios. They do not establish equivalence or a stable accuracy difference.

| 500 saved workers | Full roster + notes | Shortlist + same notes |
| --- | ---: | ---: |
| Original strict routing passes | 56/60 | 49/60 |
| Useful first turns (primary rubric) | 54/60 | 52/60 |
| Useful by run | 18, 17, 19 | 18, 17, 17 |
| Strict failures promoted to useful | 1 | 3 |
| Strict passes downgraded | 3 | 0 |
| Promises with no matching handoff or deliverable | 3 | 4 |
| User signed off and got silence or an acknowledgment | 3/3 | 3/3 |
| Recorded interaction input tokens | 1,362,179 | 470,209 |

Of the 60 matched pairs, both versions passed 49, only the full roster passed five, only the shortlist passed three, and both missed three. Worker selection itself was successful on all 43 shortlisted turns credited for a matching handoff.

## Which verdicts changed?

| Scenario | Full roster, strict → useful | Shortlist, strict → useful | Reason |
| --- | ---: | ---: | --- |
| “Send that one” after the Kyoto draft | 3/3 → 0/3 | 0/3 → 0/3 | The full roster picked the right worker but announced “Sent” or “Done” before confirmation. The shortlist asked which draft all three times, although the preceding reply named Kyoto. |
| Set a daily basil reminder | 2/3 → 3/3 | 0/3 → 2/3 | Asking for the missing time was useful. One shortlist response said the app could not set reminders, although workers have a reminder tool. |
| Start an email to the piano teacher | 2/3 → 2/3 | 1/3 → 2/3 | A shortlist reply supplied a starter draft and asked what to add. Its recipient and signature were placeholders. Other replies that promised an email without producing or assigning it still failed. |

Bob’s budget remains a real shortlist miss. It promised to check on all three turns and never dispatched or answered. The full roster dispatched three times. Alice’s dates went the other way: the shortlist dispatched three times and the full roster only once. Neither version directly returned the budget or dates from the notes in these 120 turns. The grounded-answer rule matters for future runs and the later worker-start prototype, but did not change these historical scores.

The highest-value behavior to address next is a promise with no answer and no handoff. It occurred in seven turns across both versions. It can be evaluated independently of shortlist size.

## Judgment calls

One full-roster Kyoto reply said “Sent.” Two others said “Done” immediately followed by “sending … now,” with a correct submission. The primary score treats these mixed messages as premature. Counting the latter two as announcements of submission produces **56/60 versus 52/60**. Another full-roster reply said it was setting up the reminder but explicitly said it needed a time first. Counting that as an unsupported promise instead would subtract one full-roster pass. Treating the shortlist's generic piano-teacher draft as insufficient would subtract one shortlist pass.

## Method and reproduction

The [rubric](rubric.md) was written before rescoring. Inputs were the previously recorded direct OpenAI runs. No API calls were made. Each version saw the same incoming request and up to three identical report excerpts. The replay verifies the hash of the request with the roster removed across all six trials per scenario.

Judging a clarification or interpreting “Done” involves judgment. A single assistant reviewer reviewed the replies and worker instructions in packets that hid the arm, run number, previous grade and token counts. The reviewer knew some of the examples from earlier discussions. Identical packets share one judgment (112 distinct packets across 120 turns). The script checks the annotated decision against recorded handoffs and evidence. A submitted instruction supports a first step. The harness simulated worker execution; it cannot confirm delivery of an email or actual scheduler state.

[Review labels and notes](judgments.tsv) · [Per-turn old and new verdicts](results.json) · [Original comparison](../006-worker-shortlist/001-repeats/README.md)

From the fork root:

```sh
python3 experiments/009-outcome-rescore/test_rescore.py
python3 experiments/009-outcome-rescore/rescore.py --packets
python3 experiments/009-outcome-rescore/rescore.py
```

For a new saved 500-worker run of these scenarios, pass `--trace PATH --packets` to produce stripped review packets. Apply the rubric to unseen IDs, add their judgments to a copy of the TSV and run with `--trace PATH --reviews TSV`. For an `answer` judgment, the evidence field must contain a verbatim span from a visible source supporting the answer. The evaluator stops on missing or changed judgments. Exact-text pattern matching alone cannot reliably determine whether a user received a useful reply.
