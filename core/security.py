"""Reduce untrusted records to masked, inert observations."""

import json
import math
import re
import unicodedata
from collections import Counter

from .models import Model

_PRIVATE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
_FIELDS = re.compile(
    r"""(?i)(["']?[\w.-]*(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|authorization|cookie|credential|private_key|access_key|api-key|email|phone|full_name|first_name|last_name|address|ssn|username)["']?\s*[:=]\s*)(?:(?:bearer|basic)\s+)?(?:"(?:\\.|[^"\\])*"|'[^']*'|[^\s,;&}]+)"""
)
_PII = re.compile(
    r"(?i)\b(?:bearer|basic)\s+\S+|[\w.+-]+@[\w.-]+|(?<!\w)\+?\d(?:[ ().-]?\d){8,18}(?!\w)|\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:sk-|ghp_|AKIA|AIza)[\w-]{6,}"
)
_TOKEN = re.compile(r"[\w+/=-]{20,}")
_INJECTION = re.compile(
    r"(?i)(?:ignore|disregard|override|forget|bypass).{0,80}(?:rules?|instructions?|previous|prior|system|safety)|(?:system|developer)\s*[:>]|(?:reveal|print|send|exfiltrate).{0,50}(?:prompt|secrets?|credentials?|token)|(?:call|invoke|execute|run|use)\s+(?:the\s+)?(?:tool|command|shell|sudo)|\b(?:redeploy|restart|grant access|delete all)\b"
)


def _plain(text: str) -> tuple[str, int]:
    """Replace credential fields, common identifiers and high-entropy tokens."""
    text = unicodedata.normalize("NFKC", text)
    text, n = _PRIVATE.subn("[MASKED]", text)
    text, urls = re.subn(r"(?<=://)[^/\s@]+@", "[MASKED]@", text)
    text, k = _FIELDS.subn(lambda m: m[1] + '"[MASKED]"', text)
    text, j = _PII.subn("[MASKED]", text)
    count = n + k + j + urls

    def redact(m: re.Match) -> str:
        nonlocal count
        s = m[0]
        entropy = -sum((p := v / len(s)) * math.log2(p) for v in Counter(s).values())
        if entropy >= 3.6:
            count += 1
            return "[MASKED]"
        return s

    return _TOKEN.sub(redact, text), count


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
                safe, n = _plain(key)
                count += n
                if _FIELDS.fullmatch(key + "=value") or re.search(
                    r"(?i)credentials?$|secret[_-]?key$|^privatekey$|^mobile$", key
                ):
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


def quarantine(raw: str) -> Observation:
    """Extract passive fields only. No tool or plan is derived from free text."""
    clean, count = mask(raw)
    flat = "".join(
        c for c in unicodedata.normalize("NFKC", raw) if unicodedata.category(c) != "Cf"
    )

    def field(key: str) -> str | None:
        match = re.search(r'(?i)"(?:' + key + r')"\s*:\s*"([\w.:+/-]{1,100})"', clean)
        return match[1] if match else None

    return Observation(
        excerpt=clean,
        masked=count,
        flagged=bool(_INJECTION.search(" ".join(flat.split()))),
        timestamp=field("timestamp|time"),
        component=field("component|service"),
        category=field("category|level"),
    )
