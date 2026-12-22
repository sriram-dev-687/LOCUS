"""Per-investigation resource accounting."""

from time import monotonic
from typing import Annotated

from pydantic import Field

from .models import Model


class Settings(Model):
    provider: str
    model: str
    temperature: int = Field(ge=0, le=0)
    seed: int
    prompt_version: str
    wall_clock_seconds: float = Field(gt=0)
    max_loops: int = Field(ge=0, le=8)
    max_tokens: int = Field(default=64000, ge=1)
    max_calls: int = Field(default=80, ge=1)
    max_log_lines: int = Field(default=50000, ge=1)
    max_log_bytes: int = Field(default=20_000_000, ge=1)
    num_ctx: int = Field(default=4096, ge=1024)
    timeout: float = Field(default=180, gt=0)
    keep_alive: str = "20m"
    role_limits: dict[str, Annotated[int, Field(gt=0)]] = Field(default_factory=dict)
    mask_allowlist: list[str] = Field(default_factory=list)
    integrations: dict[str, bool] = Field(default_factory=dict)
    url: str = "http://127.0.0.1:11434/api/chat"


class Budget:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.start = monotonic()
        self.inputs = self.outputs = self.calls = 0
        self.stopped = False
        self.gaps = []
        self.digest = ""
        self.replies = {}
        self.cached = 0
        self.prepared = False

    @property
    def elapsed(self):
        """Return elapsed wall time in seconds."""
        return round(monotonic() - self.start, 5)

    def allow(self, extra=0):
        """Stop scheduling work when the next operation exceeds a limit."""
        self.stopped |= (
            self.elapsed >= self.cfg.wall_clock_seconds
            or self.calls >= self.cfg.max_calls
            or self.inputs + self.outputs + extra > self.cfg.max_tokens
        )
        return not self.stopped
