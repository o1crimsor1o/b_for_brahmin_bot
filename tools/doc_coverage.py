#!/usr/bin/env python3
"""
Finds Python code without documentation. Exit code 0 = everything is documented. tools/check.py runs it.

    tools/doc_coverage.py              # every .py file of the repository
    tools/doc_coverage.py FILE ...     # only these

Two rules, from the Documentation section of CLAUDE.md:
  - every module, class, function and method (private, nested and test ones too) has a docstring;
  - every constant of a module or class, and every starting value on `S`, has a comment on its line or above it. One
    comment covers the lines directly under it; a "-----" divider doesn't count. Dunder names and anything inside an
    `if` or `try` are not checked.

It only sees that the words are there: whether they are right is for the reviewer.
"""
import ast
import os
import sys

# The repository.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# What can carry a docstring, besides the module itself.
DOCUMENTED = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def missing_docstrings(tree):
    """(line, what is missing) for the module and each class or function without a docstring."""
    out = [] if ast.get_docstring(tree) else [(1, "the module has no docstring")]
    for node in ast.walk(tree):
        if isinstance(node, DOCUMENTED) and not ast.get_docstring(node):
            out.append((node.lineno, f"{node.name} has no docstring"))
    return out


def missing_comments(body, lines, owner=""):
    """(line, what is missing) for each uncommented constant in `body`, the statements of a module or class.

    `lines` is the whole file; `owner` is "Class." inside a class. Classes in `body` are checked too."""
    out = []
    covered_to = None           # last line of the commented assignment just seen: the next line shares its comment
    for node in body:
        if isinstance(node, ast.ClassDef):
            out += missing_comments(node.body, lines, f"{owner}{node.name}.")
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            covered_to = None
            continue
        name = ast.unparse(node.targets[0] if isinstance(node, ast.Assign) else node.target)
        above = next((s for s in (line.strip() for line in reversed(lines[:node.lineno - 1])) if s), "")
        if ((above.startswith("#") and "-----" not in above) or covered_to == node.lineno - 1
                or any("#" in line for line in lines[node.lineno - 1:node.end_lineno])):
            covered_to = node.end_lineno
            continue
        covered_to = None
        if not name.startswith("__"):
            out.append((node.lineno, f"{owner}{name} has no comment"))
    return out


def check_source(source):
    """Everything undocumented in this Python source, as (line, message), in line order."""
    tree = ast.parse(source)
    return sorted(missing_docstrings(tree) + missing_comments(tree.body, source.split("\n")))


def check_files(files):
    """Print what is undocumented in these files, on stderr. True if nothing is.

    A file that doesn't parse is skipped: the compile check reports it."""
    found = 0
    for path in files:
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        try:
            problems = check_source(source)
        except SyntaxError:
            continue
        for line, message in problems:
            print(f"{path}:{line}: {message}", file=sys.stderr)
        found += len(problems)
    if not found:
        print(f"documentation: {len(files)} files, nothing missing")
    return not found


def main(argv):
    """Check the files named, or the whole repository, and return the exit code."""
    from check import sources
    return 0 if check_files(argv or sources()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
