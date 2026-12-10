"""Opt-in team knowledge (0.7.7): a CI workflow builds the Graphify knowledge map of a repository for people.

Agents never load Graphify: no MCP server, skill, hook or routing line (measured: about 12k tokens per request and
no saving). Instead `stack.py knowledge` writes `.github/workflows/optimax-knowledge.yml`. On every push to the
default branch it installs the pinned Graphify CLI and builds the map from code only, deterministically and without
an LLM: `graphify extract . --code-only` (local AST), then `graphify cluster-only . --no-label`, which writes
GRAPH_REPORT.md, graph.html and graph.json. A floor check fails the job when graph.json has fewer than NODE_FLOOR
nodes. The files are kept where the team can open them:

- ``branch`` (default): one commit, replaced each run, on the ``optimax-knowledge`` branch. Main's history never
  grows and no working tree holds the files unless someone checks the branch out.
- ``main``: a commit to ``docs/knowledge/`` on the default branch (``[skip ci]``). Easier to find, but every update
  adds the changed files to the history.

The folders that hold a local copy are listed in ``.ignore`` (read by ripgrep, so Claude Code's Grep and Glob skip
them) and ``.gitignore``. With ``--pointer`` one short line goes into an existing CLAUDE.md or AGENTS.md; no
instruction file is created and nothing else is written. Pure standard library; no network, no subprocess.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

WORKFLOW_NAME = "optimax-knowledge.yml"
BRANCH = "optimax-knowledge"
LOCAL_DIR = ".optimax/knowledge"  # where `git worktree add` puts the branch locally (ignored by git and agents)
MAIN_DIR = "docs/knowledge"
GRAPHIFY_OUT = "graphify-out"  # where graphify writes the map (graph.json, GRAPH_REPORT.md, graph.html)
GRAPHIFY_VERSION = "0.9.126"
NODE_FLOOR = 50  # the job fails below this many nodes in graph.json: an empty or broken build is not published
STORES = ("branch", "main")
INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md")
HEADER = "# Written by Optimax (`stack.py knowledge`)."


def pointer_line(store: str = "branch") -> str:
    """The one line an instruction file may carry: where the map is, and that it is not for routine context."""
    where = ("the `%s` branch" % BRANCH) if store == "branch" else ("`%s/`" % MAIN_DIR)
    return ("Team knowledge map: GRAPH_REPORT.md on %s (built by CI); read it only when asked about the overall "
            "architecture." % where)


POINTER_LINE = pointer_line("branch")

_TEMPLATE = """{header} It builds the Graphify knowledge map of this
# repository for people (GRAPH_REPORT.md, graph.html, and graph.json for `graphify query`); agents never load it.
# The map is code only and deterministic (local AST, no API cost). The workflow reads no API key or secret.
name: Optimax knowledge map

on:
  push:
    branches: [{branch}]
{paths_ignore}  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: optimax-knowledge
  cancel-in-progress: true

jobs:
  map:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    permissions:
      contents: write
    steps:
      - name: Check out source
        uses: actions/checkout@v4
        with:
          persist-credentials: false
      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: Restore the previous map (only changed files are processed again)
        uses: actions/cache@v4
        with:
          path: {out}
          key: optimax-knowledge-${{{{ github.sha }}}}
          restore-keys: optimax-knowledge-
      - name: Install the Graphify CLI
        run: python -m pip install --disable-pip-version-check "graphifyy=={version}"
      - name: Build the map
        env:
          GRAPHIFY_NO_CTA: "1"
          GRAPHIFY_NO_TIPS: "1"
          GRAPHIFY_BACKEND: "none"
        run: |
          graphify extract . --code-only --exclude 'tests/**' --exclude 'site/tests/**'
          graphify cluster-only . --no-label
      - name: Check the node-count floor
        run: |
          python3 -c '
          import json, sys
          path, floor = "{out}/graph.json", {floor}
          try:
              with open(path, encoding="utf-8") as handle:
                  nodes = len(json.load(handle)["nodes"])
          except OSError as exc:
              sys.exit("%s is missing or unreadable (%s): graphify wrote no map" % (path, exc))
          except (ValueError, KeyError, TypeError) as exc:
              sys.exit("%s is not a graphify graph with a nodes list (%s)" % (path, exc))
          if nodes < floor:
              sys.exit("%s has %d nodes, below the floor of %d" % (path, nodes, floor))
          print("%s: %d nodes (floor %d)" % (path, nodes, floor))
          '
      - name: {publish_name}
        env:
          TOKEN: ${{{{ github.token }}}}
        run: |
{publish}"""

_PUBLISH_BRANCH = """          set -eu
          dest="$RUNNER_TEMP/knowledge"
          rm -rf "$dest"
          mkdir -p "$dest"
          for f in GRAPH_REPORT.md graph.html graph.json; do
            if [ -f "{out}/$f" ]; then cp "{out}/$f" "$dest/"; fi
          done
          printf 'Graphify knowledge map of %s at %s, built by the Optimax knowledge workflow.\\nOpen graph.html in a browser; read GRAPH_REPORT.md for the summary.\\n' "$GITHUB_REPOSITORY" "$GITHUB_SHA" > "$dest/README.md"
          cd "$dest"
          git init -q
          git checkout -q --orphan {target}
          git add -A
          git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" commit -q -m "Knowledge map for $GITHUB_SHA"
          git push -q --force "https://x-access-token:${{TOKEN}}@${{GITHUB_SERVER_URL#https://}}/${{GITHUB_REPOSITORY}}.git" HEAD:refs/heads/{target}
"""

_PUBLISH_MAIN = """          set -eu
          mkdir -p {main_dir}
          for f in GRAPH_REPORT.md graph.html graph.json; do
            if [ -f "{out}/$f" ]; then cp "{out}/$f" {main_dir}/; fi
          done
          git add {main_dir}
          if git diff --cached --quiet; then exit 0; fi
          git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" commit -q -m "Update the knowledge map [skip ci]"
          git push -q "https://x-access-token:${{TOKEN}}@${{GITHUB_SERVER_URL#https://}}/${{GITHUB_REPOSITORY}}.git" HEAD:refs/heads/{branch}
"""


def render_workflow(branch: str = "main", store: str = "branch") -> str:
    """The workflow text for the default ``branch`` and the chosen ``store`` (``branch`` or ``main``)."""
    if store not in STORES:
        raise ValueError("store must be one of %s" % ", ".join(STORES))
    if store == "branch":
        publish = _PUBLISH_BRANCH.format(out=GRAPHIFY_OUT, target=BRANCH)
        publish_name = "Publish to the %s branch (one commit, replaced each run)" % BRANCH
        paths_ignore = ""
    else:
        publish = _PUBLISH_MAIN.format(out=GRAPHIFY_OUT, main_dir=MAIN_DIR, branch=branch)
        publish_name = "Commit the map to %s/" % MAIN_DIR
        paths_ignore = "    paths-ignore:\n      - '%s/**'\n" % MAIN_DIR
    return _TEMPLATE.format(header=HEADER, branch=branch, paths_ignore=paths_ignore, out=GRAPHIFY_OUT,
                            version=GRAPHIFY_VERSION, floor=NODE_FLOOR, publish_name=publish_name, publish=publish)


def ignore_entries(store: str) -> Dict[str, List[str]]:
    """The lines each ignore file needs: ``.ignore`` hides local copies from agent search, ``.gitignore`` keeps them
    out of commits, ``.graphifyignore`` keeps a committed map out of the next map."""
    entries = {".ignore": [LOCAL_DIR + "/", GRAPHIFY_OUT + "/"], ".gitignore": [LOCAL_DIR + "/", GRAPHIFY_OUT + "/"]}
    if store == "main":
        entries[".ignore"].append(MAIN_DIR + "/")
        entries[".graphifyignore"] = [MAIN_DIR + "/"]
    return entries


def with_lines(text: Optional[str], lines: List[str]) -> Optional[str]:
    """``text`` with each of ``lines`` appended unless a line already equals it; None when nothing changes."""
    current = text or ""
    present = {line.strip() for line in current.splitlines()}
    missing = [line for line in lines if line not in present]
    if not missing:
        return None
    if current and not current.endswith("\n"):
        current += "\n"
    return current + "".join(line + "\n" for line in missing)


def default_branch(root: Path) -> str:
    """The remote's default branch as git records it (``.git/refs/remotes/origin/HEAD``), else ``main``."""
    try:
        head = (Path(root) / ".git" / "refs" / "remotes" / "origin" / "HEAD").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return "main"
    prefix = "ref: refs/remotes/origin/"
    name = head[len(prefix):] if head.startswith(prefix) else ""
    return name if name and all(ch.isalnum() or ch in "-_./" for ch in name) else "main"


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def plan(root: Path, branch: str, store: str, pointer: bool) -> Dict[str, object]:
    """Every file change `knowledge` would make under ``root``: ``changes`` (path, before, after, description),
    ``conflicts`` (a workflow that differs from Optimax's and is never overwritten) and ``notes``."""
    root = Path(root)
    changes = []  # type: List[Dict[str, Optional[str]]]
    conflicts = []  # type: List[str]
    notes = []  # type: List[str]
    workflow = root / ".github" / "workflows" / WORKFLOW_NAME
    wanted = render_workflow(branch, store)
    current = _read(workflow)
    if current is None:
        changes.append({"path": str(workflow), "before": None, "after": wanted,
                        "description": "add the CI workflow that builds the Graphify knowledge map (%s store)" % store})
    elif current != wanted:
        if current.startswith(HEADER):
            changes.append({"path": str(workflow), "before": current, "after": wanted,
                            "description": "update Optimax's knowledge workflow"})
        else:
            conflicts.append("%s exists and was not written by Optimax; it is left as it is (remove or rename it to "
                             "let Optimax write its workflow)" % workflow)
    for name, lines in ignore_entries(store).items():
        path = root / name
        before = _read(path)
        after = with_lines(before, lines)
        if after is not None:
            changes.append({"path": str(path), "before": before, "after": after,
                            "description": "list %s in %s" % (", ".join(lines), name)})
    if pointer:
        line = pointer_line(store)
        found = False
        for name in INSTRUCTION_FILES:
            path = root / name
            before = _read(path)
            if before is None:
                continue
            found = True
            after = with_lines(before, [line])
            if after is not None:
                changes.append({"path": str(path), "before": before, "after": after,
                                "description": "add one pointer line to %s" % name})
        if not found:
            notes.append("no CLAUDE.md or AGENTS.md in %s: no pointer line was added (none is created)" % root)
    if store == "branch":
        notes.append("open the map on GitHub (branch %s), or locally: git fetch origin %s && git worktree add %s %s"
                     % (BRANCH, BRANCH, LOCAL_DIR, BRANCH))
    else:
        notes.append("the map is committed to %s/ after each push; each update adds the changed files to the history"
                     % MAIN_DIR)
    return {"changes": changes, "conflicts": conflicts, "notes": notes, "workflow": str(workflow)}
