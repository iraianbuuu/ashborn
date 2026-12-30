"""Findings about the shape of the code: oversized files and functions, and functions that only forward."""

import ast
from pathlib import Path

from py_files import is_source


RECEIVERS = ("self", "cls")
MAX_FUNCTION_LINES = 40

MAX_FILE_LINES = 400

# Touching an old long function or file is fine; growing one by this many lines is not.
GROWTH_THRESHOLD = 10


def size_findings(repo: Path, path: str, lines: set) -> list:
    source = (repo / path).read_text(errors="replace")
    found = []
    total = len(source.splitlines())
    if total > MAX_FILE_LINES and is_source(path) and len(lines) >= GROWTH_THRESHOLD * 2:
        found.append((path, min(lines), f"file is {total} lines (max {MAX_FILE_LINES}): split it before adding more"))
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return found + [(path, error.lineno or 1, f"syntax error: {error.msg}")]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            added = len(lines & set(range(node.lineno, (node.end_lineno or node.lineno) + 1)))
            if span > MAX_FUNCTION_LINES and (added == span or added >= GROWTH_THRESHOLD):
                found.append((path, node.lineno, f"function {node.name} is {span} lines (max {MAX_FUNCTION_LINES})"))
    return found


def forwarded_call(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.Call | None:
    """The call a function's only statement makes, docstring aside; None when the body does anything else."""
    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], (ast.Return, ast.Expr)):
        return None
    return body[0].value if isinstance(body[0].value, ast.Call) else None


def only_forwards(node: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call) -> bool:
    params = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs if a.arg not in RECEIVERS]
    passed = [a.id for a in call.args if isinstance(a, ast.Name)]
    passed += [k.value.id for k in call.keywords if isinstance(k.value, ast.Name) and k.arg == k.value.id]
    return bool(params) and len(passed) == len(call.args) + len(call.keywords) and sorted(passed) == sorted(params)


def wrapper_findings(repo: Path, path: str, lines: set) -> list:
    try:
        tree = ast.parse((repo / path).read_text(errors="replace"))
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if (
            not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            or node.decorator_list
            or node.name.startswith("__")
        ):
            continue
        call = forwarded_call(node)
        if (
            call
            and set(range(node.lineno, (node.end_lineno or node.lineno) + 1)) <= lines
            and only_forwards(node, call)
        ):
            found.append(
                (
                    path,
                    node.lineno,
                    f"function {node.name} only passes its arguments to {ast.unparse(call.func)}; call that directly",
                )
            )
    return found
