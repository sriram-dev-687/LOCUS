# Independent incident evaluation

qwen3:4b-instruct · 25 runs · 1 trials. Disabled integrations none.

Cause requires the expected terms in the verified explanation. Brier score measures attribution error. Empty expectations are excluded from that metric. Lower Brier is better.

| Variant | class | first | cause | edges | evidence | upstream | remedy | abstention | brier | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| base | 0.840 | 0.900 | 0.050 | 0.000 | 0.947 | 0.000 | 0.240 | 0.240 | 0.036 | 7.061 |

## Failures and unstable cases

- dock-47 · abstention, cause, edges, remedy, upstream
- larch-118 · abstention, cause, edges, evidence, first, remedy, upstream
- hazel-21 · edges, evidence, upstream
- canal-3 · abstention, cause, edges, evidence, remedy, upstream
- azur-6 · abstention, cause, edges, remedy, upstream
- basil-88 · abstention, cause, edges, remedy, upstream
- dune-408 · abstention, cause, edges, remedy, upstream
- tide-13 · abstention, cause, remedy
- lily-39 · abstention, cause, edges, remedy, upstream
- amber-209 · abstention, cause, remedy
- thyme-10 · abstention, cause, edges, remedy, upstream
- cairn-77 · abstention, cause, remedy
- quay-19 · abstention, cause, edges, remedy, upstream
- stone-242 · abstention, cause, remedy
- briar-15 · abstention, cause, edges, remedy, upstream
- oar-426 · abstention, cause, edges, first, remedy, upstream
- cork-82 · abstention, cause, remedy
- elm-56 · abstention, cause, remedy
- willow-44 · class, edges, upstream
- plum-40 · class
- pier-801 · class, edges, upstream
- reed-95 · edges, upstream
- cove-79 · abstention, cause, remedy
- jetty-58 · abstention, cause, class, remedy
