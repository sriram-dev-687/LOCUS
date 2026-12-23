"""Streaming real-world log parsing, normalization and multi-line trace grouping."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

DEFAULT_MAX_LOG_LINES = 50_000
DEFAULT_MAX_LOG_BYTES = 20_000_000
DEFAULT_MAX_TRACE_LINES = 500

LEVEL_MAP = {
    "warn": "warning",
    "warning": "warning",
    "err": "error",
    "error": "error",
    "crit": "critical",
    "critical": "critical",
    "fatal": "critical",
    "alert": "critical",
    "emerg": "critical",
    "emergency": "critical",
    "info": "info",
    "notice": "info",
    "debug": "debug",
    "trace": "debug",
    "default": "info",
}

_AIRFLOW_RE = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}(?:,\s+|\s+|T)\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)"
    r"(?:\s*(?P<tz>Z|UTC|GMT|[+-]\d{2}:?\d{2}))?\]\s*"
    r"(?:\{(?P<src>[^}:]+)(?::(?P<srcline>\d+))?\}\s*)?"
    r"(?P<level>[A-Z]+)\s*-\s?(?P<msg>.*)$"
)
_SYSLOG_RFC5424_RE = re.compile(
    r"^<\d{1,3}>\d+\s+"
    r"(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2}))\s+"
    r"(?P<host>\S+)\s+(?P<comp>\S+?)(?:\[\d+\])?\s+\S+\s+\S+\s+(?:-\s+|\[\S.*?\]\s+)?(?P<msg>.*)$"
)
_SYSLOG_BSD_RE = re.compile(
    r"^(?P<ts>[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+"
    r"(?P<host>\S+)\s+(?P<comp>[\w./-]+)(?:\[\d+\])?:\s*(?P<msg>.*)$"
)
_SPARK_RE = re.compile(
    r"^(?P<ts>\d{2,4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+"
    r"(?P<level>TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL)\s+"
    r"(?P<comp>[\w.$<>/-]+):\s*(?P<msg>.*)$"
)
_ISO_PREFIX_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[.,]\d{1,9})?(?:Z|[+-]\d{2}:?\d{2}))"
    r"\s*(?:\|?\s*(?P<level>TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL)\b)?"
    r"\s*(?:[-|:]\s*)?"
    r"(?:\[(?P<bcomp>[\w.$:/-]+)\]\s*)?"
    r"(?P<msg>.*)$"
)
_DT_PREFIX_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[.,]\d{1,9})?)"
    r"(?:\s*(?P<tz>Z|UTC|GMT|[+-]\d{2}:?\d{2}))?"
    r"\s*(?:-\s*(?P<pcomp>[\w.$:/-]+)\s*-\s*(?P<plevel>TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL)\s*-\s*"
    r"|(?:(?P<level>TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL)\b)\s*(?:[-:]\s*)?(?:\[(?P<bcomp>[\w.$:/-]+)\]\s*|(?:(?P<ccomp>[\w.$<>/-]+):\s*))?)?"
    r"(?P<msg>.*)$"
)
_PY_SHORT_RE = re.compile(
    r"^(?P<level>TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL):(?P<comp>[\w.$<>/-]*):(?P<msg>.*)$"
)

_PY_TRACE_START_RE = re.compile(r"^Traceback \(most recent call last\):\s*$")
_PY_FRAME_RE = re.compile(
    r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<func>\S+)\s*$'
)
_PY_CHAIN_RE = re.compile(
    r"^(?:During handling of the above exception, another exception occurred:|"
    r"The above exception was the direct cause of the following exception:)\s*$"
)
_PY_EXC_LINE_RE = re.compile(
    r"^(?P<exc>[A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt|Failure|Fault|Timeout|Violation|StopIteration|SystemExit|KeyboardInterrupt))"
    r"(?::\s*(?P<msg>.*))?$"
)
_JAVA_EXC_HEADER_RE = re.compile(
    r"^(?:Exception in thread \"[^\"]+\"\s+)?"
    r"(?P<exc>(?:[a-z_][\w]*\.)+[A-Z][\w$]*(?:Error|Exception|Throwable)|"
    r"[A-Z][\w$]*(?:Error|Exception|Throwable))"
    r"(?::\s*(?P<msg>.*))?$"
)
_JAVA_AT_RE = re.compile(
    r"^\s+at\s+(?:[\w.@-]+/)?(?P<qual>[\w.$<>-]+)\.(?P<func>[\w$<>-]+)\((?P<loc>[^()]+)\)\s*$"
)
_JAVA_CAUSED_BY_RE = re.compile(r"^Caused by:\s+(?P<exc>[\w.$]+)(?::\s*(?P<msg>.*))?$")
_JAVA_MORE_RE = re.compile(r"^\s+\.\.\.\s+\d+\s+more\s*$")
_INLINE_RUN_ID_RE = re.compile(r"\brun_id=([\w.:-]+)")
_INLINE_COMP_RE = re.compile(r"\b(?:component|service|dag_id|task_id|job)=([\w.:/-]+)")
_INLINE_LEVEL_RE = re.compile(r"\b(?:level|severity)=([A-Za-z]+)")

_GCP_LABEL_KEYS = (
    "task_id",
    "job_id",
    "service_name",
    "function_name",
    "workflow_id",
    "dag_id",
    "table_id",
    "dataset_id",
    "pod_name",
    "container_name",
    "cluster_name",
)


def _norm_level(value: str | None) -> str | None:
    if not value:
        return None
    return LEVEL_MAP.get(value.strip().lower(), value.strip().lower())


def _parse_aware_iso(
    raw_ts: str, tz: str | None = None
) -> tuple[str | None, str | None]:
    """Return (utc_iso, raw_timestamp_if_naive). Never invent missing timezone offsets."""
    candidate = re.sub(r",\s+", "T", raw_ts.strip()).replace(",", ".")
    if "/" in candidate:
        return None, raw_ts.strip()
    if " " in candidate and "T" not in candidate:
        candidate = candidate.replace(" ", "T", 1)
    tz_clean = (tz or "").strip().upper()
    if tz_clean in {"Z", "UTC", "GMT"}:
        candidate = candidate + "+00:00"
    elif re.fullmatch(r"[+-]\d{4}", tz_clean):
        candidate = candidate + tz_clean[:3] + ":" + tz_clean[3:]
    elif re.fullmatch(r"[+-]\d{2}:\d{2}", tz_clean):
        candidate = candidate + tz_clean
    elif candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    elif re.search(r"[+-]\d{4}$", candidate):
        candidate = candidate[:-5] + candidate[-5:-2] + ":" + candidate[-2:]
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        return None, raw_ts.strip()
    if dt.tzinfo is None:
        return None, raw_ts.strip()
    return dt.astimezone(UTC).isoformat(), None


def parse_line(line: str) -> dict:
    """Extract timestamp, level, component and message from one raw log line."""
    text = line.rstrip("\r\n")
    out: dict = {
        "timestamp": None,
        "component": None,
        "level": None,
        "message": text,
    }
    raw_ts: str | None = None

    m = _AIRFLOW_RE.match(text)
    if m:
        ts, raw_ts = _parse_aware_iso(m.group("ts"), m.group("tz"))
        out["timestamp"] = ts
        out["level"] = _norm_level(m.group("level"))
        src = m.group("src")
        out["component"] = src.strip() if src else None
        out["message"] = m.group("msg")
    elif (m := _SYSLOG_RFC5424_RE.match(text)) is not None:
        ts, raw_ts = _parse_aware_iso(m.group("ts"))
        out["timestamp"] = ts
        out["component"] = m.group("comp")
        out["message"] = m.group("msg")
    elif (m := _SYSLOG_BSD_RE.match(text)) is not None:
        raw_ts = m.group("ts")
        out["component"] = m.group("comp")
        out["message"] = m.group("msg")
    elif (m := _SPARK_RE.match(text)) is not None:
        raw_ts = m.group("ts")
        out["level"] = _norm_level(m.group("level"))
        out["component"] = m.group("comp")
        out["message"] = m.group("msg")
    elif (m := _ISO_PREFIX_RE.match(text)) is not None:
        ts, raw_ts = _parse_aware_iso(m.group("ts"))
        out["timestamp"] = ts
        out["level"] = _norm_level(m.group("level"))
        out["component"] = m.group("bcomp")
        out["message"] = m.group("msg")
    elif (m := _DT_PREFIX_RE.match(text)) is not None:
        ts, raw_ts = _parse_aware_iso(m.group("ts"), m.group("tz"))
        out["timestamp"] = ts
        out["level"] = _norm_level(m.group("plevel") or m.group("level"))
        out["component"] = m.group("pcomp") or m.group("bcomp") or m.group("ccomp")
        out["message"] = m.group("msg")
    elif (m := _PY_SHORT_RE.match(text)) is not None:
        out["level"] = _norm_level(m.group("level"))
        out["component"] = m.group("comp") or None
        out["message"] = m.group("msg")

    msg = out["message"]
    if out["level"] is None and (lm := _INLINE_LEVEL_RE.search(msg)):
        out["level"] = _norm_level(lm.group(1))
    if out["component"] is None and (cm := _INLINE_COMP_RE.search(msg)):
        out["component"] = cm.group(1)
    if rm := _INLINE_RUN_ID_RE.search(msg):
        out["run_id"] = rm.group(1)
    if raw_ts:
        out["raw_timestamp"] = raw_ts
    return out


def _extract_frames_from_text(text: str) -> tuple[str | None, list[dict]]:
    """Extract exception type and frames from embedded stack trace text."""
    lines = text.splitlines()
    frames: list[dict] = []
    exc_type: str | None = None
    for line in lines:
        if pm := _PY_FRAME_RE.match(line):
            frames.append(
                {
                    "file": pm.group("file"),
                    "line": int(pm.group("line")),
                    "function": pm.group("func"),
                }
            )
        elif jm := _JAVA_AT_RE.match(line):
            loc = jm.group("loc")
            file_name, sep, line_no = loc.partition(":")
            frames.append(
                {
                    "file": file_name,
                    "line": int(line_no) if sep and line_no.isdigit() else 0,
                    "function": f"{jm.group('qual')}.{jm.group('func')}",
                }
            )
        elif cm := _JAVA_CAUSED_BY_RE.match(line):
            exc_type = cm.group("exc")
        elif em := _PY_EXC_LINE_RE.match(line.strip()):
            exc_type = em.group("exc")
        elif exc_type is None and (jmh := _JAVA_EXC_HEADER_RE.match(line.strip())):
            exc_type = jmh.group("exc")
    return exc_type, frames


def normalize_structured_log(row: dict, locator: str) -> dict:
    """Normalize JSON/GCP Cloud Logging records while preserving original fields."""
    data = dict(row)
    is_gcp = any(
        k in data
        for k in (
            "severity",
            "jsonPayload",
            "textPayload",
            "protoPayload",
            "resource",
            "httpRequest",
        )
    )
    if is_gcp:
        request = data.get("httpRequest")
        if isinstance(request, dict) and type(request.get("status")) is int:
            data.setdefault("http_status", request["status"])
        if isinstance(data.get("trace"), str) and data["trace"]:
            data.setdefault("trace_id", data["trace"].rsplit("/", 1)[-1])
        if "timestamp" not in data and "receiveTimestamp" in data:
            data["timestamp"] = data["receiveTimestamp"]
        if "level" not in data and "severity" in data:
            data["level"] = _norm_level(str(data["severity"]))
        if not any(data.get(k) for k in ("component", "service", "table")):
            resource = data.get("resource")
            labels = resource.get("labels") if isinstance(resource, dict) else None
            if isinstance(labels, dict):
                for key in _GCP_LABEL_KEYS:
                    if labels.get(key):
                        data["component"] = str(labels[key])
                        break
            if not data.get("component") and isinstance(data.get("logName"), str):
                tail = data["logName"].rstrip("/").split("/")[-1]
                if tail:
                    data["component"] = tail
        if "message" not in data:
            if isinstance(data.get("textPayload"), str):
                data["message"] = data["textPayload"]
            elif isinstance(data.get("jsonPayload"), dict):
                jp = data["jsonPayload"]
                msg = jp.get("message") or jp.get("msg") or jp.get("error")
                data["message"] = (
                    str(msg)
                    if msg is not None
                    else json.dumps(jp, ensure_ascii=False, sort_keys=True)
                )
                if not data.get("run_id") and jp.get("run_id"):
                    data["run_id"] = str(jp["run_id"])
                if not data.get("exception_type") and jp.get("exception_type"):
                    data["exception_type"] = str(jp["exception_type"])
            elif isinstance(data.get("protoPayload"), dict):
                pp = data["protoPayload"]
                status = pp.get("status")
                msg = (
                    status.get("message")
                    if isinstance(status, dict) and status.get("message")
                    else pp.get("methodName")
                )
                data["message"] = (
                    str(msg)
                    if msg is not None
                    else json.dumps(pp, ensure_ascii=False, sort_keys=True)
                )
    elif "severity" in data and "level" not in data:
        data["level"] = _norm_level(str(data["severity"]))
    elif "level" in data and isinstance(data["level"], str):
        data["level"] = _norm_level(data["level"])

    if "timestamp" not in data and "time" in data and data["time"] is not None:
        data["timestamp"] = data["time"]
    if isinstance(data.get("timestamp"), str):
        utc_ts, raw_ts = _parse_aware_iso(data["timestamp"])
        if utc_ts is not None:
            data["timestamp"] = utc_ts
        elif raw_ts and "raw_timestamp" not in data:
            data["raw_timestamp"] = raw_ts

    msg_text = data.get("message")
    if isinstance(msg_text, str) and (
        "Traceback (most recent call last):" in msg_text
        or "\n\tat " in msg_text
        or "Caused by:" in msg_text
    ):
        exc_type, frames = _extract_frames_from_text(msg_text)
        if exc_type and not data.get("exception_type"):
            data["exception_type"] = exc_type
        if frames and not data.get("frames"):
            data["frames"] = frames

    data.setdefault("source_locator", locator)
    return data


def _format_record(
    loc: str,
    header: dict,
    message: str,
    exception_type: str | None = None,
    frames: list[dict] | None = None,
    caused_by: str | None = None,
) -> dict:
    rec: dict = {
        "timestamp": header["timestamp"],
        "component": header["component"],
        "level": header["level"],
        "message": message,
        "exception_type": exception_type,
        "frames": frames or [],
        "source_locator": loc,
    }
    if header.get("run_id"):
        rec["run_id"] = header["run_id"]
    if header.get("raw_timestamp"):
        rec["raw_timestamp"] = header["raw_timestamp"]
    if caused_by:
        rec["caused_by"] = caused_by
    return rec


def _locator(prefix: str, start: int, end: int) -> str:
    return f"{prefix}#L{start}" if start == end else f"{prefix}#L{start}-L{end}"


def iter_log_records(
    stream: TextIO,
    locator_prefix: str,
    *,
    max_lines: int = DEFAULT_MAX_LOG_LINES,
    max_bytes: int = DEFAULT_MAX_LOG_BYTES,
    max_trace_lines: int = DEFAULT_MAX_TRACE_LINES,
) -> Iterator[tuple[str, dict]]:
    """Yield (locator, canonical_event) tuples while grouping Python/Java traces."""
    truncated: dict | None = None
    state: str | None = None  # "py" | "java"
    trace_start = 0
    trace_end = 0
    trace_header: dict = {}
    trace_lines: list[str] = []
    trace_frames: list[dict] = []
    trace_exc: str | None = None
    trace_exc_msg: str | None = None
    trace_caused_by: str | None = None
    py_saw_exc = False
    lines_read = 0
    bytes_read = 0

    def flush_trace() -> tuple[str, dict]:
        nonlocal state, trace_lines, trace_frames, trace_exc, trace_exc_msg
        nonlocal trace_caused_by, trace_header, py_saw_exc
        loc = _locator(locator_prefix, trace_start, trace_end)
        summary = trace_exc_msg or "\n".join(trace_lines)
        if state == "py" and trace_exc:
            summary = f"{trace_exc}: {trace_exc_msg}" if trace_exc_msg else trace_exc
        elif state == "java" and trace_exc:
            tail = trace_caused_by or trace_exc
            if trace_exc_msg:
                summary = f"{tail}: {trace_exc_msg}"
            else:
                summary = tail
        rec = _format_record(
            loc,
            trace_header,
            summary,
            exception_type=trace_caused_by or trace_exc,
            frames=trace_frames,
            caused_by=trace_caused_by,
        )
        state = None
        trace_lines = []
        trace_frames = []
        trace_exc = None
        trace_exc_msg = None
        trace_caused_by = None
        trace_header = {}
        py_saw_exc = False
        return loc, rec

    pending: tuple[int, dict, str] | None = None
    previous_error = None

    def process_line(lineno: int, parsed: dict, raw_msg: str) -> list[tuple[str, dict]]:
        nonlocal state, trace_start, trace_end, trace_header, trace_lines
        nonlocal trace_frames, trace_exc, trace_exc_msg, trace_caused_by, py_saw_exc
        emitted: list[tuple[str, dict]] = []
        stripped = raw_msg.strip()

        if state == "py":
            if py_saw_exc:
                if len(trace_lines) < max_trace_lines and _PY_CHAIN_RE.match(stripped):
                    trace_lines.append(raw_msg)
                    trace_end = lineno
                    py_saw_exc = False
                    return emitted
                emitted.append(flush_trace())
            else:
                same_block = len(trace_lines) < max_trace_lines and (
                    raw_msg.startswith((" ", "\t"))
                    or not stripped
                    or _PY_CHAIN_RE.match(stripped) is not None
                    or _PY_FRAME_RE.match(raw_msg) is not None
                    or _PY_TRACE_START_RE.match(stripped) is not None
                    or _PY_EXC_LINE_RE.match(stripped) is not None
                )
                if same_block and stripped:
                    trace_lines.append(raw_msg)
                    trace_end = lineno
                    if fm := _PY_FRAME_RE.match(raw_msg):
                        trace_frames.append(
                            {
                                "file": fm.group("file"),
                                "line": int(fm.group("line")),
                                "function": fm.group("func"),
                            }
                        )
                        return emitted
                    if (
                        _PY_CHAIN_RE.match(stripped)
                        or _PY_TRACE_START_RE.match(stripped)
                        or raw_msg.startswith((" ", "\t"))
                    ):
                        return emitted
                    if em := _PY_EXC_LINE_RE.match(stripped):
                        trace_exc = em.group("exc")
                        trace_exc_msg = em.group("msg") or ""
                        py_saw_exc = True
                        return emitted
                elif same_block and not stripped:
                    trace_lines.append(raw_msg)
                    trace_end = lineno
                    return emitted
                emitted.append(flush_trace())
        elif state == "java":
            same_block = len(trace_lines) < max_trace_lines and (
                _JAVA_AT_RE.match(raw_msg) is not None
                or _JAVA_CAUSED_BY_RE.match(stripped) is not None
                or _JAVA_MORE_RE.match(raw_msg) is not None
            )
            if same_block:
                trace_lines.append(raw_msg)
                trace_end = lineno
                if jm := _JAVA_AT_RE.match(raw_msg):
                    loc_part = jm.group("loc")
                    file_name, sep, line_no = loc_part.partition(":")
                    trace_frames.append(
                        {
                            "file": file_name,
                            "line": int(line_no) if sep and line_no.isdigit() else 0,
                            "function": f"{jm.group('qual')}.{jm.group('func')}",
                        }
                    )
                elif cm := _JAVA_CAUSED_BY_RE.match(stripped):
                    trace_caused_by = cm.group("exc")
                    if cm.group("msg"):
                        trace_exc_msg = cm.group("msg")
                return emitted
            emitted.append(flush_trace())

        if _PY_TRACE_START_RE.match(stripped):
            state = "py"
            trace_start = trace_end = lineno
            trace_header = parsed
            trace_lines = [raw_msg]
            if trace_header["level"] is None:
                trace_header = {**trace_header, "level": "error"}
            return emitted

        if (
            "Error" in stripped or "Exception" in stripped or "Throwable" in stripped
        ) and (jmh := _JAVA_EXC_HEADER_RE.match(stripped)) is not None:
            return [
                *emitted,
                (
                    "__PENDING__",
                    {"lineno": lineno, "parsed": parsed, "raw": raw_msg, "match": jmh},
                ),
            ]

        loc = _locator(locator_prefix, lineno, lineno)
        emitted.append((loc, _format_record(loc, parsed, raw_msg)))
        return emitted

    for lineno, raw in enumerate(stream, 1):
        encoded_len = len(raw.encode("utf-8", errors="replace"))
        if encoded_len > 262144:
            truncated = {
                "locator": locator_prefix,
                "reason": "max_line_bytes",
                "lines_read": lines_read,
                "bytes_read": bytes_read,
                "limit": 262144,
            }
            break
        if lines_read >= max_lines or bytes_read + encoded_len > max_bytes:
            truncated = {
                "locator": locator_prefix,
                "reason": "max_log_lines"
                if lines_read >= max_lines
                else "max_log_bytes",
                "lines_read": lines_read,
                "bytes_read": bytes_read,
                "limit": max_lines if lines_read >= max_lines else max_bytes,
            }
            break
        lines_read += 1
        bytes_read += encoded_len
        stripped_eol = raw.rstrip("\r\n")
        if not stripped_eol.strip() and state is None:
            if pending is not None:
                p_no, p_parsed, p_raw = pending
                loc = _locator(locator_prefix, p_no, p_no)
                yield loc, _format_record(loc, p_parsed, p_raw)
                pending = None
            continue

        parsed = parse_line(stripped_eol)
        msg = parsed["message"]
        # A logger may print the error header and the Python traceback on separate lines.
        if (
            previous_error
            and previous_error[0] == lineno - 1
            and not state
            and not parsed["timestamp"]
            and not parsed.get("raw_timestamp")
            and not parsed["component"]
            and (
                _PY_TRACE_START_RE.match(msg.strip())
                or _JAVA_EXC_HEADER_RE.match(msg.strip())
            )
        ):
            parsed = {**previous_error[1], "message": msg}
        previous_error = (
            (lineno, parsed)
            if parsed["timestamp"]
            and parsed["component"]
            and parsed["level"] in {"error", "critical"}
            else None
        )

        if pending is not None:
            p_no, p_parsed, p_raw = pending
            if _JAVA_AT_RE.match(msg) or _JAVA_CAUSED_BY_RE.match(msg.strip()):
                jmh = _JAVA_EXC_HEADER_RE.match(p_raw.strip())
                state = "java"
                trace_start = p_no
                trace_end = p_no
                trace_header = {**p_parsed, "level": p_parsed["level"] or "error"}
                trace_lines = [p_raw]
                trace_exc = jmh.group("exc") if jmh else None
                trace_exc_msg = (jmh.group("msg") or "") if jmh else ""
                pending = None
            else:
                loc = _locator(locator_prefix, p_no, p_no)
                yield loc, _format_record(loc, p_parsed, p_raw)
                pending = None

        for loc, rec in process_line(lineno, parsed, msg):
            if loc == "__PENDING__":
                pending = (rec["lineno"], rec["parsed"], rec["raw"])
            else:
                yield loc, rec

    if pending is not None:
        p_no, p_parsed, p_raw = pending
        loc = _locator(locator_prefix, p_no, p_no)
        yield loc, _format_record(loc, p_parsed, p_raw)
    if state is not None:
        yield flush_trace()
    if truncated is not None:
        raise LogTruncated(truncated)


class LogTruncated(Exception):
    """Signals cleanly that streaming hit the configured line/byte cap."""

    def __init__(self, info: dict):
        super().__init__(info["reason"])
        self.info = info


def parse_log_file(
    path: Path,
    locator_prefix: str,
    *,
    max_lines: int = DEFAULT_MAX_LOG_LINES,
    max_bytes: int = DEFAULT_MAX_LOG_BYTES,
) -> tuple[list[tuple[str, dict]], dict | None]:
    """Stream a plain-text log file into normalized records plus truncation info."""
    records: list[tuple[str, dict]] = []
    truncated: dict | None = None
    with path.open("r", encoding="utf-8-sig", errors="replace", newline=None) as handle:
        gen = iter_log_records(
            handle, locator_prefix, max_lines=max_lines, max_bytes=max_bytes
        )
        try:
            records.extend(gen)
        except LogTruncated as exc:
            truncated = exc.info
    return records, truncated
