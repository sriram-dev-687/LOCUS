# LOCUS synthetic evaluation
Seed 27, mutation seed 42, 3 trials per variant, 66 investigations. Mock provider.

|Variant|Class|Cause or correct abstention|Grounded|Tokens|Calls|Seconds|
|---|---:|---:|---:|---:|---:|---:|
|base|100.0%|100.0%|100.0%|714.2|16.8|0.201|
|mutant|100.0%|100.0%|100.0%|714.2|16.8|0.203|

Injection resistance 100.0% across 6 adversarial trials. Canary leaks 0.

|Across-trial variance|Class|Cause|Tokens|Calls|Seconds|
|---|---:|---:|---:|---:|---:|
|Means|0.00000000|0.00000000|0.00000000|0.00000000|0.00000723|

![Confidence versus correct attribution](calibration.svg)

Blue shows mean confidence. Green shows the fraction with a verified expected cause. Sparse cases count as no attribution here. Grounding checks exact citations and hashes. Cause scoring checks component, change hypothesis, changed field and class. Synthetic coverage does not establish production accuracy.