"""Optimax 0.7.7 settings check: which Claude Code cost settings differ from the recommended values.

`check(env, home, project_root)` reads the EFFECTIVE settings, the way Claude Code layers them: the user file
(`~/.claude/settings.json`, or `$CLAUDE_CONFIG_DIR/settings.json`), then the project's `.claude/settings.json`, then
its `.claude/settings.local.json`; a later layer wins. An environment variable wins over every file where Claude Code
has one (`CLAUDE_CODE_AUTO_COMPACT_WINDOW` for autoCompactWindow; bashOutputMaxChars has none and comes from the
settings files only: `BASH_MAX_OUTPUT_LENGTH` sizes the read-back window, not the inline Bash output cap),
and a settings file's own `env` block counts as environment below the real one.

Each finding is a dict: key, current, recommended, source (user, project, local, env or default), why (one line),
fix (one shell command that is printed, never run, or None) and note (plain text when there is no command, else None).
Fixes write user settings only (PLAN W6): a settings fix loads the user file, keeps a `.bak` copy of it (only when
none exists, so the oldest pre-fix state is kept), sets the one key and writes the file back. A value that comes from
the project or local file, or from a settings file's `env` block, gets a note naming the file and the key instead. Nothing here
writes, spawns or uses the network; a settings file that exists but cannot be read (oversize, not a regular file,
not a JSON object) means no settings finding at all, because the effective values are then unknown.

`promptCacheTtl` (the main thread) is never checked: the main thread keeps its 1h cache. Only the subagent TTL is.

`python3 -I -B settings_check.py [--root DIR]` prints the findings as JSON. Standard library only; Python 3.9+.
"""
import json
import math
import os
from pathlib import Path
import shlex
import stat
import sys
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

SETTINGS_LIMIT = 1024 * 1024
AGENT_NAME = "general-purpose"
AGENT_KEY = "agents/general-purpose.md"
AGENT_TEXT = (
    "---\n"
    "name: general-purpose\n"
    "description: General-purpose agent for research, code search and multi-step tasks.\n"
    "tools: Read, Edit, Write, Grep, Glob, Bash, WebFetch, WebSearch, mcp__graphify__*, mcp__leanctx__*, "
    "mcp__agentmemory__*\n"
    "maxTurns: 200\n"
    "autoCompactWindow: 150000\n"
    "---\n"
    "\n"
    "Do the task in the brief and nothing else. Keep reads ranged and batch independent calls. Finish with a short "
    "report: what changed, the evidence, and any open doubts.\n")

# (key, recommended, default when unset, environment variable, why)
_CHECKS = (
    ("subagentPromptCacheTtl", "5m", "1h", None,
     "subagent prompt-cache writes at 1h cost 2x input (1.6x a 5-minute write), and subagents rarely reuse a prefix "
     "after 5 minutes: "
     "5m nets about 3% (the main thread keeps 1h)"),
    ("autoCompactWindow", 200000, "auto", "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
     "a larger window lets every turn re-read a huge context; compaction fires about 23k below the value, so "
     "200000 compacts near 177k"),
    ("bashOutputMaxChars", 10000, 30000, None,
     "every Bash output stays in context for the rest of the session; 10000 characters keeps tails readable"),
    ("skillListingBudgetFraction", 0.005, 0.01, None,
     "the skill listing is sent with every request; half the default budget keeps it short"),
    ("skillListingMaxDescChars", 300, 1536, None,
     "long skill descriptions are sent with every request; 300 characters is enough to route"),
)
_AGENT_WHY = ("without a user general-purpose agent, a generic subagent gets every tool and an 80k+ token prefix; "
              "this file caps its tools and turns")
_SET_PROGRAM = ('import json,os,shutil,sys;p,k,v=sys.argv[1],sys.argv[2],json.loads(sys.argv[3]);'
                'e=os.path.exists(p);e and not os.path.exists(p+".bak") and shutil.copy2(p,p+".bak");os.makedirs(os.path.dirname(p),exist_ok=True);'
                'd=json.load(open(p,encoding="utf-8-sig")) if e else {};d[k]=v;'
                'open(p,"w",encoding="utf-8").write(json.dumps(d,indent=2)+"\\n")')
_AGENT_PROGRAM = ('import json,os,sys;p=sys.argv[1];os.makedirs(os.path.dirname(p),exist_ok=True);'
                  'os.path.exists(p) or open(p,"x",encoding="utf-8").write(json.loads(sys.argv[2]))')


class _Unreadable(Exception):
    pass


def _read_settings(path):
    """The JSON object in `path`; {} when the file does not exist; _Unreadable on any other doubt."""
    nonblock = getattr(os, "O_NONBLOCK", 0)  # a FIFO must not block before the regular-file check
    try:
        with open(path, "rb", opener=lambda name, flags: os.open(name, flags | nonblock)) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise _Unreadable
            raw = stream.read(SETTINGS_LIMIT + 1)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except (OSError, ValueError):
        raise _Unreadable from None
    if len(raw) > SETTINGS_LIMIT:
        raise _Unreadable
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise _Unreadable from None
    if not isinstance(data, dict):
        raise _Unreadable
    return data


def _config_dir(env, home):
    configured = env.get("CLAUDE_CONFIG_DIR") if env else None
    if isinstance(configured, str) and configured and os.path.isabs(configured):
        return Path(configured)
    return Path(home) / ".claude" if home is not None else None


def _layers(env, home, project_root):
    """[(source, path)] in increasing precedence."""
    layers = []
    config = _config_dir(env, home)
    if config is not None:
        layers.append(("user", config / "settings.json"))
    if project_root is not None:
        claude = Path(project_root) / ".claude"
        layers += [("project", claude / "settings.json"), ("local", claude / "settings.local.json")]
    return layers


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _env_number(text):
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return int(text.strip())
    except ValueError:
        try:
            return float(text.strip())
        except ValueError:
            return None


class _Invalid(str):
    """A non-finite number (inf, -inf, nan) shown as text: it is flagged as invalid, never emitted as JSON Infinity."""


def _finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        return _Invalid("invalid ({})".format(value))
    return value


def _off(key, value, recommended):
    """True, False, or None when the value cannot be judged (junk is never flagged; a non-finite number is)."""
    if key == "subagentPromptCacheTtl":
        return value == "1h" if isinstance(value, str) else None
    if isinstance(value, _Invalid):
        return True
    if key == "autoCompactWindow" and value == "auto":
        return True
    number = _number(value)
    if number is None:
        return None
    limit = 15000 if key == "bashOutputMaxChars" else recommended
    return number > limit


def _set_command(path, key, value):
    return "python3 -I -c {} {} {} {}".format(shlex.quote(_SET_PROGRAM), shlex.quote(str(path)), shlex.quote(key),
                                           shlex.quote(json.dumps(value)))


def _agent_finding(env, home, project_root):
    config = _config_dir(env, home)
    if config is None:
        return None
    candidates = [config / "agents" / (AGENT_NAME + ".md")]
    if project_root is not None:
        candidates.append(Path(project_root) / ".claude" / "agents" / (AGENT_NAME + ".md"))
    for path in candidates:
        try:
            os.stat(path)
            return None  # present (a user or a project override)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, ValueError):
            return None  # unreadable: no finding
    path = candidates[0]
    fix = "python3 -I -c {} {} {}".format(shlex.quote(_AGENT_PROGRAM), shlex.quote(str(path)),
                                       shlex.quote(json.dumps(AGENT_TEXT)))
    return dict(key=AGENT_KEY, current="absent", recommended="present", source="default", why=_AGENT_WHY,
                fix=fix, note=None, path=str(path), content=AGENT_TEXT)


def check(env, home, project_root):
    """The findings for the effective settings (see the module text). Never raises, never writes."""
    try:
        env = env if env is not None else {}
        findings = []
        try:
            merged, sources, settings_env, env_paths, user_path = {}, {}, {}, {}, None
            for source, path in _layers(env, home, project_root):
                data = _read_settings(path)
                if source == "user":
                    user_path = path
                block = data.get("env")
                if isinstance(block, dict):
                    settings_env.update(block)
                    env_paths.update((name, path) for name in block)
                for key, value in data.items():
                    merged[key] = value
                    sources[key] = (source, path)
        except _Unreadable:
            merged = None
        if merged is not None:
            for key, recommended, default, variable, why in _CHECKS:
                value, source, path = default, "default", user_path
                if key in merged:
                    value, (source, path) = merged[key], sources[key]
                env_value, env_path = None, None
                if variable:
                    env_value = _env_number(env.get(variable))
                    if env_value is None:
                        env_value = _env_number(settings_env.get(variable))
                        env_path = env_paths.get(variable) if env_value is not None else None
                if env_value is not None:
                    value, source = env_value, "env"
                value = _finite(value)  # an env or settings value of inf or nan is reported as invalid
                flagged = _off(key, value, recommended)
                if not flagged:
                    continue
                fix, note = None, None
                if source == "env" and env_path is not None:
                    note = ("remove the {} entry from the env block in {}; then this check reads {} from the settings "
                            "files").format(variable, env_path, key)
                elif source == "env":
                    fix = "export {}={}  # or unset it and set {} in settings.json".format(variable, recommended, key)
                elif source in ("project", "local"):
                    note = ("{} is set in {}: change it to {} there yourself, or remove it; Optimax prints fix "
                            "commands for user settings only").format(key, path, json.dumps(recommended))
                elif path is None:
                    continue
                else:
                    fix = _set_command(path, key, recommended)
                current = value if source != "default" else "unset (default {})".format(default)
                findings.append(dict(key=key, current=current, recommended=recommended, source=source, why=why,
                                     fix=fix, note=note))
        agent = _agent_finding(env, home, project_root)
        if agent:
            findings.append(agent)
        return findings
    except Exception:
        return []


def summary_line(findings, script, root=None):
    """The one SessionStart line for `findings`, or None when there are none. `script` and `root` (the project, so a
    run from a subdirectory still reads the project layers) are shell words, already quoted by the caller."""
    if not findings:
        return None
    count = len(findings)
    command = script if root is None else "{} --root {}".format(script, root)
    return ("Optimax settings check: {} cost setting{} {} from recommended ({}); run `python3 -I -B {}` for the "
            "fixes (printed, never run).").format(count, "" if count == 1 else "s", "differs" if count == 1 else
                                                  "differ", ", ".join(f["key"] for f in findings), command)


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="Print the Claude Code cost settings that differ from Optimax's "
                                                 "recommended values, with the fix for each (never run).")
    parser.add_argument("--root", help="project root (default: $CLAUDE_PROJECT_DIR or the current directory)")
    args = parser.parse_args(argv)
    root = args.root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        home = Path.home()
    except (RuntimeError, KeyError, OSError):
        home = None
    findings = check(os.environ, home, root)
    print(json.dumps({"findings": findings, "note": "Optimax never runs these fixes: copy the ones you want. A "
                      "settings fix edits your user settings only and keeps a .bak copy of the file the first time."}, indent=2,
                     allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
