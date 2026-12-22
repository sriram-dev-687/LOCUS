"""Bounded archive and explicitly configured read-only export transports."""

import io
import os
import re
import stat
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile

from core.security import mask

from .discovery import FORMATS

MAX_BYTES = 10 * 1024 * 1024


def valid_path(name):
    parts = name.split("/")
    if len(parts) > 8 or any(
        not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_ .-]*", part)
        or part.endswith((".", " "))
        or PureWindowsPath(part).is_reserved()
        or mask(part)[1]
        for part in parts
    ):
        return False
    ext = Path(name).suffix.lower()
    return ext in FORMATS or (
        parts[0] == "repo" and ext in {".py", ".sql", ".java", ".diff", ".patch"}
    )


def unpack_zip(data):
    """Read regular UTF-8 members only, with no archive-provided filesystem operations."""
    entries = {}
    seen = set()
    remaining = MAX_BYTES
    if len(data) > MAX_BYTES:
        raise ValueError("Archive exceeds upload limit")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > 128:
                raise ValueError("Archive entry limit exceeded")
            for item in archive.infolist():
                if item.is_dir():
                    continue
                name = item.filename
                if (
                    item.flag_bits & 1
                    or not valid_path(name)
                    or name.casefold() in seen
                    or stat.S_IFMT(item.external_attr >> 16) not in {0, stat.S_IFREG}
                    or len(entries) >= 64
                    or item.file_size > remaining
                ):
                    raise ValueError("Unsupported archive member or size")
                with archive.open(item) as f:
                    raw = f.read(remaining + 1)
                if len(raw) > remaining or b"\x00" in raw:
                    raise ValueError("Invalid archive member")
                remaining -= len(raw)
                seen.add(name.casefold())
                entries[name] = raw.decode("utf-8-sig")
    except (BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError("Invalid archive") from exc
    if not entries:
        raise ValueError("Empty archive")
    return entries


def fetch_snapshot(case_id):
    """Read an organizer tool response from a trusted local export directory."""
    base = os.getenv("LOCUS_TOOL_EXPORTS")
    if not base or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", case_id):
        raise ValueError("Configure local organizer exports")
    root = Path(base).resolve(strict=True)
    file = root / (case_id + ".json")
    if (
        file.resolve() != file
        or file.stat().st_nlink != 1
        or file.stat().st_size > MAX_BYTES
    ):
        raise ValueError("Invalid tool response")
    import json

    from .discovery import SOURCES

    body = json.loads(file.read_text(encoding="utf-8-sig"))
    if not isinstance(body, dict) or not body or set(body) - SOURCES.keys():
        raise ValueError("Unexpected tool response")
    return {
        tags.split()[0] + ".json": json.dumps(body[tool])
        for tool, tags in SOURCES.items()
        if tool in body
    }


def stage(folder, entries):
    folder.mkdir()
    for name, body in entries.items():
        if not valid_path(name):
            raise ValueError("Invalid staged path")
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("x", encoding="utf8", newline="") as f:
            f.write(body)
