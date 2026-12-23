# Isolated incident regression

25 known synthetic cases across 9 families. One run per case, no response cache, no history reads, no human decisions or applied changes.
Model: `qwen3:4b-instruct` (`0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`).

Usage: 71,830 input tokens, 2,081 output tokens, 165 read calls and 123 recorded replies.

| Check | Matched / applicable |
| --- | ---: |
| Failure family | 25/25 |
| First affected component | 20/20 |
| Cause terms + family + component | 17/20 |
| Decision to attribute or abstain | 22/25 |
| Remedy type | 22/25 |

The [grader](../../blind_score.py) checks reference terms, not semantic correctness. Cause excludes expected abstentions. A matching remedy type does not validate the fix. These cases informed development and are not a held-out benchmark.

| Case | Expected | Reported | Unmatched checks |
| --- | --- | --- | --- |
| amber-209 | auth | auth | - |
| azur-6 | sql | sql | - |
| basil-88 | sql | sql | cause, abstention, remedy |
| briar-15 | quality | quality | - |
| cairn-77 | infra | infra | - |
| canal-3 | contract | contract | - |
| cork-82 | application | application | - |
| cove-79 | api | api | - |
| dock-47 | pipeline | pipeline | - |
| dune-408 | gcp | gcp | - |
| elm-56 | application | application | - |
| hazel-21 | contract | contract | cause, abstention, remedy |
| jetty-58 | auth | auth | cause, abstention, remedy |
| larch-118 | pipeline | pipeline | - |
| lily-39 | auth | auth | - |
| oar-426 | quality | quality | - |
| pier-801 | pipeline | pipeline | - |
| plum-40 | quality | quality | - |
| quay-19 | api | api | - |
| reed-95 | pipeline | pipeline | - |
| stone-242 | api | api | - |
| teal-65 | api | api | - |
| thyme-10 | infra | infra | - |
| tide-13 | gcp | gcp | - |
| willow-44 | pipeline | pipeline | - |
