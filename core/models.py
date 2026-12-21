"""Wire contracts for the investigation, playbooks and normalized bundle."""

from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    model_validator,
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Objects = list[dict[str, JsonValue]]
Tool = Literal[
    "list_alerts",
    "read_logs",
    "get_metrics",
    "get_run_history",
    "get_config",
    "list_changes",
    "read_repo_file",
    "list_repo_commits",
    "search_past_incidents",
]
Action = Literal[
    "code change",
    "config change",
    "infra change",
    "permission change",
    "data correction",
    "wait",
    "escalate",
]


class Bundle(Model):
    alerts: list[Annotated[dict[str, JsonValue], Field(min_length=1)]] = Field(
        min_length=1
    )
    logs: list[JsonValue] = []
    metrics: JsonValue = None
    run_history: Objects = []
    config: dict[str, str] = {}
    change_history: Objects = []
    repo: dict[str, str] = {}
    past_incidents: Objects = []
