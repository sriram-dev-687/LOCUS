"""Immutable evidence records with stable content identifiers."""

import json
import re
from datetime import UTC, datetime
from hashlib import sha256

from .models import Evidence, Flag, Tool
from .security import mask, quarantine


class Ledger:
    def __init__(self) -> None:
        self.items: dict[str, Evidence] = {}
        self.flags: list[Flag] = []
        self.masked = 0
        self.masker = None
        self.seen = {}
        self.log_masks = {}
        self.aliases = {}
        self.commit_paths = set()
        self.source_names = set()
        self.snapshots = set()

    def _snapshot_link(self, source, raw, clean):
        """Link a masked label only to a clean snapshot for the same component."""
        if (
            source not in {"get_run_history", "read_logs", "search_logs"}
            or "snapshot" not in raw.lower()
        ):
            return clean
        try:
            row = json.loads(clean)
            original = json.loads(raw)
        except ValueError:
            return clean
        if not isinstance(row, dict) or not isinstance(original, dict):
            return clean
        component, snapshot = row.get("component"), row.get("snapshot")
        if not isinstance(component, str) or not re.fullmatch(r"[\w.-]+", component):
            return clean
        if source == "get_run_history":
            if isinstance(snapshot, str) and re.fullmatch(r"[\w.:-]{1,96}", snapshot):
                self.snapshots.add((component, snapshot))
        elif "snapshot" not in row and str(row.get("message", "")).startswith(
            "<PERSON>"
        ):
            label = re.match(
                r"^(?:Frozen )?Snapshot ([\w.:-]{1,96})[,;]",
                str(original.get("message", "")),
                re.IGNORECASE,
            )
            if label and (component, label[1]) in self.snapshots:
                row["snapshot"] = label[1]
                return json.dumps(row, ensure_ascii=False, sort_keys=True)
        return clean

    def _clean_log(self, text, locator):
        # Only the generated line position may vary. All content and the path
        # itself pass through the same scanners; never generalize message values.
        path, sep, position = locator.rpartition("#")
        if not sep or not re.fullmatch(
            r"(?:L\d{1,6}(?:-L\d{1,6})?|[0-9]{1,6})", position, re.ASCII
        ):
            return self.masker.clean(text)
        try:
            row = json.loads(text)
        except ValueError:
            return self.masker.clean(text)
        if not isinstance(row, dict) or row.get("source_locator") != locator:
            return self.masker.clean(text)
        row["source_locator"] = path
        body = json.dumps(row, ensure_ascii=False, sort_keys=True)
        key = sha256(body.encode()).digest()
        if key not in self.log_masks:
            clean, count = self.masker.clean(body)
            if clean == "[MASKED]":
                return clean, count
            result = json.loads(clean)
            if len(self.log_masks) < 512 and len(clean) <= 2048:
                self.log_masks[key] = result, count
        else:
            result, count = self.log_masks[key]
        row = {**result, "source_locator": result["source_locator"] + "#" + position}
        return json.dumps(row, ensure_ascii=False, sort_keys=True), count

    def _masked_identifiers(self, raw, clean):
        """Do not collapse unrelated redacted graph nodes into a single parent."""
        if "[MASKED]" not in clean or not clean.startswith("{"):
            return clean
        try:
            original, safe = json.loads(raw), json.loads(clean)
        except ValueError:
            return clean
        if not isinstance(original, dict) or not isinstance(safe, dict):
            return clean
        frames = original.get("frames")
        if (
            isinstance(frames, list)
            and isinstance(safe.get("frames"), list)
            and len(frames) == len(safe["frames"])
        ):
            for frame, redacted in zip(frames, safe["frames"], strict=True):
                if not isinstance(frame, dict) or not isinstance(redacted, dict):
                    continue
                leaf = str(frame.get("file", "")).replace("\\", "/").rsplit("/", 1)[-1]
                if leaf in self.source_names and "[MASKED]" in str(
                    redacted.get("file", "")
                ):
                    redacted["file"] = "[MASKED]/" + leaf

        def alias(value, masked):
            if (
                isinstance(value, str)
                and isinstance(masked, str)
                and "[MASKED]" in masked
            ):
                digest = sha256(value.encode()).digest()
                return self.aliases.setdefault(
                    digest, f"[MASKED] node {len(self.aliases) + 1}"
                )
            return masked

        for name in ("component", "service", "table"):
            if name in safe:
                safe[name] = alias(original.get(name), safe[name])
        parents = original.get("upstream")
        if (
            isinstance(parents, list)
            and isinstance(safe.get("upstream"), list)
            and len(parents) == len(safe["upstream"])
        ):
            safe["upstream"] = [
                alias(v, m) for v, m in zip(parents, safe["upstream"], strict=True)
            ]
        return json.dumps(safe, ensure_ascii=False, sort_keys=True)

    def add(self, source: Tool, locator: str, raw: str) -> Evidence:
        """Mask before storage, deduplicate and flag possible instructions."""
        cache_key = (source, locator, sha256(raw.encode()).digest())
        if source == "search_logs":
            original = self.seen.get(("read_logs", locator, cache_key[2]))
            if original:
                return original
        if cache_key in self.seen:
            return self.seen[cache_key]
        fact = quarantine(raw, metadata=False)
        if self.masker:
            if source in {"read_logs", "search_logs"}:
                clean, count = self._clean_log(fact.excerpt, locator)
            else:
                clean, count = self.masker.clean(
                    fact.excerpt,
                    code=locator.split("#")[0]
                    .lower()
                    .endswith(
                        (".sql", ".py", ".java", ".diff", ".patch", ".yaml", ".yml")
                    ),
                )
            fact = fact.model_copy(
                update={"excerpt": clean, "masked": fact.masked + count}
            )
        path, n = mask(locator)
        if source in {"list_repo_commits", "list_changes"} and not fact.flagged:
            try:
                commit = json.loads(fact.excerpt)
            except ValueError:
                commit = None
            if isinstance(commit, dict):
                revision, target = commit.get("sha"), commit.get("target")
                if isinstance(target, str) and re.fullmatch(
                    r"(?:[\w-]+/)*[\w.-]+\.(?:py|java|sql)", target
                ):
                    self.source_names.add(target.rsplit("/", 1)[-1])
                    if (
                        source == "list_repo_commits"
                        and isinstance(revision, str)
                        and re.fullmatch(r"(?:[a-fA-F0-9]{7,64}|[rv]\d{1,8})", revision)
                    ):
                        self.commit_paths.add(f"repo/{revision}/{target}")
        if source == "list_repo_files" and locator in self.commit_paths:
            # The redacted commit independently supplies both exact components.
            path, n = locator, 0
        elif (
            n
            and "/" in locator
            and "[MASKED]" in path
            and source in {"read_logs", "search_logs"}
        ):
            leaf = locator.rsplit("/", 1)[1]
            safe_leaf, redactions = mask(leaf)
            if not redactions and re.fullmatch(
                r"[a-zA-Z0-9_.-]{1,64}\.(?:log|jsonl?|csv|tsv|txt|ndjson)(?:#(?:L?\d+)(?:-L\d+)?)?",
                leaf,
            ):
                path = "[MASKED]/" + safe_leaf
        excerpt = self._masked_identifiers(raw, fact.excerpt)
        if not fact.flagged:
            excerpt = self._snapshot_link(source, raw, excerpt)
        digest = sha256(excerpt.encode()).hexdigest()
        key = (
            "E-" + sha256(json.dumps([source, path, digest]).encode()).hexdigest()[:20]
        )
        if key not in self.items:
            self.items[key] = Evidence(
                id=key,
                source=source,
                locator=path,
                excerpt=excerpt,
                quarantined=fact.flagged,
                retrieved_at=datetime.now(UTC),
                hash=digest,
            )
            self.masked += n + fact.masked
            if fact.flagged:
                self.flags.append(
                    Flag(evidence=key, note="Possible instruction in untrusted data")
                )
        self.seen[cache_key] = self.items[key]
        return self.items[key]
