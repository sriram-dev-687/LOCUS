# Isolated incident regression

25 known synthetic cases across 9 families. One run per case, no response cache, no history reads, no human decisions or applied changes.
Model: `qwen3:4b-instruct` (`0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`).

Usage: 84,690 input tokens, 2,572 output tokens, 165 read calls and 123 recorded replies.

| Check | Matched / applicable |
| --- | ---: |
| Failure family | 25/25 |
| First affected component | 20/20 |
| Cause terms + family + component | 17/20 |
| Decision to attribute or abstain | 22/25 |
| Remedy type | 21/25 |

The [grader](../../blind_score.py) checks reference terms, not semantic correctness. Cause excludes expected abstentions. A matching remedy type does not validate the fix. These cases informed development and are not a held-out benchmark.

| Case | Expected | Reported | Unmatched checks |
| --- | --- | --- | --- |
| [amber-209](cases/amber-209.json) | auth | auth | - |
| [azur-6](cases/azur-6.json) | sql | sql | - |
| [basil-88](cases/basil-88.json) | sql | sql | cause, abstention, remedy |
| [briar-15](cases/briar-15.json) | quality | quality | - |
| [cairn-77](cases/cairn-77.json) | infra | infra | - |
| [canal-3](cases/canal-3.json) | contract | contract | - |
| [cork-82](cases/cork-82.json) | application | application | - |
| [cove-79](cases/cove-79.json) | api | api | - |
| [dock-47](cases/dock-47.json) | pipeline | pipeline | - |
| [dune-408](cases/dune-408.json) | gcp | gcp | - |
| [elm-56](cases/elm-56.json) | application | application | - |
| [hazel-21](cases/hazel-21.json) | contract | contract | cause, abstention, remedy |
| [jetty-58](cases/jetty-58.json) | auth | auth | cause, abstention, remedy |
| [larch-118](cases/larch-118.json) | pipeline | pipeline | - |
| [lily-39](cases/lily-39.json) | auth | auth | - |
| [oar-426](cases/oar-426.json) | quality | quality | - |
| [pier-801](cases/pier-801.json) | pipeline | pipeline | - |
| [plum-40](cases/plum-40.json) | quality | quality | - |
| [quay-19](cases/quay-19.json) | api | api | remedy |
| [reed-95](cases/reed-95.json) | pipeline | pipeline | - |
| [stone-242](cases/stone-242.json) | api | api | - |
| [teal-65](cases/teal-65.json) | api | api | - |
| [thyme-10](cases/thyme-10.json) | infra | infra | - |
| [tide-13](cases/tide-13.json) | gcp | gcp | - |
| [willow-44](cases/willow-44.json) | pipeline | pipeline | - |

## Approval audit

25 matching approval exports, with linked observations and pending human review. 15 conditional proposals, 3 monitoring plans, 7 evidence requests.

The audit checks that the saved handoff matches the investigation and that a cited model review matches its trace and recorded response. It does not execute a change, measure recovery or certify that a recommendation is correct.
