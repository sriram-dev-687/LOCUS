"""Extension point with no live credentials or write capabilities."""

from .base import Connector


class BigQueryMetadata(Connector):
    """Abstract stub. Implement the Connector read contract before enabling."""
