"""Run a skill script as if the JSON parser had no depth limit (Python 3.15 parses 100000 nested arrays).

Python 3.13 raises RecursionError for deep nesting, 3.15 returns the nested value, and the script then fails later with
a different (correct) message. Tests of the deep-nesting commands must hold under both, so they run the script a
second time here: the child process swaps json.loads and json.load for a parser that builds deep arrays iteratively.
"""
import subprocess
import sys

_CHILD = r'''
import json, re, runpy, sys
_real_loads = json.loads
_DEEP = re.compile(r'\s*(\{"reservation":\s*)?(\[+)(\]+)\}?\s*')


def _nested(depth):
    value = []
    for _ in range(depth - 1):
        value = [value]
    return value


def _loads(text, *args, **keywords):
    found = _DEEP.fullmatch(text) if isinstance(text, str) else None
    if found and len(found.group(2)) == len(found.group(3)) and len(found.group(2)) > 1000:
        value = _nested(len(found.group(2)))
        return {"reservation": value} if found.group(1) else value
    return _real_loads(text, *args, **keywords)


json.loads = _loads
json.load = lambda handle, *args, **keywords: _loads(handle.read(), *args, **keywords)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


def run_unlimited_depth(script, arguments=(), stdin_text=None, cwd=None):
    """Run `script` in a child whose JSON parser accepts any nesting depth; returns the CompletedProcess."""
    return subprocess.run([sys.executable, "-I", "-B", "-c", _CHILD, str(script), *map(str, arguments)],
                          input=stdin_text, capture_output=True, text=True, check=False, cwd=cwd, timeout=120)
