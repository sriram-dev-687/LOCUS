"""Per-investigation resource accounting."""

from time import monotonic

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
    url: str = "https://api.openai.com/v1/chat/completions"
    hosted_model: str = "gpt-4.1-mini-2025-04-14"


class Budget:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.start = monotonic()
        self.inputs = self.outputs = self.calls = 0
        self.stopped = False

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
