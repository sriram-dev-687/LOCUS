"""Offline and live approval sheets use the same autoescaped template."""

from .report import TEMPLATES


def render_approval(approval: dict) -> str:
    return TEMPLATES.get_template("approval.html").render(a=approval)
