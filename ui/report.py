"""Autoescaped self-contained approval report."""

from hashlib import sha256
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from core.models import Package


def render(path: Path) -> str:
    """Read only the serialized package for all report content."""
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
    )
    p = Package.model_validate_json(path.read_bytes())
    return env.get_template("report.html").render(
        p=p, revision=sha256(p.model_dump_json().encode()).hexdigest()
    )
