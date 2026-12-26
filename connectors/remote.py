"""Operator-only, bounded GET transport. Never load connection settings from evidence."""

import json
import os
from time import monotonic
from typing import Annotated
from urllib.parse import quote, urlsplit

import httpx
from pydantic import Field, field_validator

from core.models import Model

Name = Annotated[
    str, Field(min_length=1, max_length=255, pattern=r"^[\w][\w .:@+=-]*$")
]


def segment(value):
    if not value or value in {".", ".."}:
        raise ValueError("Expected a resource identifier")
    return quote(value, safe="")


def endpoint(url):
    parsed = urlsplit(url)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.query
        or "\\" in url
        or any(c.isspace() for c in url)
        or parsed.scheme != "https"
        and not (
            parsed.scheme == "http"
            and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        )
    ):
        raise ValueError("Expected HTTPS or loopback HTTP without credentials")
    return url.rstrip("/")


class Source(Model):
    component: Name


class Service(Source):
    url: str
    token_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{0,95}$")

    _check_url = field_validator("url")(endpoint)

    def headers(self):
        if not self.token_env:
            return {}
        token = os.environ[self.token_env]
        if not token:
            raise ValueError("Missing read credential")
        return {"Authorization": "Bearer " + token}


class Reader:
    def __init__(self, client, deadline):
        self.client = client
        self.deadline = deadline
        self.remaining = 4 * 1024 * 1024
        self.calls = 0

    def get(self, path, *, text=False, params=None):
        self.calls += 1
        left = self.deadline - monotonic()
        if (
            left <= 0
            or self.calls > 5
            or not path.startswith("/")
            or path.startswith("//")
        ):
            raise ValueError("Read limit exceeded")
        with self.client.stream(
            "GET", path, params=params, timeout=min(10, left)
        ) as response:
            if (
                response.status_code != 200
                or 'rel="next"' in response.headers.get("link", "")
                or response.headers.get("x-next-page")
            ):
                raise ValueError("Incomplete response")
            body = bytearray()
            for chunk in response.iter_bytes(65536):
                self.remaining -= len(chunk)
                if self.remaining < 0 or monotonic() > self.deadline:
                    raise ValueError("Read limit exceeded")
                body.extend(chunk)
        return body.decode("utf8") if text else json.loads(body)


def snapshot(source, deadline):
    if monotonic() >= deadline:
        raise ValueError("Snapshot deadline reached")
    with httpx.Client(
        base_url=source.url,
        headers=source.headers(),
        trust_env=False,
        follow_redirects=False,
    ) as client:
        reader = Reader(client, deadline)
        rows = []
        for role, row in source.read(reader):
            if len(rows) >= 2000:
                raise ValueError("Too many records")
            rows.append((role, row))
        if not rows:
            raise ValueError("Empty snapshot")
        return rows, reader.calls
