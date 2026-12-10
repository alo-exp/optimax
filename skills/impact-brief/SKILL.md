---
name: impact-brief
description: Print a short static impact brief of the current change, listing changed symbols, removed definitions, dependents and tests to run. Explicit use only.
disable-model-invocation: true
---

# Impact Brief

Show the user a static impact brief of the working tree against its base. Arguments, if any: `[base] [paths...]`. Invoke it as `/optimax:impact-brief` in Claude Code and `$impact-brief` in Codex.

!`python3 -I -B "${CLAUDE_SKILL_DIR}/scripts/impact_brief.py"`

- Claude Code runs the line above with no arguments. If the user gave arguments, run `scripts/impact_brief.py` again through the shell, with each argument individually single-quoted: `--base '<base>'` for a base, then `--paths '<path>' ...` for paths.
- Codex does not run the dynamic line above: run `python3 -I -B scripts/impact_brief.py` from this skill's directory yourself, with the same quoted arguments.
- Print the brief as it is and add nothing. It is static and can miss dynamic calls; it reads the repository and installs nothing.
- Without the pinned Graphify it falls back to a scoped text search and prints the install command; run that command only if the user asks.
