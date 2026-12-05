# Show at most five workers for a routing decision

Two subsequent runs at 500 workers brought the three-run totals to 56/60 for the full roster and 49/60 for the shortlist. [Repeat results by case](001-repeats/README.md)

**With 500 saved workers, the shortlist cut full-turn input tokens by 64.3%. The strict routing score fell from 19/20 to 16/20 in this run.** Every expected owner appeared on the initial shortlist for all 16 owner-directed cases at each size. This includes both multi-worker tasks. All four swapped-invoice trials passed. [OpenAI trial traces](openai.json)

| Across 20 turns per size | 10 saved, full | 10 saved, shortlist | 500 saved, full | 500 saved, shortlist |
| --- | ---: | ---: | ---: | ---: |
| Average names in roster section | 10 | 2.35 | 500 | 2.90 |
| Correct routing decisions | 18/20 | 18/20 | 19/20 | 16/20 |
| Mean first-call input tokens | 2,935 | 2,865 | 8,127 | 2,869 |
| Full-turn input tokens | 165,205 | 161,396 | 454,053 | 162,165 |
| Model calls | 54 | 54 | 55 | 54 |
| Explicit follow-up searches | 0 | 0 | 0 | 1 |

At 500 workers the candidate gained the travel-dates handoff and lost four previously passing decisions. For the budget check it acknowledged the request without dispatching. For “Send that one” it asked for clarification despite listing the Kyoto worker first. On the two new tasks it asked for a reminder time or drafted text itself instead of creating a worker. No incorrect worker received a handoff in those four misses.

The two new tasks had byte-identical initial prompts at 10 and 500 shortlisted workers, yet both passed only at 10. Each case ran once at each size, so the score difference cannot establish how much is due to model variation. Input-token totals include the additional history lookup and subsequent model calls. The local search still reads the saved worker logs.

Only the direct OpenAI API was used for the live candidate. The 40 new turns cost an estimated **$0.2094**, compared with $0.3109 for the saved full-roster run, using reported cached, uncached and output tokens. The experiment demonstrates token savings. It did not meet the 500-worker target of 19/20 correct decisions.

## Method

Compare the candidate with the [automatic-notes control](../005-automatic-worker-notes/openai.json). Keep the up-to-three note excerpts, model snapshot, tool definitions, fixtures and scoring rules fixed. Only the roster section of the prompt may change. Run the five-worker version once on each of the same 20 cases at 10 and 500 saved workers using the direct OpenAI API.

The shortlist reserves space for the authors of the notes already shown. It fills the remaining slots from worker names and the existing ranked report matches using distinct word overlap with the current message. For references such as “that one” or “both”, name matches in the preceding conversation entry break ties or provide a fallback. Workers without any match stay off the list. The router still has its tool for searching reports across the full roster. Callback prompts also cap the roster and continue to omit automatic notes.

Measure whether all expected owners are explicitly listed in each of the 16 owner-directed scenarios per size, including both owners when required. Score actual handoffs across all 20 scenarios as before. Compare first-call and full-turn input tokens, model calls, and additional history searches with the saved control. The 500-worker reference score is 19/20.

## Reproduce

From the fork root with server dependencies installed, run the offline tests and replay or the paid OpenAI comparison. The last command compares the candidate to the recorded full-roster control without making API calls.

```sh
python3 experiments/006-worker-shortlist/test_shortlist.py
python3 experiments/003-routing-decisions/benchmark.py --output /tmp/shortlist-offline.json
python3 experiments/003-routing-decisions/benchmark.py --live --provider openai --output /tmp/shortlist-openai.json
python3 experiments/006-worker-shortlist/compare_results.py /tmp/shortlist-openai.json
```
