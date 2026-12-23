"""Local post-rule masking. Only strings already through the structured redactor enter here."""

import json
import re
import threading
from functools import lru_cache
from time import monotonic

from .base import AdapterResult

_lock = threading.RLock()
ENTITIES = [
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "PERSON",
    "IP_ADDRESS",
    "CREDIT_CARD",
    "CUSTOMER_ID",
]
PROTECTED = {
    "timestamp",
    "event_time",
    "run_id",
    "revision",
    "sha",
    "commit_id",
    "trace_id",
    "span_id",
    "code_version",
}
TECHNICAL = {
    "component",
    "table",
    "service",
    "category",
    "upstream",
    "status",
    "kind",
    "column",
    "name",
    "type",
    "target",
    "source_locator",
    "source",
    "locator",
    "field",
}
SAFE_ID = re.compile(r"^[\w./:@+-]{1,128}$")


def _repeated_sort_key(text, matches, item):
    """A bare technical sort key may already be visible in the SELECT list."""
    if item.entity_type != "PERSON" or len(text) > 4096 or len(matches) > 32:
        return False
    key = text[item.start : item.end]
    if not re.fullmatch(r"[a-z][a-z0-9]*_[a-z0-9_]{1,60}", key):
        return False
    prefix = text[: item.start]
    if not re.search(r"\border\s+by\s+$", prefix, re.IGNORECASE) or any(
        marker in text for marker in ("'", '"', "`", "--", "/*", ";")
    ):
        return False
    projection = re.match(r"(?i)^\s*select\s+([\w,\s]+?)\s+from\s+", prefix)
    if not projection:
        return False
    visible = re.search(rf"\b{re.escape(key)}\b", prefix[: projection.end(1)])
    return visible is not None and not any(
        other.start < visible.end() and other.end > visible.start() for other in matches
    )


@lru_cache(maxsize=1)
def engines():
    import en_core_web_sm
    from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
    from presidio_analyzer.nlp_engine import SpacyNlpEngine
    from presidio_anonymizer import AnonymizerEngine

    engine = SpacyNlpEngine(
        models=[{"lang_code": "en", "model_name": "en_core_web_sm"}]
    )
    engine.nlp = {"en": en_core_web_sm.load(disable=["parser", "lemmatizer"])}
    analyzer = AnalyzerEngine(nlp_engine=engine, supported_languages=["en"])
    analyzer.registry.add_recognizer(
        PatternRecognizer(
            supported_entity="CUSTOMER_ID",
            patterns=[Pattern("customer", r"\b(?:CUST|CUSTOMER)[-_]\d{5,12}\b", 0.95)],
        )
    )
    return analyzer, AnonymizerEngine()


@lru_cache(maxsize=1)
def scanner():
    from detect_secrets.core.scan import scan_line
    from detect_secrets.settings import default_settings

    state = default_settings()
    state.__enter__()
    import atexit

    atexit.register(state.__exit__, None, None, None)
    return state, scan_line


class Masker:
    def __init__(self, flags, allowlist=()):
        self.flags = flags
        self.allow = set(allowlist) | {
            "integer",
            "int",
            "string",
            "boolean",
            "decimal",
            "float",
            "double",
            "numeric",
            "date",
            "datetime",
            "timestamp",
            "bigint",
            "smallint",
            "reader",
            "writer",
            "editor",
            "viewer",
            "admin",
        }
        self.seconds = 0.0
        self.failures = set()
        self.count = 0
        self.cache = {}

    def clean(self, text, code=False):
        start = monotonic()
        before = self.count
        try:
            with _lock:
                if self.flags.get("detect_secrets"):
                    try:
                        _, scan = scanner()
                        for line in text.splitlines():
                            for item in scan(line.replace("[MASKED]", "")):
                                value = item.secret_value
                                # scan_line uses eager search, even SELECT and UUID fragments match.
                                if "High Entropy" in item.type and (
                                    not value or len(value) < 20
                                ):
                                    continue
                                if (
                                    value
                                    and len(value) >= 6
                                    and value != "[MASKED]"
                                    and value not in self.allow
                                ):
                                    if re.fullmatch(
                                        r"[a-fA-F0-9-]{7,64}", value
                                    ) and re.search(
                                        r'"(?:run_id|sha|revision|commit_id|trace_id|code_version)"\s*:\s*"'
                                        + re.escape(value)
                                        + '"',
                                        text,
                                    ):
                                        continue
                                    text = text.replace(value, "[MASKED]")
                                    self.count += 1
                    except Exception:  # noqa: BLE001 - fail closed
                        self.failures.add("detect_secrets")
                        return "[MASKED]", 1
                if not self.flags.get("presidio"):
                    return text, self.count - before

                def walk(v, k=""):
                    if isinstance(v, dict):
                        return {key: walk(value, key) for key, value in v.items()}
                    if isinstance(v, list):
                        return [walk(value, k) for value in v]
                    if not isinstance(v, str) or not v or v in self.allow:
                        return v
                    if (
                        SAFE_ID.fullmatch(v)
                        and k
                        and k
                        not in {
                            "full_name",
                            "name",
                            "description",
                            "message",
                            "author",
                            "summary",
                            "ticket",
                            "text",
                            "detail",
                            "comment",
                            "owner",
                            "user",
                        }
                        and not v.startswith(("CUST-", "CUSTOMER-"))
                    ):
                        return v
                    if k in PROTECTED and SAFE_ID.fullmatch(v):
                        return v
                    if (
                        k in TECHNICAL
                        and SAFE_ID.fullmatch(v)
                        and not v.startswith(("CUST-", "CUSTOMER-"))
                    ):
                        return v
                    if (v, code) in self.cache:
                        return v
                    analyzer, anonymizer = engines()
                    matches = analyzer.analyze(
                        text=v,
                        language="en",
                        entities=[x for x in ENTITIES if not code or x != "PERSON"],
                        allow_list=sorted(self.allow),
                        score_threshold=0.45,
                    )
                    if matches and k in {"message", "sql", "query", "statement"}:
                        matches = [
                            item
                            for item in matches
                            if not _repeated_sort_key(v, matches, item)
                        ]
                    if k in {"sql", "query", "statement"}:
                        # SQL grammar is sometimes tagged as a person. Never exempt literals.
                        matches = [
                            item
                            for item in matches
                            if item.entity_type != "PERSON"
                            or v[item.start : item.end].upper()
                            not in {
                                "GROUP BY",
                                "ORDER BY",
                                "PARTITION BY",
                                "UNION ALL",
                                "LEFT JOIN",
                                "INNER JOIN",
                                "RIGHT JOIN",
                                "SELECT DISTINCT",
                            }
                            or any(
                                ch in v[: item.start]
                                for ch in ("'", '"', "`", "--", "/*")
                            )
                        ]
                    self.count += len(matches)
                    safe = (
                        anonymizer.anonymize(text=v, analyzer_results=matches).text
                        if matches
                        else v
                    )
                    if len(self.cache) < 512 and not matches and len(v) < 512:
                        self.cache[v, code] = True
                    return safe

                try:
                    try:
                        parsed = json.loads(text)
                    except ValueError:
                        parsed = None
                    clean = (
                        json.dumps(walk(parsed), ensure_ascii=False, sort_keys=True)
                        if isinstance(parsed, (list, dict))
                        else self.mask_code(text, walk)
                        if code
                        else walk(text)
                    )
                    return clean, self.count - before
                except Exception:  # noqa: BLE001 - fail closed
                    self.failures.add("presidio")
                    return "[MASKED]", 1
        finally:
            self.seconds += monotonic() - start

    def mask_code(self, text, walk):
        # Preserve source syntax and line offsets. Run person recognition on literal/comment spans.
        def redact(m):
            body = m.group(0)
            if len(body) < 5:
                return body
            cleaned, _ = self.clean(json.dumps({"message": body[1:-1]}))
            try:
                return body[0] + json.loads(cleaned)["message"] + body[-1]
            except (ValueError, KeyError):
                return "[MASKED]"

        safe = re.sub(r"""(?m)"[^"\n]*"|'[^'\n]*'|(?:#|//|--)[^\n]+""", redact, text)
        return walk(safe)

    def result(self, name):
        if name in self.failures:
            return AdapterResult("failed", warnings=[name + " failed closed"])
        return AdapterResult()
