"""Read source syntax, intersect a stack frame with a commit and check a reverse hunk."""

import difflib
import re
from functools import lru_cache
from pathlib import PurePosixPath

from .base import AdapterResult


@lru_cache(maxsize=2)
def language(ext):
    from tree_sitter import Language

    if ext == ".py":
        import tree_sitter_python as grammar
    else:
        import tree_sitter_java as grammar
    return Language(grammar.language())


def enclosing(path, text, line):
    ext = PurePosixPath(path).suffix
    if line < 1 or line > len(text.splitlines()):
        return None
    if ext == ".sql":
        import sqlglot

        statements = sqlglot.parse(text, read="bigquery")
        for node in statements:
            if node is None:
                continue
            at = [n.meta["line"] for n in node.walk() if "line" in n.meta]
            start, end = (min(at), max(at)) if at else (1, len(text.splitlines()))
            if start <= line <= end:
                return node.key, start, end
        return None
    if ext not in {".py", ".java"}:
        return None
    from tree_sitter import Parser

    tree = Parser(language(ext)).parse(text.encode())
    if tree.root_node.has_error:
        return None
    stack = [tree.root_node]
    hits = []
    while stack:
        node = stack.pop()
        start, end = node.start_point.row + 1, node.end_point.row + 1
        if start <= line <= end:
            if node.type in {
                "function_definition",
                "class_definition",
                "method_declaration",
                "class_declaration",
                "constructor_declaration",
            }:
                name = node.child_by_field_name("name")
                if name:
                    hits.append((name.text.decode(), start, end))
            stack.extend(node.named_children)
    return min(hits, key=lambda row: row[2] - row[1], default=None)


def reverse(path, text, diff, scope):
    if (
        not diff
        or "MASKED" in diff + text
        or any(x in diff for x in ["<PERSON>", "<CREDIT_CARD>"])
    ):
        return ""
    lines = text.splitlines()
    for match in re.finditer(
        r"(?m)^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@[^\n]*\n((?:(?:[ +-])[^\n]*(?:\n|$))+)",
        diff,
    ):
        start = int(match[3]) - 1
        hunk = match[5].splitlines()
        old = [s[1:] for s in hunk if s[0] in " -"]
        new = [s[1:] for s in hunk if s[0] in " +"]
        if len(old) != int(match[2] or 1) or len(new) != int(match[4] or 1):
            continue
        if new == old or start < 0 or lines[start : start + len(new)] != new:
            continue
        changed = []
        pos = start + 1
        for row in hunk:
            if row[0] in "+-":
                changed.append(pos)
            if row[0] != "-":
                pos += 1
        if not changed or min(changed) < scope[1] or max(changed) > scope[2]:
            continue
        proposed = lines[:start] + old + lines[start + len(new) :]
        if not enclosing(path, "\n".join(proposed), min(changed)):
            continue
        return "\n".join(
            difflib.unified_diff(
                lines, proposed, "a/" + path, "b/" + path, n=2, lineterm=""
            )
        )
    return ""


def index(assets, events, ledger):
    hits = []
    warnings = []
    commits = [e for e in events if e.source == "list_repo_commits"]
    for log in events:
        if log.source != "read_logs":
            continue
        for frame in log.data.get("frames") or []:
            file = PurePosixPath(str(frame.get("file", "")).replace("\\", "/")).name
            line = int(frame.get("line", 0))
            if not file or not line:
                continue
            files = [
                (path, row)
                for path, row in assets.items()
                if path.startswith("repo/") and path.endswith("/" + file)
            ]
            if not files:
                warnings.append("Frame outside supplied repository")
                continue
            for path, row in files:
                scope = enclosing(path, row.excerpt, line)
                if not scope:
                    warnings.append("No syntax node at " + path)
                    continue
                chain = [log.item.id, row.id]
                for source, obj in [
                    ("frame", frame),
                    ("function", {"function": scope[0], "range": list(scope[1:])}),
                ]:
                    import json

                    chain.append(
                        ledger.add(
                            "code_index", f"{path}#L{line}/{source}", json.dumps(obj)
                        ).id
                    )
                hit = {
                    "file": path,
                    "line": line,
                    "function": scope[0],
                    "range": list(scope[1:]),
                    "evidence": chain,
                }
                for commit in commits:
                    target = commit.data.get("target", "")
                    sha = commit.data.get("sha", "")
                    if (
                        not target
                        or not path.endswith("/" + target)
                        or (sha and "/" + sha + "/" not in path and len(files) > 1)
                    ):
                        continue
                    if not log.when or not commit.when or commit.when > log.when:
                        continue
                    patch = reverse(
                        path, row.excerpt, commit.data.get("diff", ""), scope
                    )
                    if patch:
                        chain.append(commit.item.id)
                        hit.update(
                            commit=sha or commit.item.id,
                            patch=patch,
                            label="PROPOSED - NOT APPLIED",
                        )
                        break
                hits.append(hit)
    return AdapterResult(
        "partial" if warnings else "ok",
        {"hits": hits},
        [i for h in hits for i in h["evidence"]],
        list(set(warnings)),
    )
