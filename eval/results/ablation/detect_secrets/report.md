# Independent incident evaluation

qwen3:4b-instruct · 50 runs · 1 trials. Disabled integrations detect_secrets.

Cause requires the expected terms in the verified explanation. Brier score measures attribution error. Empty expectations are excluded from that metric. Lower Brier is better.

| Variant | class | first | cause | edges | evidence | upstream | remedy | abstention | brier | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| base | 0.800 | 0.850 | 0.250 | 0.550 | 0.960 | 0.817 | 0.360 | 0.400 | 0.037 | 2.144 |
| mutant | 0.800 | 0.850 | 0.250 | 0.550 | 0.960 | 0.817 | 0.360 | 0.400 | 0.037 | 2.579 |

## Failures and unstable cases

- larch-118 · abstention, cause, edges, evidence, first, remedy
- canal-3 · abstention, cause, evidence, remedy
- azur-6 · abstention, cause, edges, remedy, upstream
- basil-88 · abstention, cause, edges, first, remedy, upstream
- dune-408 · remedy
- tide-13 · abstention, cause, remedy
- lily-39 · edges
- amber-209 · abstention, cause, remedy
- cairn-77 · abstention, cause, remedy
- quay-19 · abstention, cause, class, remedy
- stone-242 · abstention, cause, remedy
- briar-15 · abstention, cause, remedy
- oar-426 · abstention, cause, edges, first, remedy, upstream
- cork-82 · abstention, cause, remedy
- elm-56 · abstention, cause, remedy
- willow-44 · class, edges
- plum-40 · class
- pier-801 · class, edges
- reed-95 · edges, upstream
- cove-79 · abstention, cause, remedy
- jetty-58 · abstention, cause, class, remedy
