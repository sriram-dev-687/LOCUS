"""BigQuery point lookups. Never submit a query or read table data."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import model_validator

from .remote import Name, Source, segment


class BigQueryMetadata(Source):
    kind: Literal["bigquery"]
    project: Name
    location: Name
    job: Name | None = None
    dataset: Name | None = None
    table: Name | None = None

    @property
    def url(self):
        return "https://bigquery.googleapis.com/bigquery/v2"

    @model_validator(mode="after")
    def scope(self):
        if bool(self.dataset) != bool(self.table) or not (self.job or self.table):
            raise ValueError("Specify job or dataset and table")
        return self

    def headers(self):
        import google.auth
        from google.auth.transport.requests import Request

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform.read-only"]
        )
        headers = {}
        credentials.before_request(Request(), "GET", self.url, headers)
        return headers

    def read(self, reader):
        base = f"/projects/{segment(self.project)}"
        if self.job:
            job = reader.get(
                f"{base}/jobs/{segment(self.job)}",
                params={
                    "location": self.location,
                    "fields": "jobReference,status,statistics(startTime,endTime,creationTime)",
                },
            )
            ref = job["jobReference"]
            if (
                ref["jobId"] != self.job
                or ref["projectId"] != self.project
                or ref["location"].lower() != self.location.lower()
            ):
                raise ValueError("Mismatched job")
            stats = job["statistics"]
            status = job["status"]
            error = status.get("errorResult")
            stamp = (
                stats.get("endTime") or stats.get("startTime") or stats["creationTime"]
            )
            row = {
                "component": self.component,
                "run_id": self.job,
                "timestamp": datetime.fromtimestamp(int(stamp) / 1000, UTC).isoformat(),
                "config": {"location": ref["location"]},
            }
            yield (
                "get_run_history",
                {
                    **row,
                    "status": "failed"
                    if error
                    else "success"
                    if status["state"] == "DONE"
                    else status["state"],
                },
            )
            if error:
                yield (
                    "read_logs",
                    {
                        **row,
                        "status": "error",
                        "message": error["message"],
                        "reason": error.get("reason"),
                    },
                )
        if self.table:
            table = reader.get(
                f"{base}/datasets/{segment(self.dataset)}/tables/{segment(self.table)}",
                params={
                    "fields": "tableReference,location,lastModifiedTime,schema(fields(name,type,mode))"
                },
            )
            if table["tableReference"] != {
                "projectId": self.project,
                "datasetId": self.dataset,
                "tableId": self.table,
            }:
                raise ValueError("Mismatched table")
            yield (
                "read_logs",
                {
                    "component": self.component,
                    "table": self.table,
                    "dataset": self.dataset,
                    "location": table.get("location"),
                    "last_modified": table.get("lastModifiedTime"),
                    "schema": {f["name"]: f["type"] for f in table["schema"]["fields"]},
                },
            )
