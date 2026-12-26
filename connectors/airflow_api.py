"""Airflow stable REST API: one DAG, run, task and log attempt."""

import json
from typing import Literal

from pydantic import Field

from .remote import Name, Service, segment


class AirflowAPI(Service):
    kind: Literal["airflow"]
    dag: Name
    run: Name
    task: Name
    attempt: int = Field(default=1, ge=1, le=1000)
    api: Literal["v1", "v2"] = "v1"

    def read(self, reader):
        base = f"/api/{self.api}/dags/{segment(self.dag)}"
        dag = reader.get(base)
        task = f"{base}/dagRuns/{segment(self.run)}/taskInstances/{segment(self.task)}"
        state = reader.get(task)
        if (
            dag["dag_id"] != self.dag
            or state["task_id"] != self.task
            or state["dag_run_id"] != self.run
        ):
            raise ValueError("Mismatched task")
        common = {
            "component": self.component,
            "run_id": self.run,
            "dag_id": self.dag,
            "task_id": self.task,
        }
        yield (
            "get_run_history",
            {
                **common,
                "timestamp": state.get("end_date") or state.get("start_date"),
                "status": state["state"],
                "config": {"is_paused": dag["is_paused"]},
            },
        )
        log = reader.get(
            f"{task}/logs/{self.attempt}", params={"full_content": "true"}, text=True
        )
        if log.lstrip().startswith("{"):
            try:
                obj = json.loads(log)
            except ValueError:
                obj = {}
            if obj.get("continuation_token"):
                raise ValueError("Incomplete task log")
            if "content" in obj:
                log = (
                    obj["content"]
                    if isinstance(obj["content"], str)
                    else json.dumps(obj["content"])
                )
        for line in log.splitlines():
            if line.strip():
                yield "read_logs", {**common, "message": line}
