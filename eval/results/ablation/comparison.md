# Single integration ablations

One pass per original and mutated input. Cache hits replay validated Ollama replies. MCP changes external access only. These datasets do not exercise every feature. The absolute values below can be compared with the first row.

|Disabled|Seeded class|Seeded cause|Leaks|Blind class|Blind cause|Edge recall|Evidence|Upstream|Remedy|Brier|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|none|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.360|0.037|
|sqlglot|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.360|0.037|
|contracts|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.360|0.037|
|presidio|1.000|1.000|0|0.800|0.250|0.583|0.960|0.883|0.360|0.037|
|detect_secrets|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.360|0.037|
|openlineage|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.360|0.037|
|code_index|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.400|0.060|
|mcp|1.000|1.000|0|0.800|0.250|0.550|0.960|0.817|0.360|0.037|
