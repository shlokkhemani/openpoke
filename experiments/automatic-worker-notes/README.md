# Show matching worker reports before routing

For each incoming user message, search the same worker histories used by the optional lookup tool. Use words from the current user message, discard common grammatical words, and attach at most three dated excerpts to the prompt before the user request. Keep the tool, system instructions, full roster and worker callback behavior from the [optional lookup experiment](../worker-history-lookup/README.md).

## Test design

Run the [20 routing cases](../initial-benchmark/cases.json) once with 10 and once with 500 workers using the same pinned GPT-5.4 snapshot. Compare with both saved GPT-5.4 runs. Check that removing the inserted notes restores the previous prompt apart from the independently verified roster. Record the actual excerpts so a bad search can be distinguished from a wrong handoff despite good evidence.

Use the same Sonnet validation rule as the first experiment. The candidate must select the correct owner on all four swapped-flag turns and meet or exceed the unchanged GPT-5.4 score at each roster size (17/20 and 16/20). Report gains and losses against optional lookup, including regressions on other cases. If the rule is met, repeat with Sonnet 4.6 on OpenRouter and compare with the saved Sonnet baseline. All scores cover the initial routing turn.
