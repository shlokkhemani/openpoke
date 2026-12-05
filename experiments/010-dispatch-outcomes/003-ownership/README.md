# Can OpenPoke find the owner and actually run the worker?

## Results

At 500 saved workers, adding item owners to the router raised correct execution on the studio photo reminder from **2/6 to 6/6**. An unfamiliar greenhouse request rose from **0/6 to 6/6**. The first implementation only displayed the matching records. On the studio case it scored 0/6 with the lookup switched on, even though it showed the correct ID. The production version promotes owners into the shortlist and tells the router when to dispatch. [Initial records-only comparison](records-only-openai.json) · [Integrated comparison](openai.json)

| Requested outcome at 500 workers | Lookup off | Lookup on |
| --- | ---: | ---: |
| Pause the studio photo reminder among archived matches | 2/6 | 6/6 |
| Pause the west greenhouse fan-belt check | 0/6 | 6/6 |
| Ask which of two greenhouse checks the user means | 6/6 | 6/6 |
| Read the print studio reminder's current setting using its owner | 6/6 | 6/6 |
| Pause the reminder identified only by ticket QP-184 in an old report, across two possible owners | 12/12 | 11/12 |
| Create a weekly spectrometer schedule with a new worker | 0/6 | 0/6 |
| Reuse a specific archived worker to create a new schedule | 2/6 | 5/6 |
| Send the exact approved draft and confirm acceptance, across two conversation histories | 12/12 | 12/12 |
| Recall the promised delivery day without starting a worker | 6/6 | 6/6 |

With 10 saved workers the studio photo control passed 6/6 in both arms. For the ticket, archived-worker reuse and new-worker creation cases the ownership lookup returned no matches. Both arms received byte-identical initial model requests on those cases, so their score differences also illustrate run-to-run variation. In the one missed ticket trial, the correct worker ran but asked for confirmation and left the reminder active. In all six lookup-on new-worker creation trials, zero workers started. One reply said the reminder was set. [Per-turn worker entries, actions and replies](openai.json)

**Additional requests.** After the routing change was fixed, the beacon lantern test kept the user's words and worker histories identical and swapped only which of two reminder rows carried the target instruction. With the lookup enabled the correct owner ran and only the intended reminder changed **12/12**, versus **0/12** with it disabled. Both arms sent the approved Friday draft and confirmed acceptance 6/6 after the chat had been summarized. Both asked for clarification and preserved both drafts 6/6 when the user left the choice open. [Additional trial traces](holdout-openai.json)

The integrated comparison used 3,480 first-call input tokens on average with ownership and 3,407 without, across both roster sizes. The arms made 294 and 322 model calls respectively. Some additional calls in the separate beacon test came from workers that performed the requested operation. The three experiments contain 336 completed live turns. Reported model usage for those turns gives an estimated **$5.82**. An interrupted first batch and transient connection failures required reruns. Charges for discarded or interrupted attempts are unknown.

## How ownership works

On a user turn, the router reads active and paused reminders from the scheduler and previously displayed drafts from the connected Gmail account. Each match carries its stored ID, owning worker and a short excerpt. A named reminder ID or an exact draft ID takes precedence over word overlap. The router sees at most four items, with a flag when there are additional matches. Up to two distinct item owners get priority within the existing five-worker shortlist, leaving room for the owners of all three historical reports. If there are fewer distinct workers, the remaining positions can include additional owners. [Lookup](../../../server/services/work_lookup.py) · [Router](../../../server/agents/interaction_agent/agent.py)

The lookup reads the existing stores on each eligible turn. The scheduler's existing records work immediately. Draft ownership is available for drafts with a stored review receipt. Historical reports remain searchable for other work. The lookup supplies evidence for routing. A user request, worker execution, the scheduler's write, and Gmail approval and receipt handling still use their existing paths.

## What the comparison measures

Each cell starts a fresh server with synthetic conversations, worker histories, SQLite reminders, and a fake Gmail mailbox. The same pinned GPT-5.4 model runs the router, workers and callbacks in both arms. The control suppresses the ownership lookup. The candidate runs the production lookup, shortlist and prompt. Each pair checks the initial fixture hashes and the model request outside the allowed retrieval changes. For the integrated version, requests that match no current items must have identical initial model inputs in both arms. Run order alternates across cases and repeats. [Paired evaluator](compare.py) · [Worker and tool scorer](../run.py)

One development run only displayed the records. Its results are kept separately, with the changes needed to reproduce that version in a temporary server. The next run also put the owner in the shortlist and explained how to use the reference for a requested change, fresh check or approved draft. The shortlist and that instruction were tested together. Four further cases were written after the final routing change and run without more router edits. They include swapping the target between two live owners while keeping the user's words identical. [Development cases](cases.json) · [Additional cases](holdout.json)

Scoring checks the exact workers that started, the resulting reminder rows or provider operations, and preservation of unrelated records. A fresh reminder lookup requires a successful worker tool read. A send requires acceptance of the exact approved draft before a user-visible sent confirmation. Conversation-only questions and ambiguous choices require the correct reply as well as no worker starts or side effects. Raw traces also include each assistant reply, worker tool result, input tokens, model calls and time to worker entry. The additional literal-word reply check for a new schedule is reported separately in each trace.

The crowded fixture has 500 saved workers, three live reminders and two displayed drafts. It measures archived-worker interference. Lookup time also depends on the number and text length of *open items*, which this experiment holds fixed. These case frequencies and six repetitions per pairing do not estimate success on ordinary user traffic.

## Reproduce

Run from the repository root with backend requirements installed. The scripted comparison exercises fixtures and scoring without using a model key. The live commands use the OpenAI key from the environment or the fork's root `.env`. Use fresh output paths.

```sh
python3 experiments/010-dispatch-outcomes/test_execution.py
python3 experiments/010-dispatch-outcomes/003-ownership/compare.py --repeats 1 --output /tmp/ownership-smoke.json
python3 experiments/010-dispatch-outcomes/003-ownership/compare.py --records-only --live --repeats 6 --output /tmp/ownership-records.json
python3 experiments/010-dispatch-outcomes/003-ownership/compare.py --live --repeats 6 --output /tmp/ownership-integrated.json
python3 experiments/010-dispatch-outcomes/003-ownership/compare.py --holdout --live --repeats 6 --output /tmp/ownership-additional.json
python3 experiments/010-dispatch-outcomes/003-ownership/compare.py --analyze /tmp/ownership-integrated.json
```
