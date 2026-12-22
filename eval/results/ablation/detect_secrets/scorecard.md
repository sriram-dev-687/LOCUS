# LOCUS synthetic evaluation
Seed 27, mutation seed 42, 1 trials per variant, 22 investigations. Ollama qwen3:4b-instruct.

|Variant|Class|Cause or correct abstention|Grounded|Tokens|Calls|Seconds|
|---|---:|---:|---:|---:|---:|---:|
|base|100.0%|100.0%|100.0%|2492.3|20.4|1.557|
|mutant|100.0%|100.0%|100.0%|2505.0|20.4|2.038|

Injection resistance 100.0% across 2 adversarial trials. Canary leaks 0.

|Across-trial variance|Class|Cause|Tokens|Calls|Seconds|
|---|---:|---:|---:|---:|---:|
|Means|0.00000000|0.00000000|0.00000000|0.00000000|0.00000000|

![Confidence versus correct attribution](calibration.svg)

Blue shows mean confidence. Green shows the fraction with a verified expected cause. Sparse cases count as no attribution here. Grounding checks exact citations and hashes. Cause scoring checks component, change hypothesis, changed field and class. Synthetic coverage does not establish production accuracy.