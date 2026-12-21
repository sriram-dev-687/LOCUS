"""Extension point with no live credentials or write capabilities."""

from .base import Connector


class GitRepository(Connector):
    """Abstract stub. Implement the Connector read contract before enabling."""
