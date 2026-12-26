# LOCUS design

## Execution boundary

A LangGraph StateGraph carries validated State between five nodes. A Session owns one gateway, budget and ledger. A per-ID file lock serializes generation and decisions. Every external investigation read dispatches through an exact allowlist derived from the Tool type. Arguments are checked against the connector method. Rejected calls persist a category, UTC time and reason without arguments. An investigation has no execution node, shell interface, SQL execution or action API. Repository and configuration snapshots are text only.

Trusted local application configuration, mappings and YAML playbooks define the control plane. An operator should review them before installation. Compose runs a non-root process with a read-only root, drops capabilities and mounts the bundles and playbooks read-only. Only output storage is writable. Keep that directory trusted. The UI is for one local engineer.

## Investigation

1. Observe and detect. Group alerts connected to the first alert, deduplicate by component, category and state, and drop unrelated noise. Build a directed graph from upstream edges and SQLGlot table references. Among observed anomalies prefer nodes with no anomalous ancestors. Break ties and cycles by earliest timestamp. Explicit healthy or false signals without corroborating failure yield an informational assessment. Compute severity using SLA, dashboard exposure and spread.
2. Investigate. Match normalized structured symptoms against YAML signals. A model selects among matching classes and proposes hypotheses and predictions within a fixed set of checks. The generic strategy covers recent change, upstream data, capacity, dependency and code. Compare paired run fields, derive Drain3 log templates, find changes after the last success within 24 hours before failure, and retrieve abstract signatures. No historical incident counts as proof.
3. Diagnose. Prediction results are true, false or unknown. A failed prediction rejects the hypothesis. A confirmed one outranks incomplete explanations. The model drafts a causal account and a separate critic attempts to refute it. The verifier requires cited IDs, exact quotations and matching content hashes. Missing evidence triggers bounded retries, including a wider search across repository commits. Exhaustion results in an explicit gap list and owner checks.
4. Recommend. Compose an inert plan from supported changes, typed differences, observed failure mechanisms and trusted playbooks. Include prerequisites, scope, risks, measurable acceptance criteria, stop conditions and recovery. Check the target against cited structured records. A second role on the same model reviews the proposal and can challenge it or withhold it. No independent model or stochastic consensus is claimed.
5. Package. Validate the schema, references and plan digest, then render the pending package, standalone approval, masked trace and replies. Approval or rejection is written separately under the report lock. It never leads to a remediation node.

## From evidence to a decision

Recovery is scoped to a logical work item: a successful sibling partition does not resolve its neighbour. Static analysis can link a failed run to one timestamped query and input field inventory. It checks the parsed SQL aggregate aliases against observed counts and NULL output, without executing SQL. Ambiguous joins, grouping, competing failures or missing fields in the evidence constrain that conclusion.

For incomplete snapshots, the ledger must reconcile source, fetch, exclusion and destination sets. A cursor explanation must reproduce every observed page. The proposed two-key traversal is evaluated against the same frozen keys; its result is conditional on stable ordering and says nothing about concurrent writes or a production deployment.

The decision sheet separates confirmed impact from potential exposure and unknowns. A correct diagnosis does not imply a safe change. An unsupported target, unavailable review or material gap withholds the proposal. The application distinguishes approval of a change proposal from acceptance of monitoring or an evidence request. Every plan reports its validation as not performed.

An engineer can explicitly request a deeper investigation. A mounted bundle is re-read in a private staging directory; the old revision is archived before publishing the new one. Temporary uploads are not retained: a linked follow-up needs a complete new bundle and a matching parent decision. Reviewer labels are self-reported. Digests detect accidental changes, not an attacker replacing the entire trusted report store.

## Confidence and trust

The heuristic starts at 0.12. Each of up to three different supporting source types adds 0.15. Each of up to three confirmed predictions adds 0.14. Critic survival adds 0.14. Competing confirmed explanations subtract 0.20 each. Verification failure zeroes the score. Gaps or disagreement cap it at 0.35. Bands start at 0.50 and 0.80. This measures rule support, not a validated probability of causation.

The ledger masks structured credential fields, common PII patterns, private keys and high-entropy strings before hashing or exposing excerpts. Suspected instruction-bearing records remain visible as masked, flagged evidence and are excluded from normal analysis. Model roles receive delimited JSON. Planning excludes free-form excerpts. The model cannot dispatch tools. A deterministic plan controls check arguments. Masking and injection heuristics can miss novel encodings, and exact quotes cannot establish semantic entailment. Use pre-sanitized data and human review.

Budgets are cooperative. The session checks elapsed time and call counts between operations, reserves token space before model requests and caps HTTP timeouts. An already-running read, parse or serialization can overrun the deadline. A primary alert read and final packaging are necessary to report an exhausted investigation. Local input files should be sized for memory.

## Scope

Local files and Ollama are the defaults. Operator-selected profiles add bounded Airflow, BigQuery metadata, Git, metrics, Kubernetes and lineage reads. Cloud Logging has a separate adapter. Incomplete reads become evidence gaps. Optional hosted models receive masked context under the same decision schema; a configuration fingerprint is not a weights hash.

Authenticated MCP and telemetry listeners are separate from the trusted local desk. Slack actions require a signed, authorized reviewer and the current revision. Teams links to the desk. Agents can retrieve approved proposals, never execute them. Validate permissions, data residency and transport controls per deployment. Confidence is not calibrated for production.
