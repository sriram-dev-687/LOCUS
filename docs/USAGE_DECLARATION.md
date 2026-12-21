# Usage declaration

This repository was developed with AI coding assistance from OpenAI Codex, including implementation, synthetic fixtures, tests and documentation. The task brief and local HACKATHON_STRATEGY.md informed the design. No organizer-provided private production dataset or endpoint contract was available in this workspace.

Python dependencies are listed in pyproject.toml and resolved in uv.lock. The runtime uses LangGraph for orchestration, Pydantic and JSON Schema for contracts, PyYAML for playbooks, NetworkX and SQLGlot for lineage, Drain3 for log mining, FastAPI and Jinja for the local interface, and HTTPX for optional inference. Pytest and Ruff support local verification. Docker Compose packages the demo.

Sample alerts, changes, logs, test credentials and evaluation labels are synthetic. The checked-in scorecard uses the deterministic mock. Its results are limited to these generated cases. Hosted inference is optional and can transmit masked content to the selected endpoint. Human decisions are local records only. No automatic remediation or merging of proposed playbooks occurs.

