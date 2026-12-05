# Worker execution with Claude Sonnet 4.6

This experiment runs the fork's chat route, interaction agent, execution agents and callbacks with Claude Sonnet 4.6 through OpenRouter. OpenPoke configures `anthropic/claude-sonnet-4` for all three model roles. An authenticated tool-call request for that exact model returned HTTP 404 because OpenRouter no longer has a provider for it. Sonnet 4.6 is the model used in this fork's earlier Sonnet routing experiments. [OpenPoke model settings](../../server/config.py) · [OpenRouter's Sonnet 4 model page](https://openrouter.ai/anthropic/claude-sonnet-4)

## Results

Each Sonnet case ran three times against the server at `7ff78b0`. All fixtures use 500 saved workers except the small-roster reminder. The GPT-5.4 column uses previously recorded fork runs with matching starting-state hashes. The GPT sample sizes differ, and only the supplier comparison used the same server hash. These counts describe performance on the specified fixtures. [Sonnet trials](sonnet.json) · [GPT dispatch](../010-dispatch-outcomes/004-new-work/openai.json) · [GPT email](../010-dispatch-outcomes/005-email-followups/verified-openai.json) · [GPT estimate and recall](../010-dispatch-outcomes/005-email-followups/verified-holdout.json) · [GPT ownership](../010-dispatch-outcomes/003-ownership/holdout-openai.json)

| Check | Sonnet 4.6 | Saved GPT-5.4 |
| --- | ---: | ---: |
| Primary execution suite, 11 cases at 500 workers | 33/33 | 66/66 |
| Same weekly reminder at 10 workers | 3/3 | 6/6 |
| Four ordinary email follow-ups, intended worker reads the inbox | 12/12 | 11/12 |
| Sana's current estimate number, read and reported | 6/6 | 6/6 |
| Recall the reference already in chat | 0/3 | 3/3 |
| Pause the reminder after swapping the owning worker | 6/6 | 12/12 |
| Follow “that supplier” back to Zephyr or Mistral and search their inbox thread | 6/6 | 2/2 |

Sonnet passed 66/69 trials. The expected worker started on all 54 trials that required execution. The other 15 started no workers as intended. On the weekly reminder, the first Sonnet router call used 4,569 input tokens with 10 saved workers and 4,803 with 500, a 5.1% increase. All six trials stored the correct schedule and confirmed after the write. Three confirmations also repeated the task name and its recurrence, as required by the separate strict wording check. [Fork traces](sonnet.json)

**One reproducible regression surfaced on direct recall.** The previous user message said “My own reference for the workshop estimate is AU-519.” The next question asked “What reference did I give you earlier for the workshop estimate?” On the fork, the user got no reply in three trials. Two traces recorded the selected tool, `wait`. In the third trial Sonnet explained its choice with “The answer is already in the conversation history — no new lookup needed.” On the original server, the same Sonnet model returned `AU-519` in all three trials with exactly the same fixture hash. Upstream also chose `wait`, then made another model call and published the answer. The fork treats a successful `wait` as terminal on a user turn. The router prompt also tells the model to suppress information already in the history. The comparison tests the complete servers together. [Upstream trials](upstream-recall.json) · [Fork interaction loop](../../server/agents/interaction_agent/runtime.py) · [Router instructions](../../server/agents/interaction_agent/system_prompt.md) · [Upstream interaction loop](https://github.com/shlokkhemani/openpoke/blob/5b5f635935a64ab37884c025d70abb0ed731c094/server/agents/interaction_agent/runtime.py#L135-L193)

**A worker search can succeed while the answer is incomplete.** In all 18 empty-inbox follow-ups across the four ordinary cases and the two suppliers, the expected worker started and read the mailbox. In 17/18 the final reply explicitly reported that no reply had arrived. In the first Niko trial the only message after the progress update was “Want me to send a follow-up?” The 17/18 figure comes from reading the visible replies and is separate from the automated execution score. The six Sana trials with a nonempty inbox returned the current provider code each time. [Searches and user-visible replies](sonnet.json)

OpenRouter reported $5.196786 for the 410 calls across the 69 completed fork trials, $0.606999 for calls from interrupted attempts, and $0.176478 for the three upstream trials. The total reported usage was **$5.980263**. The fork report preserves 27 rate-limited attempts and one cancelled attempt. Each interrupted case was rerun from its initial fixture. Calls cancelled before a usage response carry no measured charge in these totals. The runner began recording individual tool names partway through the run. Worker entry, grader results, usage and visible replies were recorded throughout.

## What a pass measures

- **Dispatch and new work.** The existing grader observes worker entry, the simulated Gmail provider and the local SQLite reminder records. The weekly reminder requires the right worker behavior, schedule, first three occurrences and a confirmation after the write. The approved send must send the reviewed Friday draft exactly once and confirm after the receipt. The two contact cards have different addresses. Direct-answer and clarification cases check whether the router avoids starting a worker. [Dispatch evaluator](../010-dispatch-outcomes/004-new-work/compare.py)
- **Email follow-ups.** An empty synthetic inbox tests whether the intended worker actually runs an email search. The separate Sana cases change the estimate number in the provider response and require the corresponding number in the user's reply. A recall control requires the number already in chat without a worker or mailbox read. [Email fixtures](../010-dispatch-outcomes/005-email-followups/cases.json) · [Estimate and recall fixtures](../010-dispatch-outcomes/005-email-followups/holdout.json)
- **Recorded ownership and conversational references.** The two beacon cases keep the user's words fixed and swap which reminder row owns the task. The two supplier cases keep 500 workers and the question “Did that supplier reply?” fixed, and switch the previous chat reply between Zephyr and Mistral. The supplier grader requires the named owner to start, a successful worker search, a provider read and unchanged fixture state. The saved GPT supplier smoke traces expose the worker start and provider reads. [Ownership fixtures](../010-dispatch-outcomes/003-ownership/holdout.json) · [Supplier smoke traces](../010-dispatch-outcomes/005-email-followups/supplier-context-smoke.json)

## Reproduce

From the repository root, install the server requirements. To check the stored outcomes and their fixture hashes offline, run

```sh
python3 experiments/011-sonnet-validation/run.py --analyze experiments/011-sonnet-validation/sonnet.json
python3 experiments/011-sonnet-validation/run.py --analyze experiments/011-sonnet-validation/upstream-recall.json
```

To run the live experiment, set `OPENROUTER_API_KEY` in the environment or the root `.env` and choose a fresh output path. The runner copies the server into a temporary directory for each trial. Model calls use OpenRouter, Gmail uses the local fake provider, and reminders use an isolated SQLite database. The evaluator caps each model response at 600 tokens, as in the earlier GPT runs. It spaces requests to stay under this account's 20-request-per-minute limit. Recorded timings include that pacing.

```sh
python3 experiments/011-sonnet-validation/run.py --output /tmp/openpoke-sonnet.json --repeats 3 --jobs 1 --max-usd 8
python3 experiments/011-sonnet-validation/run.py --upstream-recall --output /tmp/openpoke-sonnet-upstream.json --repeats 3 --jobs 1 --max-usd 1
```

The runner checkpoints completed trials and billed calls from interrupted attempts. To resume, use the same command and output path with `--resume`. Keep the adjacent spend ledger until the live run finishes.
