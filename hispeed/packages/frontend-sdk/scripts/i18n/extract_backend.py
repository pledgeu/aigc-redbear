"""Collects user-facing Chinese strings returned by the backend services.

The frontend localizes rendered text, so API error details, status labels and
seeded catalog names need dictionary entries as well. Output is JSON on stdout:
``{source: {"kind": "phrase" | "pattern", "files": [...]}}``.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

HAN = re.compile(r"[㐀-鿿]")
SILENT_CALL = re.compile(r"(^|\.)(debug|info|warning|warn|error|exception|critical|log|print)$")
SILENT_ROOT = re.compile(r"^(logger|logging|log|_logger|LOGGER)\b")
SKIPPED_PARTS = {"tests", "test", "migrations", "alembic", "scripts", "__pycache__", "venv", ".venv", "node_modules", "prompts", "prompt"}
MAX_LENGTH = 160
# GBK-decoded UTF-8 leaves these rarely used characters behind.
MOJIBAKE = re.compile(r"[鏀璁綍涓嶅瓨鍦锛銆鐨勬鎻浼鏂殑宸蹭笂寮曠敤呴蹇緵]")


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return ""


def flatten(node: ast.AST, parts: list[str | None]) -> None:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        flatten(node.left, parts)
        flatten(node.right, parts)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        parts.append(node.value)
    elif isinstance(node, ast.JoinedStr):
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append(None)
    else:
        parts.append(None)


class Collector(ast.NodeVisitor):
    def __init__(self, file: str, messages_only: bool) -> None:
        self.file = file
        self.messages_only = messages_only
        self.entries: dict[str, dict] = {}
        self.message_depth = 0

    def add(self, parts: list[str | None]) -> None:
        if self.messages_only and not self.message_depth:
            return
        if any(part and ("{" in part or "}" in part) for part in parts):
            return
        text = ""
        index = 0
        previous_dynamic = False
        for part in parts:
            if part is None:
                if previous_dynamic:
                    continue
                text += f"{{{index}}}"
                index += 1
                previous_dynamic = True
            elif part:
                text += part
                previous_dynamic = False
        key = re.sub(r"\s+", " ", text).strip()
        literal = re.sub(r"\{\d+\}", "", key)
        if not HAN.search(literal) or len(key) > MAX_LENGTH:
            return
        if "\ufffd" in key or MOJIBAKE.search(key):
            return
        self.entries.setdefault(key, {"kind": "pattern" if index else "phrase", "files": [self.file]})

    def visit_Expr(self, node: ast.Expr) -> None:
        # Bare string statements are docstrings.
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = dotted(node.func)
        if SILENT_CALL.search(name) and SILENT_ROOT.search(name):
            return
        is_message = bool(re.search(r"(Exception|Error|HTTPException|fail|error_response|abort)$", name))
        self.message_depth += is_message
        self.generic_visit(node)
        self.message_depth -= is_message

    def visit_Raise(self, node: ast.Raise) -> None:
        self.message_depth += 1
        self.generic_visit(node)
        self.message_depth -= 1

    def visit_keyword(self, node: ast.keyword) -> None:
        is_message = node.arg in {"detail", "message", "msg", "error", "reason", "error_message"}
        self.message_depth += is_message
        self.generic_visit(node)
        self.message_depth -= is_message

    def visit_Dict(self, node: ast.Dict) -> None:
        for key, value in zip(node.keys, node.values):
            if key is not None:
                self.visit(key)
            is_message = (
                isinstance(key, ast.Constant)
                and key.value in {"detail", "message", "msg", "error", "reason", "error_message"}
            )
            self.message_depth += is_message
            self.visit(value)
            self.message_depth -= is_message

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ast.Add):
            parts: list[str | None] = []
            flatten(node, parts)
            if any(isinstance(part, str) and HAN.search(part) for part in parts):
                self.add(parts)
                return
        self.generic_visit(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        parts: list[str | None] = []
        flatten(node, parts)
        self.add(parts)
        for value in node.values:
            if isinstance(value, ast.FormattedValue):
                self.visit(value.value)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self.add([node.value])


def main() -> None:
    repo_root = Path(sys.argv[1]).resolve()
    roots = [(Path(spec.split("=", 1)[0]), spec.endswith("=messages")) for spec in sys.argv[2:]]
    result: dict[str, dict] = {}
    for root, messages_only in roots:
        target = repo_root / root
        for path in [target] if target.is_file() else sorted(target.rglob("*.py")):
            relative = path.relative_to(repo_root)
            if SKIPPED_PARTS.intersection(relative.parts) or path.name.startswith("test_"):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            collector = Collector(str(relative), messages_only)
            collector.visit(tree)
            for key, entry in collector.entries.items():
                result.setdefault(key, entry)
    json.dump(dict(sorted(result.items())), sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
