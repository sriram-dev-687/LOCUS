"""Local stdio or authenticated HTTP with a fixed read-only surface."""

import os
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP

from core.graph import ROOT, run
from core.models import Package
from core.security import mask

from .access import Access


def server(inputs=None, output=None):
    from ui.app import check_id

    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    if not config["integrations"]["mcp"]:
        raise RuntimeError("MCP disabled")
    src = Path(inputs or os.getenv("INCIDENT_ROOT", ROOT / "incidents")).resolve()
    out = Path(output or ROOT / "out").resolve()
    app = FastMCP("locus", stateless_http=True)

    def folder(root, name):
        check_id(name)
        path = root / name
        if mask(name)[1] or path.resolve() != path or not path.is_dir():
            raise ValueError("Invalid incident")
        return path

    def package(name):
        file = folder(out, name) / "package.json"
        if file.resolve() != file or file.stat().st_nlink != 1:
            raise ValueError("Invalid report")
        return Package.model_validate_json(file.read_bytes())

    @app.tool()
    def investigate(incident_id: str) -> dict:
        """Analyze one mounted incident. Existing reports are protected."""
        return run(folder(src, incident_id), out, create_only=True).model_dump(
            mode="json"
        )

    @app.tool()
    def get_package(incident_id: str) -> dict:
        """Read a validated report without changing its decision."""
        return package(incident_id).model_dump(mode="json")

    @app.tool()
    def get_evidence(incident_id: str, evidence_id: str) -> dict:
        """Retrieve one masked record from the selected report."""
        for row in package(incident_id).evidence:
            if row.id == evidence_id:
                return row.model_dump(mode="json")
        raise ValueError("Unknown evidence")

    return app


def http_app(transport):
    mcp = server()
    app = mcp.streamable_http_app() if transport == "streamable-http" else mcp.sse_app()
    return Access(app, "mcp")


if __name__ == "__main__":
    server().run(transport="stdio")
