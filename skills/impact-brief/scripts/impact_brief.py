#!/usr/bin/env python3
"""Print a short static impact brief of the current change (working tree against a base).

Usage: impact_brief.py [--base REF] [--paths PATH ...] [--mode auto|graph|grep] [--cap N]

The brief lists the changed symbols, removed or renamed definitions, dependents outside the diff and the tests to run.
It is static: dynamic calls and reflection are invisible to it. With the pinned Graphify installed it resolves
dependents through the code graph; otherwise it falls back to a scoped `git grep`. It never installs anything and never
writes into the repository.
"""
import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import ast  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402

GRAPHIFY_VERSION = "0.9.126"  # keep equal to skills/context-stack/scripts/stack_knowledge.py (a test enforces it)
INSTALL_COMMAND = "uv tool install graphifyy==" + GRAPHIFY_VERSION
DEFAULT_CAP = 1600
MIN_CAP = 300
TOTAL_BUDGET = 30.0
TIMEOUT_ENV = "OPTIMAX_IMPACT_TIMEOUT"
GIT_TIMEOUT = 60
MAX_SYMBOLS = 12
MAX_REMOVED = 8
MAX_DEPENDENTS = 10
MAX_TESTS = 8
MAX_GREP_TARGETS = 40
MAX_GRAPH_QUERIES = 20
MAX_UNTRACKED_BYTES = 1024 * 1024
MIN_NAME = 5
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

DOC_EXTENSIONS = frozenset((
    ".md", ".rst", ".txt", ".adoc", ".json", ".yaml", ".yml", ".toml", ".lock", ".csv", ".svg", ".html", ".css",
    ".xml", ".ini", ".cfg", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".map"))
TEST_EXTENSIONS = frozenset((
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rb", ".rs", ".java", ".kt", ".kts", ".php", ".cs",
    ".swift", ".sh", ".scala", ".c", ".cc", ".cpp", ".ex", ".exs", ".lua"))
TEST_DIRS = frozenset(("tests", "test", "__tests__", "spec", "specs"))
GENERIC_STEMS = frozenset(("__init__", "init", "index", "main", "mod", "lib", "app", "utils", "util", "test", "tests"))
KEYWORDS = frozenset((
    "if", "for", "while", "switch", "catch", "return", "else", "function", "with", "do", "try", "elif", "foreach",
    "using", "lock", "fixed", "new", "await", "yield", "throw", "typeof", "delete", "case"))

PY_DEF = re.compile(r"^\s*(?:async\s+def|def|class)\s+([A-Za-z_]\w*)")
GENERIC_DEFS = (
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*[!?]?)"),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)"),
    re.compile(r"^\s*(?:(?:export|default|abstract|final|public|private|protected|internal|sealed|static|data|open|"
               r"pub(?:\([^)]*\))?)\s+)*(?:class|interface|struct|enum|trait)\s+([A-Za-z_$][\w$]*)"),
    re.compile(r"^\s*(?:(?:pub(?:\([^)]*\))?|async|const|extern(?:\s+\"[^\"]*\")?)\s+)*fn\s+([A-Za-z_]\w*)"),
    re.compile(r"^\s*(?:(?:public|private|protected|internal|open|override|static|final|suspend|inline|export)\s+)*"
               r"(?:func|fun)\s+(?:\([^)]*\)\s*|<[^>]*>\s*)?([A-Za-z_]\w*)"),
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?"
               r"(?:function\b|\([^)]*\)\s*(?::\s*[\w<>\[\]| .]+)?\s*=>|[A-Za-z_$][\w$]*\s*=>)"),
    re.compile(r"^\s+(?:(?:public|private|protected|static|final|abstract|async|override|virtual|synchronized|get|set)"
               r"\s+)*(?:[\w<>\[\],.?]+\s+)?([A-Za-z_$][\w$]*)\s*\([^;{)]*\)\s*(?::\s*[\w<>\[\]|. ]+)?\s*\{\s*$"),
)
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
AFFECTED_LINE = re.compile(r"^\s*-\s+(.+?)\s+\[([^\]]+)\]\s+(.+?):L(\d+)\s*$")
LOCATION = re.compile(r"^L(\d+)")


class Failure(Exception):
    """A usage error: reported on stderr with exit status 2 and no brief."""


class OverBudget(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------------------
# text helpers
def ascii_text(text):
    return text.encode("ascii", "backslashreplace").decode("ascii")


def language(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".py", ".pyi"):
        return "python"
    if ext in DOC_EXTENSIONS:
        return None
    return "generic"


def match_def(line, path):
    """The name a source line defines, or None."""
    kind = language(path)
    if kind is None:
        return None
    if kind == "python":
        found = PY_DEF.match(line)
        return found.group(1) if found else None
    for pattern in GENERIC_DEFS:
        found = pattern.match(line)
        if found and found.group(1) not in KEYWORDS:
            return found.group(1)
    return None


def unquote(text):
    """Undo git's C-style path quoting."""
    if not (len(text) >= 2 and text[0] == '"' and text[-1] == '"'):
        return text
    body = text[1:-1].encode("utf-8", "surrogateescape")
    simple = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}
    out = bytearray()
    i = 0
    while i < len(body):
        char = body[i:i + 1]
        if char != b"\\" or i + 1 >= len(body):
            out += char
            i += 1
            continue
        octal = re.match(rb"[0-7]{3}", body[i + 1:i + 4])
        if octal:
            out.append(int(octal.group(0), 8))
            i += 4
        else:
            nxt = body[i + 1:i + 2]
            out += simple.get(nxt, nxt)
            i += 2
    return out.decode("utf-8", "surrogateescape")


def header_path(raw, prefix):
    raw = raw.rstrip("\t")
    if raw == "/dev/null":
        return None
    raw = unquote(raw)
    return raw[len(prefix):] if raw.startswith(prefix) else raw


def short(text, limit=40):
    text = ascii_text(text)
    return text if len(text) <= limit else text[:limit - 3] + "..."


# ---------------------------------------------------------------------------------------------------------------------
# git
class Git:
    def __init__(self, top):
        self.top = top
        self.env = dict(os.environ)
        self.env["GIT_OPTIONAL_LOCKS"] = "0"  # read-only: never refresh the index
        self.env["GIT_TERMINAL_PROMPT"] = "0"

    def run(self, *args, **kwargs):
        command = ["git", "-c", "core.quotepath=off", "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false",
                   "-c", "color.ui=never"] + list(args)
        try:
            done = subprocess.run(command, cwd=self.top, env=self.env, input=kwargs.get("input"),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return 127, b""
        return done.returncode, done.stdout

    def text(self, *args, **kwargs):
        code, out = self.run(*args, **kwargs)
        return code, out.decode("utf-8", "surrogateescape")

    def commit(self, ref):
        code, out = self.text("rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
        return out.strip() if code == 0 and out.strip() else None

    def merge_base(self, left, right):
        code, out = self.text("merge-base", left, right)
        return out.strip() if code == 0 and out.strip() else None


def find_toplevel():
    try:
        done = subprocess.run(["git", "rev-parse", "--show-toplevel"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    top = done.stdout.decode("utf-8", "surrogateescape").strip()
    return os.path.realpath(top) if top else None


def default_branch(git):
    code, out = git.text("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if code == 0 and out.strip().startswith("refs/remotes/"):
        name = out.strip()[len("refs/remotes/"):]
        if git.commit(name):
            return name
    for name in ("main", "master", "origin/main", "origin/master"):
        if git.commit(name):
            return name
    return None


def pick_base(git, requested):
    """(commit-ish to diff against, short description)."""
    if requested is not None:
        if not requested or requested.startswith("-"):
            raise Failure("invalid --base: %s" % short(requested))
        sha = git.commit(requested)
        if not sha:
            raise Failure("--base is not a commit: %s" % short(requested))
        return sha, "--base %s" % short(requested)
    head = git.commit("HEAD")
    if not head:
        code, out = git.text("hash-object", "-t", "tree", "--stdin", input=b"")
        return (out.strip() if code == 0 and out.strip() else EMPTY_TREE), "no commits yet"
    default = default_branch(git)
    if default is None:
        return head, "no default branch found"
    base = git.merge_base(default, "HEAD")
    if base is None:
        return head, "no merge-base with %s; shallow or unrelated history" % short(default, 24)
    if base == head:
        upstream = git.commit("@{upstream}")
        if upstream:
            shared = git.merge_base(upstream, "HEAD")
            if shared and shared != head:
                code, name = git.text("rev-parse", "--abbrev-ref", "@{upstream}")
                return shared, "upstream %s" % short(name.strip() if code == 0 else "branch", 24)
            return head, "on %s; nothing unpushed" % short(default, 24)
        return head, "on %s; no upstream" % short(default, 24)
    return base, "merge-base with %s" % short(default, 24)


# ---------------------------------------------------------------------------------------------------------------------
# diff parsing
class Change:
    def __init__(self):
        self.path = None
        self.old = None
        self.status = "M"
        self.binary = False
        self.hunks = []  # (new_start, new_count, [(old_line, text)], [(new_line, text)])


def parse_diff(text):
    changes = []
    cur = None
    old_left = new_left = 0
    old_ln = new_ln = 0
    hunk = None
    for line in text.split("\n"):
        if old_left > 0 or new_left > 0:
            if line.startswith("-") and old_left > 0:
                hunk[2].append((old_ln, line[1:]))
                old_ln += 1
                old_left -= 1
            elif line.startswith("+") and new_left > 0:
                hunk[3].append((new_ln, line[1:]))
                new_ln += 1
                new_left -= 1
            continue
        if line.startswith("diff --git "):
            cur = Change()
            changes.append(cur)
        elif cur is None:
            continue
        elif line.startswith("rename from "):
            cur.old = unquote(line[len("rename from "):])
            cur.status = "R"
        elif line.startswith("rename to "):
            cur.path = unquote(line[len("rename to "):])
        elif line.startswith("deleted file mode"):
            cur.status = "D"
        elif line.startswith("new file mode"):
            cur.status = "A"
        elif line.startswith("Binary files") or line.startswith("GIT binary patch"):
            cur.binary = True
        elif line.startswith("--- "):
            old = header_path(line[4:], "a/")
            if old is not None and cur.old is None:
                cur.old = old
        elif line.startswith("+++ "):
            new = header_path(line[4:], "b/")
            if new is not None:
                cur.path = new
        else:
            found = HUNK.match(line)
            if found:
                old_start, old_count, new_start, new_count = found.groups()
                old_left = int(old_count) if old_count is not None else 1
                new_left = int(new_count) if new_count is not None else 1
                old_ln = int(old_start)
                new_ln = int(new_start)
                hunk = (new_ln, new_left, [], [])
                cur.hunks.append(hunk)
    result = []
    for change in changes:
        if change.binary:
            continue
        if change.status == "D" or change.path is None:
            change.path = change.path or change.old
        if change.path is None:
            continue
        result.append(change)
    return result


def untracked_changes(git, specs, top):
    code, out = git.text("ls-files", "-o", "--exclude-standard", "-z", "--", *specs)
    found = []
    if code != 0:
        return found
    for name in sorted(part for part in out.split("\0") if part):
        full = os.path.join(top, name)
        try:
            if os.path.islink(full) or not os.path.isfile(full) or os.path.getsize(full) > MAX_UNTRACKED_BYTES:
                continue
            with open(full, "rb") as handle:
                data = handle.read()
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue
        change = Change()
        change.path = name
        change.status = "A"
        lines = data.decode("utf-8", "replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        if lines:
            change.hunks.append((1, len(lines), [], [(i + 1, text) for i, text in enumerate(lines)]))
        found.append(change)
    return found


# ---------------------------------------------------------------------------------------------------------------------
# symbols
def python_defs(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    defs = []

    def visit(body, prefix):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([node.lineno] + [item.lineno for item in node.decorator_list])
                qual = prefix + node.name
                defs.append((start, getattr(node, "end_lineno", None) or node.lineno, node.lineno, node.name, qual))
                if isinstance(node, ast.ClassDef):
                    visit(node.body, qual + ".")
            elif isinstance(node, ast.stmt):
                for field in ("body", "orelse", "finalbody"):
                    inner = getattr(node, field, None)
                    if isinstance(inner, list):
                        visit(inner, prefix)
                for handler in getattr(node, "handlers", None) or ():
                    visit(handler.body, prefix)

    visit(tree.body, "")
    return defs


def generic_enclosing(lines, number, path):
    """(def_line, name) of the definition enclosing 1-based line `number`, by indentation."""
    if not 1 <= number <= len(lines):
        return None
    own = match_def(lines[number - 1], path)
    if own:
        return number, own
    text = lines[number - 1]
    indent = len(text) - len(text.lstrip())
    closing = text.strip().startswith(("}", "end"))
    if not text.strip():
        indent = 1 << 30
    for index in range(number - 2, -1, -1):
        raw = lines[index]
        if not raw.strip():
            continue
        depth = len(raw) - len(raw.lstrip())
        name = match_def(raw, path)
        if name and (depth < indent or (closing and depth == indent)):
            return index + 1, name
        if depth < indent:
            indent = depth
            closing = False
        if indent == 0 and not name:
            return None
    return None


def changed_lines(change):
    """New-side line numbers touched by the change, with pure-deletion anchors."""
    numbers = set()
    for new_start, new_count, removed, added in change.hunks:
        numbers.update(number for number, _ in added)
        if new_count == 0 and not any(match_def(text, change.path) for _, text in removed):
            numbers.add(new_start if new_start >= 1 else 1)
    return numbers


def file_symbols(top, change):
    """[(def_line, name, qualified name)] for the definitions the change touches."""
    if language(change.path) is None or change.status == "D":
        return []
    numbers = changed_lines(change)
    if not numbers:
        return []
    try:
        with open(os.path.join(top, change.path), "rb") as handle:
            source = handle.read().decode("utf-8", "replace")
    except OSError:
        return []
    found = {}
    defs = python_defs(source) if language(change.path) == "python" else None
    lines = source.split("\n")
    for number in sorted(numbers):
        if defs is not None:
            inside = [item for item in defs if item[0] <= number <= item[1]]
            if inside:
                best = max(inside, key=lambda item: item[0])
                found.setdefault(best[2], (best[2], best[3], best[4]))
        else:
            hit = generic_enclosing(lines, number, change.path)
            if hit:
                found.setdefault(hit[0], (hit[0], hit[1], hit[1]))
    return [found[key] for key in sorted(found)]


class Model:
    """The parsed change set."""

    def __init__(self):
        self.changes = []
        self.symbols = []  # (file, line, name, qualified)
        self.removed = []  # [file, old_line, name, moved_to]
        self.renames = []  # (old, new)
        self.added_defs = {}  # file -> set(names)
        self.removed_defs = {}  # name -> count of removed definition lines
        self.paths = set()  # every path in the diff, old and new
        self.old_paths = []  # deleted or renamed-away paths


def build_model(top, changes):
    model = Model()
    model.changes = changes
    for change in changes:
        model.paths.add(change.path)
        if change.old:
            model.paths.add(change.old)
        if change.status == "R" and change.old and change.old != change.path:
            model.renames.append((change.old, change.path))
            model.old_paths.append(change.old)
        if change.status == "D":
            model.old_paths.append(change.path)
        names = model.added_defs.setdefault(change.path, set())
        for _, _, _, added in change.hunks:
            for _, text in added:
                name = match_def(text, change.path)
                if name:
                    names.add(name)
        for line, name, qual in file_symbols(top, change):
            model.symbols.append((change.path, line, name, qual))
    for change in changes:
        own = model.added_defs.get(change.path, set())
        seen = set()
        for _, _, removed, _ in change.hunks:
            for old_line, text in removed:
                name = match_def(text, change.old or change.path)
                if not name or name in own or name in seen:
                    continue
                seen.add(name)
                moved = None
                for other, names in sorted(model.added_defs.items()):
                    if other != change.path and name in names:
                        moved = other
                        break
                model.removed.append([change.path, old_line, name, moved])
                model.removed_defs[name] = model.removed_defs.get(name, 0) + 1
    return model


# ---------------------------------------------------------------------------------------------------------------------
# graphify
class Budget:
    def __init__(self, seconds):
        self.deadline = time.monotonic() + seconds

    def left(self):
        return self.deadline - time.monotonic()


def kill_tree(proc):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def run_limited(command, cwd, env, budget):
    remaining = budget.left()
    if remaining <= 0:
        raise OverBudget()
    options = {"cwd": cwd, "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
               "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        options["start_new_session"] = True
    try:
        proc = subprocess.Popen(command, **options)
    except OSError:
        return 127, b""
    try:
        out, _ = proc.communicate(timeout=remaining)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        try:
            proc.communicate(timeout=5)
        except (subprocess.SubprocessError, OSError):
            pass
        raise OverBudget()
    return proc.returncode, out


def cache_dir(top):
    base = os.environ.get("XDG_CACHE_HOME") or os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), ".cache")
    return os.path.join(base, "optimax", "impact-brief", hashlib.sha256(top.encode("utf-8", "surrogateescape")).hexdigest()[:16])


def installed_version(binary, cwd, env, budget):
    """The version graphify reports, or None."""
    code, out = run_limited([binary, "--version"], cwd, env, budget)
    if code != 0:
        return None
    for line in reversed(out.decode("utf-8", "replace").splitlines()):
        found = re.match(r"^\s*(?:graphify\s+)?v?(\S+)\s*$", line)
        if found:
            return found.group(1)
    return None


def repo_relative(path, top):
    path = path.replace("\\", "/")
    if os.path.isabs(path) or re.match(r"^[A-Za-z]:/", path):
        try:
            relative = os.path.relpath(os.path.realpath(path), top)
        except ValueError:
            return path
        return relative.replace(os.sep, "/")
    return path[2:] if path.startswith("./") else path


def node_name(label):
    label = label.strip()
    if label.endswith("()"):
        label = label[:-2]
    return label[1:] if label.startswith(".") else label


def resolve_node(nodes, top, path, line, name):
    """The graph node id for symbol `name` defined at `path`:`line`, or None."""
    best = []
    best_line = -1
    for node in nodes:
        if not isinstance(node, dict) or repo_relative(str(node.get("source_file", "")), top) != path:
            continue
        found = LOCATION.match(str(node.get("source_location", "")))
        if not found:
            continue
        number = int(found.group(1))
        if number > line or number < best_line:
            continue
        if number > best_line:
            best, best_line = [], number
        best.append(node)
    for node in best:
        if node_name(str(node.get("label", ""))) == name and node.get("id") is not None:
            return str(node["id"])
    return None


def graph_dependents(binary, cwd, env, budget, graph_path, nodes, top, symbols):
    """({file: (line, name)}, resolved count, unresolved count); raises OverBudget."""
    found = {}
    resolved = unresolved = 0
    for path, line, name, _ in symbols[:MAX_GRAPH_QUERIES]:
        node_id = resolve_node(nodes, top, path, line, name)
        if node_id is None:
            unresolved += 1
            continue
        code, out = run_limited([binary, "affected", node_id, "--depth", "1", "--graph", graph_path], cwd, env, budget)
        if code != 0:
            unresolved += 1
            continue
        resolved += 1
        ranked = []
        for index, raw in enumerate(out.decode("utf-8", "replace").splitlines()):
            hit = AFFECTED_LINE.match(raw)
            if hit:
                ranked.append((1 if hit.group(2).startswith("import") else 0, index, hit))
        for _, _, hit in sorted(ranked, key=lambda item: item[:2]):
            target = repo_relative(hit.group(3), top)
            found.setdefault(target, (int(hit.group(4)), name))
    unresolved += max(0, len(symbols) - MAX_GRAPH_QUERIES)
    return found, resolved, unresolved


def graph_stage(top, model, mode, total_budget):
    """(status, dependents, note) where status is 'graph' or a short reason for falling back to grep."""
    if mode == "grep":
        return "forced", {}, None
    binary = shutil.which("graphify")
    if not binary:
        return "graphify missing", {}, None
    budget = Budget(total_budget)
    out_dir = cache_dir(top)
    env = dict(os.environ)
    env.update({"GRAPHIFY_OUT": out_dir, "GRAPHIFY_BACKEND": "none", "GRAPHIFY_NO_CTA": "1", "GRAPHIFY_NO_TIPS": "1"})
    try:
        version = installed_version(binary, top, env, budget)
        if version != GRAPHIFY_VERSION:
            return ("graphify %s, need %s" % (short(version, 16), GRAPHIFY_VERSION)) if version else "graphify version unknown", {}, None
        graph_path = os.path.join(out_dir, "graph.json")
        try:
            os.makedirs(out_dir, exist_ok=True)
            if os.path.exists(graph_path):
                os.remove(graph_path)
        except OSError:
            return "cache not writable", {}, None
        code, _ = run_limited([binary, "update", "."], top, env, budget)
        if code != 0:
            return "graph update failed", {}, None
        try:
            with open(graph_path, "r", encoding="utf-8") as handle:
                graph = json.load(handle)
            nodes = graph["nodes"]
            if not isinstance(nodes, list):
                raise ValueError("nodes")
        except (OSError, ValueError, KeyError, TypeError):
            return "graph unreadable", {}, None
        found, resolved, unresolved = graph_dependents(binary, top, env, budget, graph_path, nodes, top, model.symbols)
    except OverBudget:
        return "over budget", {}, None
    note = None
    if unresolved:
        note = "Graph: %d resolved, %d unresolved (text match only)" % (resolved, unresolved)
    return "graph", found, note


# ---------------------------------------------------------------------------------------------------------------------
# scoped grep and tests
def grep_hits(git, needle, whole_word):
    flags = ["-n", "-z", "-F", "-I", "--untracked"] + (["-w"] if whole_word else [])
    code, out = git.run("grep", *flags, "-e", needle, "--")
    hits = []
    if code not in (0, 1):
        return hits
    for raw in out.split(b"\n"):
        parts = raw.split(b"\0", 2)
        if len(parts) == 3 and parts[1].isdigit():
            hits.append((parts[0].decode("utf-8", "surrogateescape"), int(parts[1]),
                         parts[2].decode("utf-8", "replace")))
    return hits


def text_dependents(git, model):
    """({file: [(order, line, name)]}); only names defined exactly once are searched."""
    targets = []
    for _, _, name, _ in model.symbols:
        targets.append(name)
    for item in model.removed:
        targets.append(item[2])
    seen = set()
    ordered = []
    for name in targets:
        if name not in seen and len(name) >= MIN_NAME and not (name.startswith("__") and name.endswith("__")):
            seen.add(name)
            ordered.append(name)
    found = {}
    order = 0
    for name in ordered[:MAX_GREP_TARGETS]:
        hits = grep_hits(git, name, True)
        defined = sum(1 for path, _, text in hits if match_def(text, path) == name)
        removed_here = model.removed_defs.get(name, 0)
        if not ((defined == 1 and removed_here <= 1) or (defined == 0 and removed_here == 1)):
            continue
        if removed_here and defined == 1 and not any(
                match_def(text, path) == name and path in model.paths for path, _, text in hits):
            continue  # still defined outside the diff: not really removed
        order += 1
        for path, line, _ in hits:
            if path not in model.paths:
                found.setdefault(path, {}).setdefault(name, (order, line))
    for old in model.old_paths[:10]:
        if len(old) < MIN_NAME:
            continue
        order += 1
        for path, line, _ in grep_hits(git, old, False):
            if path not in model.paths:
                found.setdefault(path, {}).setdefault(old, (order, line))
    return found


def is_test_path(path):
    parts = path.lower().split("/")
    base = parts[-1]
    if os.path.splitext(base)[1] not in TEST_EXTENSIONS:
        return False
    if any(part in TEST_DIRS for part in parts[:-1]):
        return True
    return bool(re.match(r"^(test_.*|.*_test\..*|.*\.test\..*|.*\.spec\..*|.*_spec\..*)$", base))


def select_tests(git, model):
    code, tracked = git.text("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    candidates = sorted({p for p in tracked.split("\0") if p and is_test_path(p)}) if code == 0 else []
    if not candidates:
        return []
    stems = set()
    literals = []
    for path in sorted(model.paths):
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        if len(stem) >= 3 and stem not in GENERIC_STEMS:
            stems.add(stem)
        if len(path) >= MIN_NAME:
            literals.append(path)
    chosen = {p for p in candidates if any(stem in os.path.basename(p).lower() for stem in stems)}
    chosen.update(p for p in candidates if p in model.paths)
    if literals:
        args = []
        for literal in literals[:40]:
            args += ["-e", literal]
        code, out = git.text("grep", "-l", "-z", "-F", "-I", "--untracked", *args, "--")
        if code in (0, 1):
            wanted = set(candidates)
            chosen.update(p for p in out.split("\0") if p in wanted)
    return sorted(chosen)


# ---------------------------------------------------------------------------------------------------------------------
# rendering
def render(head, notes, sections, shown):
    lines = list(head) + list(notes)
    for (title, items, total), count in zip(sections, shown):
        if count == 0:
            lines.append("%s (%d): +%d more" % (title, total, total))
            continue
        lines.append("%s (%d):" % (title, total))
        lines.extend("  " + item for item in items[:count])
        if total > count:
            lines.append("  +%d more" % (total - count))
    return "\n".join(lines)


def fit(head, notes, short_notes, sections, cap):
    """Trim the lowest-priority lines until the whole text is within `cap` characters."""
    sections = [section for section in sections if section[2] > 0]
    shown = [len(items) for _, items, _ in sections]
    text = render(head, notes, sections, shown)
    for floor in (2, 0):  # lowest priority first; every section keeps two lines until nothing else can go
        while len(text) > cap:
            for index in range(len(sections) - 1, -1, -1):
                if shown[index] > floor:
                    shown[index] -= 1
                    break
            else:
                break
            text = render(head, notes, sections, shown)
    if len(text) > cap:
        text = render(head, short_notes, sections, shown)
    while len(text) > cap and sections:
        sections = sections[:-1]
        shown = shown[:-1]
        text = render(head, short_notes, sections, shown)
    if len(text) > cap:
        text = text[:cap - 3] + "..."
    return text


def build_sections(model, text_found, graph_found, tests):
    changed = set(model.paths)
    items = ["%s:%d %s" % (path, line, qual) for path, line, _, qual in model.symbols]
    symbols = ("Changed symbols", items[:MAX_SYMBOLS], len(items))
    removed_items = []
    for old, new in model.renames:
        removed_items.append("%s -> %s (moved)" % (old, new))
    for path, line, name, moved in model.removed:
        if moved:
            removed_items.append("%s:%d %s -> %s (moved)" % (path, line, name, moved))
        else:
            removed_items.append("%s:%d %s (removed)" % (path, line, name))
    removed = ("Removed or renamed", removed_items[:MAX_REMOVED], len(removed_items))
    merged = {}
    for path, (line, name) in graph_found.items():
        if path not in changed:
            merged[path] = {"tag": "graph-resolved", "names": [name], "line": line, "rank": 0}
    for path, names in text_found.items():
        ordered = sorted(names.items(), key=lambda item: item[1])
        entry = merged.get(path)
        if entry is None:
            merged[path] = {"tag": "text match", "names": [name for name, _ in ordered],
                            "line": ordered[0][1][1], "rank": 1}
        else:
            entry["names"].extend(name for name, _ in ordered if name not in entry["names"])
    dependents = []
    for path, entry in sorted(merged.items(), key=lambda item: (item[1]["rank"], -len(item[1]["names"]), item[0])):
        extra = len(entry["names"]) - 1
        label = entry["names"][0] + (" (+%d names)" % extra if extra else "")
        dependents.append("%s:%d %s [%s]" % (path, entry["line"], label, entry["tag"]))
    deps = ("Dependents outside the diff", dependents[:MAX_DEPENDENTS], len(dependents))
    tests_section = ("Tests to run", list(tests[:MAX_TESTS]), len(tests))
    return [symbols, removed, deps, tests_section]


def base_label(base, why):
    if why.startswith("no commits"):
        return "empty tree"
    if why.startswith(("on ", "no default", "no merge-base")):
        return "HEAD"
    return base[:7]


def not_a_repository():
    return "\n".join(["Impact brief | mode: none | static; may miss dynamic calls",
                      "Not inside a git repository, so there is no change to analyse."])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a short static impact brief of the current change.",
                                     allow_abbrev=False)
    parser.add_argument("--base", help="commit-ish to diff against (default: merge-base with the default branch)")
    parser.add_argument("--paths", nargs="+", help="limit the brief to these paths")
    parser.add_argument("--mode", choices=("auto", "graph", "grep"), default="auto")

    def cap_value(value):
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("--cap must be a whole number")
        if number < MIN_CAP:
            raise argparse.ArgumentTypeError("--cap must be at least %d" % MIN_CAP)
        return number

    parser.add_argument("--cap", type=cap_value, default=DEFAULT_CAP, help="maximum characters (default %(default)s)")
    args = parser.parse_args(argv)
    try:
        budget = float(os.environ.get(TIMEOUT_ENV, TOTAL_BUDGET))
    except ValueError:
        budget = TOTAL_BUDGET
    top = find_toplevel()
    if top is None:
        sys.stdout.write(not_a_repository() + "\n")
        return 0
    try:
        output = brief(top, args, budget)
    except Failure as error:
        sys.stderr.write(ascii_text("impact_brief: %s" % error) + "\n")
        return 2
    sys.stdout.write(ascii_text(output) + "\n")
    return 0


def brief(top, args, budget):
    git = Git(top)
    base, why = pick_base(git, args.base)
    specs = []
    invoked = os.getcwd()
    for raw in args.paths or ():
        if raw.startswith(":"):
            specs.append(raw)
            continue
        relative = os.path.relpath(os.path.join(invoked, raw), top).replace(os.sep, "/")
        if relative == ".." or relative.startswith("../"):
            raise Failure("path is outside the repository: %s" % short(raw))
        specs.append(relative)
    command = ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=all", "-M", "-U0",
               "--src-prefix=a/", "--dst-prefix=b/", base, "--"] + specs
    code, out = git.text(*command)
    changes = parse_diff(out) if code == 0 else []
    seen = {change.path for change in changes}
    changes += [change for change in untracked_changes(git, specs, top) if change.path not in seen]
    model = build_model(top, changes)
    status, graph_found, note = graph_stage(top, model, args.mode, budget) if model.symbols else (
        "forced" if args.mode == "grep" else None, {}, None)
    if status is None:
        status = "no symbols"
    use_graph = status == "graph"
    reason = "" if use_graph or status in ("forced", "no symbols") else " (%s)" % status
    head = ["Impact brief | mode: %s%s | static; may miss dynamic calls" % ("graph" if use_graph else "grep", reason),
            "Base: %s (%s)" % (base_label(base, why), why)]
    notes = []
    short_notes = []
    if status not in ("graph", "forced", "no symbols"):
        notes.append("Graph: off (%s). Install: %s" % (status, INSTALL_COMMAND))
        short_notes.append("Install: " + INSTALL_COMMAND)
    if note:
        notes.append(note)
        short_notes.append(note)
    if not changes:
        return "\n".join(head + notes + ["No changes against the base."])
    text_found = text_dependents(git, model)
    tests = select_tests(git, model)
    sections = build_sections(model, text_found, graph_found if use_graph else {}, tests)
    if not any(section[2] for section in sections):
        tail = ["Changed files: %d (no symbols, dependents or tests found)" % len(changes)]
        return fit(head + tail, notes, short_notes, [], args.cap)
    return fit(head, notes, short_notes, sections, args.cap)


if __name__ == "__main__":
    sys.exit(main())
