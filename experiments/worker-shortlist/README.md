# Show at most five workers for a routing decision

Compare the candidate with the [automatic-notes control](../automatic-worker-notes/openai.json). Keep the up-to-three note excerpts, model snapshot, tool definitions, fixtures and scoring rules fixed. Only the roster section of the prompt may change. Run the five-worker version once on each of the same 20 cases at 10 and 500 saved workers using the direct OpenAI API.

The shortlist reserves space for the authors of the notes already shown. It fills the remaining slots from worker names and the existing ranked report matches using distinct word overlap with the current message. For references such as “that one” or “both”, name matches in the preceding conversation entry break ties or provide a fallback. Workers without any match stay off the list. The router still has its tool for searching reports across the full roster. Callback prompts also cap the roster and continue to omit automatic notes.

Measure whether all expected owners are explicitly listed in each of the 16 owner-directed scenarios per size, including both owners when required. Score actual handoffs across all 20 scenarios as before. Compare first-call and full-turn input tokens, model calls, and additional history searches with the saved control. The 500-worker reference score is 19/20.
