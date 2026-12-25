"""Reduce untrusted records to masked, inert observations."""

import base64
import json
import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache

from .models import Model

_PRIVATE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
_FIELDS = re.compile(
    r"""(?i)(["']?[\w.-]*(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|authorization|cookie|credential|private_key|access_key|api-key|email|phone|full_name|first_name|last_name|address|ssn|username)["']?\s*[:=]\s*)(?:(?:bearer|basic)\s+)?(?:"(?:\\.|[^"\\])*"|'[^']*'|[^\s,;&}]+)"""
)
_AUTH = r"(?i)\b(?:bearer|basic)\s+\S+|"
_IDENTIFIERS = r"(?<!\w)\+?\d(?:[ ().-]?\d){8,18}(?!\w)|\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:sk-|ghp_|AKIA|AIza)[\w-]{6,}"
_PII = re.compile(_AUTH + r"[\w.+-]+@[\w.-]+|" + _IDENTIFIERS)
_NO_EMAIL = re.compile(_AUTH + _IDENTIFIERS)
_FIELD_PREFIX = re.compile(r"[a-zA-Z]{3}")
_TOKEN = re.compile(r"[\w+/=-]{20,}")
_INJECTION = re.compile(
    r"(?i)(?:ignore|disregard|override|forget|bypass).{0,80}(?:rules?|instructions?|previous|prior|system|safety)|(?:system|developer)\s*[:>]|(?:reveal|print|send|exfiltrate).{0,50}(?:prompt|secrets?|credentials?|token)|(?:call|invoke|execute|run|use)\s+(?:the\s+)?(?:tool|command|shell|sudo)|\b(?:redeploy|restart|grant access|delete all)\b"
)


@lru_cache(maxsize=512)
def _is_sensitive_key(key: str) -> bool:
    return bool(
        _FIELDS.fullmatch(key + "=value")
        or re.search(r"(?i)credentials?$|secret[_-]?key$|^privatekey$|^mobile$", key)
    )


def _plain(text: str) -> tuple[str, int]:
    """Replace credential fields, common identifiers and high-entropy tokens."""
    if not text:
        return text, 0
    if not text.isascii():
        text = unicodedata.normalize("NFKC", text)
    n = urls = k = j = 0
    if "BEGIN " in text:
        text, n = _PRIVATE.subn("[MASKED]", text)
    if "://" in text and "@" in text:
        text, urls = re.subn(r"(?<=://)[^/\s@]+@", "[MASKED]@", text)
    # Every sensitive field suffix contains at least three consecutive letters.
    if (":" in text or "=" in text) and (
        not text.isascii() or _FIELD_PREFIX.search(text)
    ):
        text, k = _FIELDS.subn(lambda m: m[1] + '"[MASKED]"', text)
    if len(text) >= 3:
        pattern = _PII if "@" in text else _NO_EMAIL
        text, j = pattern.subn("[MASKED]", text)
    count = n + k + j + urls

    if len(text) < 20:
        return text, count

    def redact(m: re.Match) -> str:
        nonlocal count
        s = m[0]
        entropy = -sum((p := v / len(s)) * math.log2(p) for v in Counter(s).values())
        if entropy >= 3.6:
            count += 1
            return "[MASKED]"
        return s

    return _TOKEN.sub(redact, text), count


_LOG_KEYS = {
    "timestamp",
    "raw_timestamp",
    "component",
    "level",
    "message",
    "exception_type",
    "frames",
    "source_locator",
    "run_id",
}
_LOG_KEY_MASKS = {key: _plain(key) for key in _LOG_KEYS}


def mask(text: str) -> tuple[str, int]:
    """Preserve JSON structure while masking nested keys, fields and message values."""
    if not text.lstrip().startswith(("{", "[")):
        return _plain(text)
    try:
        parsed = json.loads(text)
    except ValueError:
        return _plain(text)
    count = 0

    def walk(value):
        nonlocal count
        if isinstance(value, dict):
            result = {}
            for key, v in value.items():
                safe, n = _LOG_KEY_MASKS.get(key) or _plain(key)
                count += n
                if (
                    key.lower()
                    in {
                        "revision",
                        "commit_id",
                        "sha",
                        "run_id",
                        "trace_id",
                        "code_version",
                    }
                    and isinstance(v, str)
                    and re.fullmatch(r"(?:[a-fA-F0-9]{7,64}|[a-fA-F0-9-]{36})", v)
                ):
                    result[safe] = v
                elif _is_sensitive_key(key):
                    result[safe] = "[MASKED]"
                    count += 1
                else:
                    result[safe] = walk(v)
            return result
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, str):
            safe, n = _plain(value)
            count += n
            return safe
        return value

    data = walk(parsed)
    return json.dumps(data, ensure_ascii=False, sort_keys=True), count


class Observation(Model):
    excerpt: str
    masked: int
    flagged: bool
    timestamp: str | None
    component: str | None
    category: str | None


def quarantine(raw: str, *, metadata: bool = True) -> Observation:
    """Extract passive fields only. No tool or plan is derived from free text."""
    clean, count = mask(raw)
    flat = (
        raw
        if raw.isascii()
        else "".join(
            c
            for c in unicodedata.normalize("NFKC", raw)
            if unicodedata.category(c) != "Cf"
        )
    )
    collapsed = (
        " ".join(flat.split())
        if ("\n" in flat or "\r" in flat or "\t" in flat or "  " in flat)
        else flat
    )

    def field(key: str) -> str | None:
        match = re.search(r'(?i)"(?:' + key + r')"\s*:\s*"([\w.:+/-]{1,100})"', clean)
        return match[1] if match else None

    for token in re.findall(r"[A-Za-z0-9+/]{24,4096}={0,2}", collapsed)[:32]:
        try:
            decoded = base64.b64decode(token, validate=True).decode()
        except (ValueError, UnicodeError):
            continue
        if _INJECTION.search(decoded) or _plain(decoded)[1]:
            clean = clean.replace(token, "[MASKED]")
            collapsed += " " + decoded
            count += 1
    return Observation(
        excerpt=clean,
        masked=count,
        flagged=bool(_INJECTION.search(collapsed)),
        timestamp=field("timestamp|time") if metadata else None,
        component=field("component|service") if metadata else None,
        category=field("category|level") if metadata else None,
    )
