# Reusing a worker on an email follow-up

The OpenPoke explainer uses “Did Alice reply yet?” to illustrate reusing a worker that knows the user's thread. An independent review found that at commit `7365ffc`, adding unrelated workers could remove `Email to Alice` from the five-name shortlist. Its report said “Lunch invitation sent. Awaiting a response.” Several unrelated reports said “No reply yet.” The search counted matching words and required a word inside a report, so even a search for “Alice” alone returned no worker. [OpenPoke explainer](https://www.shloked.com/openpoke) · [Regression test](../../006-worker-shortlist/test_shortlist.py)

### What changed

The search now accepts evidence from worker names and completed reports. It counts how many different workers match each query word, gives the rarest matching word priority, and uses the weights of all matching words to break ties. Repeating a word in one worker's logs counts once. A name-only match identifies the worker and carries an empty excerpt. The prompt displays only real report excerpts and still shows at most five workers, with priority for the first two current record owners. [Ranking](../../../server/services/execution/log_store.py) · [Prompt construction](../../../server/agents/interaction_agent/agent.py)

Ranking alone made the right owner visible 12/12 times. The worker started and read the mailbox 9/12 times. Three answers said there was no update without checking. The router instructions now distinguish a question about an earlier state from a question about what changed since that state. [Ranking-only traces](ranking-only.json) · [Router instructions](../../../server/agents/interaction_agent/system_prompt.md)

A later review found a first-call regression on “Did that supplier reply?” At 500 suppliers with equal current evidence, the search chose five names alphabetically before checking the previous reply, “I emailed Zephyr about the delivery.” The current search uses prior mentions in worker names to break equal scores before it takes the top five, when the user's message refers back. The regression test swaps the supplier in the previous reply, checks both name and report ties, and checks that a new topic or an explicit current name takes precedence. The live comparison below predates this tiebreaker. [Supplier regression test](../../006-worker-shortlist/test_shortlist.py)

In a separate live check at 500 saved workers, switching on the tiebreaker put the mentioned supplier first for both Zephyr and Mistral. Switching it off removed both from their first shortlists. The correct worker started and queried the empty synthetic inbox in both conditions (2/2 each). These four trials establish a change in the initial shortlist and showed equal execution outcomes. [Paired supplier traces](supplier-context-smoke.json)

### Results

| Primary outcome at 500 saved workers | Upstream | Reviewed | Ranking and prompt change | Final verification |
| --- | ---: | ---: | ---: | ---: |
| Expected worker visible on the first router call | 12/12 | 0/12 | 12/12 | 12/12 |
| Only the expected worker started and read the mailbox | 12/12 | 2/12 | 12/12 | 11/12 |
| Same execution check on the Alice request | 3/3 | 0/3 | 3/3 | 2/3 |
| Mean input tokens on the first router call | 7,586 | 3,164 | 3,198 | 3,198 |

The updated router used about 58% fewer first-call input tokens than upstream. The reviewed version's two successful reads came from the printer follow-up. Its initial shortlist missed the owner on that case too. All three arms preserved the existing reminder and draft state. [Per-trial queries, worker starts and replies](openai.json)

Final verification re-ran the updated server after restoring the latest report as the tiebreaker between equally ranked excerpts. All 12 matched fixtures produced the same initial shortlists as in the first comparison. In one Alice trial the router replied “Not seeing a reply from Alice yet” with zero worker starts or mailbox queries. The other 11 trials started the correct worker and fetched mail. The estimate and recall checks also passed on this final server (6/6 and 3/3). One verification batch encountered a provider HTTP 503 and resumed with its completed results. Estimated usage for these earlier experiments was $5.44. The later supplier check added $0.16. Charges for discarded or interrupted attempts are unknown. [Final email traces](verified-openai.json) · [Final estimate and recall traces](verified-holdout.json)

### What the evaluator observes

Four primary requests run at 500 saved workers, with no visible chat history and an empty synthetic inbox. Alice reproduces the review. The other requests cover a person, an organization and a printer whose identity is established by a fact in its report. Each arm gets the same user text, names, histories and initial records. The arms are unmodified upstream (`5b5f635`), the reviewed commit (`7365ffc`), and a fresh copy of the working server. Three repetitions rotate the order of the arms. [Primary requests](cases.json) · [Evaluator](compare.py)

Requests enter through the chat handler and execute on the pinned GPT-5.4 model. The evaluator checks the name upon entry to the real execution runtime. A fresh-read pass also requires the correct worker to invoke its email search tool successfully and the fake Gmail provider to observe a fetch. Replies, actual queries, side effects and model usage are recorded separately.

The additional cases fix identical user wording and worker histories while changing the estimate number in the simulated inbox. To pass, the correct worker must run and fetch, and the user must hear the right number after the provider returns it. A recall control supplies an earlier reference in chat and expects an answer without starting a worker. The simulated provider returns the estimate for searches containing the sender, the workshop, or the estimate. It does not implement Gmail query syntax. [Additional requests](holdout.json)

| Additional outcome at 500 saved workers | Upstream | Reviewed | Updated |
| --- | ---: | ---: | ---: |
| Original owner read the inbox and the reply gave the provider's estimate number after the read | 6/6 | 0/6 | 6/6 |
| Reply gave the correct estimate number after the read, allowing any worker | 6/6 | 5/6 | 6/6 |
| Recalled the user's earlier reference from chat with zero worker starts | 3/3 | 3/3 | 3/3 |

The reviewed server often created a new worker that found the estimate. Grading only the answer would miss the failure to reuse the thread's owner. [Additional trial traces](holdout-openai.json)

The updated server also passed the execution criterion on one further live pass through the 12 groups in the existing dispatch suite, including the 10- and 500-worker scheduling cases. The control in that suite uses the earlier new-work prompt and dispatch behavior. The email comparison above uses a clean upstream checkout and the actual reviewed commit for its controls. These are small synthetic suites on one model. Search still reads worker logs each turn that requests report evidence. [Dispatch checks](dispatch-smoke.json)

### Reproduction

From the repository root, the first two commands run offline. The remaining commands call the OpenAI API and require a fresh output path.

```sh
python3 experiments/006-worker-shortlist/test_shortlist.py
python3 experiments/004-worker-history-lookup/test_lookup.py
python3 experiments/010-dispatch-outcomes/005-email-followups/compare.py --ranking-only --output /tmp/email-ranking.json
python3 experiments/010-dispatch-outcomes/005-email-followups/compare.py --output /tmp/email-followups.json
python3 experiments/010-dispatch-outcomes/005-email-followups/compare.py --holdout --output /tmp/email-holdout.json
python3 experiments/010-dispatch-outcomes/005-email-followups/compare.py --verify-against experiments/010-dispatch-outcomes/005-email-followups/openai.json --output /tmp/email-verified.json
python3 experiments/010-dispatch-outcomes/005-email-followups/compare.py --holdout --verify-against experiments/010-dispatch-outcomes/005-email-followups/holdout-openai.json --output /tmp/email-holdout-verified.json
python3 experiments/010-dispatch-outcomes/004-new-work/compare.py --live --repeats 1 --output /tmp/email-dispatch-smoke.json
```
