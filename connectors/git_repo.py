"""Review one operator-selected commit without cloning or evaluating repository code."""

from typing import Literal

from pydantic import Field

from .remote import Service, segment


class GitRepository(Service):
    kind: Literal["github", "gitlab"]
    repository: str = Field(pattern=r"^[\w-][\w.-]*(/[\w-][\w.-]*)+$", max_length=255)
    revision: str = Field(pattern=r"^[a-fA-F0-9]{7,64}$")
    path: str | None = Field(default=None, min_length=1, max_length=512)

    def read(self, reader):
        if self.kind == "github":
            info = reader.get(
                f"/repos/{self.repository}/commits/{self.revision}",
                params={"per_page": 100},
            )
            stamp = info["commit"]["committer"]["date"]
            sha = info["sha"]
            message = info["commit"]["message"]
            changes = info["files"]
        else:
            base = f"/api/v4/projects/{segment(self.repository)}/repository/commits/{self.revision}"
            info = reader.get(base)
            sha = info["id"]
            stamp = info["committed_date"]
            message = info["message"]
            changes = reader.get(base + "/diff", params={"per_page": 100})
        if not sha.lower().startswith(self.revision.lower()) or len(changes) >= 100:
            raise ValueError("Ambiguous commit or large diff")
        for change in changes:
            target = change["filename" if self.kind == "github" else "new_path"]
            if self.path and target != self.path:
                continue
            patch = change.get("patch" if self.kind == "github" else "diff")
            if not patch or change.get("collapsed") or change.get("too_large"):
                raise ValueError("Incomplete diff")
            yield (
                "list_repo_commits",
                {
                    "timestamp": stamp,
                    "component": self.component,
                    "sha": sha,
                    "message": message,
                    "target": target,
                    "kind": "release",
                    "diff": patch,
                },
            )
