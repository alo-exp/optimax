"""Behaviour tests for /optimax:impact-brief (skills/impact-brief/scripts/impact_brief.py).

Every test builds a throwaway git repository, runs the script as a subprocess with a temp HOME and XDG_CACHE_HOME, and
puts a fake `graphify` (logs argv and env, returns canned output) ahead of git's own directory on PATH.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "impact-brief"
SCRIPT = SKILL / "scripts" / "impact_brief.py"
GIT = shutil.which("git")
PIN = "0.9.126"

FAKE_GRAPHIFY = '''#!%(python)s
import json, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
cfg = json.load(open(os.path.join(here, "fake.json")))
argv = sys.argv[1:]
with open(cfg["log"], "a") as log:
    log.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "env": {
        key: os.environ.get(key) for key in ("GRAPHIFY_OUT", "GRAPHIFY_BACKEND", "GRAPHIFY_NO_CTA", "GRAPHIFY_NO_TIPS")}}) + "\\n")
if argv[:1] == ["--version"]:
    sys.stderr.write("  warning: noise on stderr\\n")
    print(cfg.get("version", "graphify %(pin)s"))
    sys.exit(0)
if argv[:1] == ["update"]:
    if cfg.get("hang"):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(cfg["pidfile"], "w") as handle:
            handle.write("%%d %%d" %% (os.getpid(), child.pid))
        time.sleep(120)
    out = os.environ["GRAPHIFY_OUT"]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "graph.json"), "w") as handle:
        json.dump(cfg["graph"], handle)
    print("Code graph updated.")
    sys.exit(cfg.get("update_rc", 0))
if argv[:1] == ["affected"]:
    node = argv[1]
    if node in cfg.get("affected", {}):
        print(cfg["affected"][node])
        sys.exit(0)
    sys.stderr.write("No unique node match for " + node + "\\n")
    sys.exit(4)
sys.exit(2)
'''

FAKE_INSTALLER = '''#!%(python)s
import os, sys
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "installer.log"), "a") as log:
    log.write(os.path.basename(sys.argv[0]) + " " + " ".join(sys.argv[1:]) + "\\n")
'''


def module_constant(path, name):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("%s has no top-level literal %s" % (path, name))


class ImpactCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="impact-test-")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.cache = self.tmp / "cache"
        self.fakebin = self.tmp / "fakebin"
        self.repo = self.tmp / "repo"
        for directory in (self.home, self.cache, self.fakebin, self.repo):
            directory.mkdir()
        self.log = self.tmp / "graphify.log"
        self.env = {
            "HOME": str(self.home), "XDG_CACHE_HOME": str(self.cache), "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "PATH": os.pathsep.join([str(self.fakebin), os.path.dirname(GIT)]),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "commit.gpgsign", "false")

    # -- helpers ---------------------------------------------------------------------------------------------
    def git(self, *args, cwd=None, check=True):
        done = subprocess.run([GIT, *args], cwd=str(cwd or self.repo), env=self.env, capture_output=True, text=True)
        if check and done.returncode != 0:
            raise AssertionError("git %s failed: %s" % (" ".join(args), done.stderr))
        return done.stdout.strip()

    def write(self, relative, text, root=None):
        path = (root or self.repo) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
        return path

    def commit(self, message="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def brief(self, *args, env=None, cwd=None, timeout=120):
        run_env = dict(self.env)
        run_env.update(env or {})
        return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], cwd=str(cwd or self.repo),
                              env=run_env, capture_output=True, text=True, timeout=timeout)

    def ok(self, *args, **kwargs):
        done = self.brief(*args, **kwargs)
        self.assertEqual(done.returncode, 0, "stdout=%r stderr=%r" % (done.stdout, done.stderr))
        return done.stdout

    def fake_graphify(self, **config):
        config.setdefault("log", str(self.log))
        config.setdefault("pidfile", str(self.tmp / "pids"))
        (self.fakebin / "fake.json").write_text(json.dumps(config), encoding="utf-8")
        script = self.fakebin / "graphify"
        script.write_text(FAKE_GRAPHIFY % {"python": sys.executable, "pin": PIN}, encoding="utf-8")
        script.chmod(0o755)

    def fake_installers(self):
        for name in ("uv", "pipx", "pip", "pip3"):
            script = self.fakebin / name
            script.write_text(FAKE_INSTALLER % {"python": sys.executable}, encoding="utf-8")
            script.chmod(0o755)

    def graphify_calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def seed_pkg(self):
        self.write("pkg/a.py", """
            def helper_one(x):
                return x + 1


            class Widget:
                def render(self):
                    return helper_one(2)


            def untouched_function(y):
                return y
            """)
        self.write("pkg/b.py", """
            from pkg.a import helper_one


            def use_it():
                return helper_one(3)
            """)
        self.commit("seed")

    def section(self, out, title):
        """Lines of the section whose heading starts with `title` (up to the next heading)."""
        lines = out.splitlines()
        found = []
        capturing = False
        for line in lines:
            if line and not line.startswith(" "):
                capturing = line.startswith(title)
                continue
            if capturing:
                found.append(line.strip())
        return found


# ===================================================================================================================
class SymbolTests(ImpactCase):
    def test_def_change_lists_enclosing_symbol_file_line(self):
        self.seed_pkg()
        self.write("web/app.js", """
            function computeTotals(items) {
              return items.length;
            }

            function untouchedJs() {
              return 1;
            }
            """)
        self.commit("js")
        (self.repo / "pkg/a.py").write_text((self.repo / "pkg/a.py").read_text().replace("x + 1", "x + 2").replace(
            "helper_one(2)", "helper_one(5)"), encoding="utf-8")
        (self.repo / "web/app.js").write_text((self.repo / "web/app.js").read_text().replace("items.length", "items.length + 1"),
                                              encoding="utf-8")
        out = self.ok()
        symbols = self.section(out, "Changed symbols")
        self.assertIn("pkg/a.py:1 helper_one", symbols)
        self.assertIn("pkg/a.py:6 Widget.render", symbols)
        self.assertIn("web/app.js:1 computeTotals", symbols)
        self.assertNotIn("untouched_function", out)
        self.assertNotIn("untouchedJs", out)
        self.assertIn("static; may miss dynamic calls", out.splitlines()[0])
        self.assertIn("mode:", out.splitlines()[0])

    def test_default_base_merge_base_plus_staged_unstaged_untracked(self):
        for name in ("m", "c", "s", "u"):
            self.write("%s.py" % name, "def %s_function():\n    return 0\n" % name)
        base = self.commit("base")
        self.git("checkout", "-q", "-b", "feature")
        self.write("c.py", "def c_function():\n    return 1\n")
        self.commit("committed on the branch")
        self.git("checkout", "-q", "main")
        self.write("m.py", "def m_function():\n    return 99\n")
        self.commit("main moved on")
        self.git("checkout", "-q", "feature")
        self.write("s.py", "def s_function():\n    return 2\n")
        self.git("add", "s.py")
        self.write("u.py", "def u_function():\n    return 3\n")
        self.write("n.py", "def untracked_function():\n    return 4\n")
        out = self.ok()
        symbols = self.section(out, "Changed symbols")
        for expected in ("c.py:1 c_function", "s.py:1 s_function", "u.py:1 u_function", "n.py:1 untracked_function"):
            self.assertIn(expected, symbols)
        self.assertNotIn("m_function", out)
        self.assertIn(base[:7], out.splitlines()[1])
        self.assertIn("main", out.splitlines()[1])

    def test_on_default_branch_and_detached_head(self):
        self.write("one.py", "def first_function():\n    return 1\n")
        self.commit("one")
        self.write("two.py", "def second_function():\n    return 2\n")
        head = self.commit("two")
        self.write("one.py", "def first_function():\n    return 10\n")
        out = self.ok()
        self.assertIn("first_function", out)
        self.assertNotIn("second_function", out)  # on the default branch with no upstream the base is HEAD
        self.assertIn("HEAD", out.splitlines()[1])
        self.git("checkout", "-q", "--detach", head)
        out = self.ok()
        self.assertIn("first_function", out)
        self.assertNotIn("second_function", out)
        # With an upstream, the unpushed commit counts and the pushed one does not.
        self.git("checkout", "-q", "main")
        self.git("checkout", "-q", "--", ".")
        remote = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(remote), cwd=self.tmp)
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "-u", "origin", "main")
        self.write("three.py", "def third_function():\n    return 3\n")
        self.commit("unpushed")
        out = self.ok()
        self.assertIn("third_function", out)
        self.assertNotIn("second_function", out)
        self.assertIn("upstream", out.splitlines()[1])

    def test_unborn_head_diffs_against_the_empty_tree(self):
        self.write("fresh.py", "def fresh_function():\n    return 1\n")
        self.git("add", "fresh.py")
        self.write("loose.py", "def loose_function():\n    return 2\n")
        out = self.ok()
        self.assertIn("fresh.py:1 fresh_function", out)
        self.assertIn("loose.py:1 loose_function", out)
        self.assertIn("no commits", out.splitlines()[1].lower())

    def test_no_merge_base_falls_back_to_head_with_a_note(self):
        self.write("main.py", "def main_function():\n    return 1\n")
        self.commit("main")
        self.git("checkout", "-q", "--orphan", "other")
        self.write("other.py", "def other_function():\n    return 1\n")
        self.commit("unrelated history")
        self.write("other.py", "def other_function():\n    return 2\n")
        out = self.ok()
        self.assertIn("merge-base", out)
        self.assertIn("other_function", out)
        self.assertNotIn("main_function", out)

    def test_noprefix_config_ignored(self):
        self.seed_pkg()
        for key, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("core.quotepath", "true"),
                           ("color.ui", "always"), ("diff.external", "/nonexistent/differ"),
                           ("diff.renames", "false")):
            self.git("config", key, value)
        (self.repo / "pkg/a.py").write_text((self.repo / "pkg/a.py").read_text().replace("x + 1", "x + 3"),
                                            encoding="utf-8")
        out = self.ok()
        self.assertIn("pkg/a.py:1 helper_one", out)
        self.assertNotIn("\x1b", out)

    def test_paths_with_spaces_unicode(self):
        self.write("my dir/r\u00e9sum\u00e9 helper.py", "def unicode_path_func():\n    return 1\n")
        self.write("other/x.py", "def other_path_func():\n    return 1\n")
        self.commit("seed")
        self.write("my dir/r\u00e9sum\u00e9 helper.py", "def unicode_path_func():\n    return 2\n")
        self.write("other/x.py", "def other_path_func():\n    return 2\n")
        self.write("my dir/n\u00e4ive new.py", "def spaced_new_func():\n    return 1\n")
        out = self.ok()
        self.assertTrue(out.isascii(), out)
        self.assertIn("my dir/r\\xe9sum\\xe9 helper.py:1 unicode_path_func", out)
        self.assertIn("my dir/n\\xe4ive new.py:1 spaced_new_func", out)
        self.assertIn("other/x.py:1 other_path_func", out)
        limited = self.ok("--paths", "my dir")
        self.assertIn("unicode_path_func", limited)
        self.assertNotIn("other_path_func", limited)

    def test_binary_files_are_skipped(self):
        self.write("real.py", "def real_function():\n    return 1\n")
        (self.repo / "blob.bin").write_bytes(b"\x00\x01\x02def hidden_function():\n")
        self.commit("seed")
        (self.repo / "blob.bin").write_bytes(b"\x00\x01\x03def hidden_function():\n")
        (self.repo / "fresh.bin").write_bytes(b"\x00def fresh_hidden():\n")
        self.write("real.py", "def real_function():\n    return 2\n")
        out = self.ok()
        self.assertIn("real_function", out)
        self.assertNotIn("hidden", out)

    def test_nothing_changed_still_prints_a_brief(self):
        self.seed_pkg()
        out = self.ok()
        self.assertIn("Impact brief", out)
        self.assertIn("no changes", out.lower())

    def test_ascii_output(self):
        self.write("caf\u00e9.py", "def na\u00efve_function():\n    return 1\n")
        self.commit("seed")
        self.write("caf\u00e9.py", "def na\u00efve_function():\n    return 2\n")
        done = self.brief()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.isascii(), done.stdout)
        self.assertTrue(done.stderr.isascii(), done.stderr)
        self.assertIn("na\\xefve_function", done.stdout)


# ===================================================================================================================
class RemovedAndMovedTests(ImpactCase):
    def test_deleted_file_and_removed_def_grepped_by_old_name(self):
        self.write("lib/gone_module.py", "def vanished_function():\n    return 1\n")
        self.write("lib/keeper.py", "def keeper_function():\n    return 1\n\n\ndef removed_helper_x():\n    return 2\n")
        self.write("lib/user.py", "from lib.gone_module import vanished_function\n\nvanished_function()\n")
        self.write("lib/user2.py", "from lib.keeper import removed_helper_x\n\nremoved_helper_x()\n")
        self.write("docs.md", "See lib/gone_module.py for details.\n")
        self.commit("seed")
        (self.repo / "lib/gone_module.py").unlink()
        self.write("lib/keeper.py", "def keeper_function():\n    return 1\n")
        out = self.ok()
        removed = "\n".join(self.section(out, "Removed or renamed"))
        self.assertIn("vanished_function", removed)
        self.assertIn("removed_helper_x", removed)
        dependents = "\n".join(self.section(out, "Dependents"))
        self.assertRegex(dependents, r"lib/user\.py:\d+ vanished_function .*text match")
        self.assertRegex(dependents, r"lib/user2\.py:\d+ removed_helper_x .*text match")
        self.assertIn("docs.md", dependents)  # the deleted file's old path is grepped too
        self.assertNotIn("keeper_function", "\n".join(self.section(out, "Changed symbols")))

    def test_rename_reported_as_moved(self):
        self.write("lib/old_name.py", "def stable_name_func():\n    return 1\n\n\nclass StableThing:\n    pass\n")
        self.write("lib/source_mod.py", "def travelling_function():\n    return 1\n\n\ndef stays_put_function():\n    return 2\n")
        self.write("lib/target_mod.py", "def target_existing():\n    return 3\n")
        self.write("lib/caller.py", "from lib.source_mod import travelling_function\n\ntravelling_function()\n")
        self.commit("seed")
        self.git("mv", "lib/old_name.py", "lib/new_name.py")
        self.write("lib/source_mod.py", "def stays_put_function():\n    return 2\n")
        self.write("lib/target_mod.py", "def target_existing():\n    return 3\n\n\ndef travelling_function():\n    return 1\n")
        out = self.ok()
        removed = self.section(out, "Removed or renamed")
        self.assertTrue(any("lib/old_name.py -> lib/new_name.py" in line and "moved" in line for line in removed), removed)
        self.assertTrue(any("travelling_function" in line and "lib/source_mod.py" in line
                            and "lib/target_mod.py" in line and "moved" in line for line in removed), removed)
        # A pure file rename removes no definition: the names inside are not reported as removed.
        self.assertFalse(any("stable_name_func" in line for line in removed), removed)
        self.assertFalse(any("stays_put_function" in line for line in removed), removed)
        self.assertIn("lib/caller.py", "\n".join(self.section(out, "Dependents")))


# ===================================================================================================================
class GrepAndTestSelectionTests(ImpactCase):
    def test_grep_skips_short_and_duplicate_names(self):
        self.write("lib/defs.py", """
            def go():
                return 1


            def ping():
                return 1


            def duplicated_name():
                return 1


            def unique_target():
                return 1


            def fetch():
                return 1
            """)
        self.write("lib/other_defs.py", "def duplicated_name():\n    return 2\n")
        self.write("use_short.py", "go()\nping()\n")
        self.write("use_dup.py", "duplicated_name()\n")
        self.write("use_ok.py", "unique_target()\n")
        self.write("use_five.py", "fetch()\n")
        self.commit("seed")
        text = (self.repo / "lib/defs.py").read_text(encoding="utf-8").replace("return 1", "return 7")
        (self.repo / "lib/defs.py").write_text(text, encoding="utf-8")
        out = self.ok()
        dependents = "\n".join(self.section(out, "Dependents"))
        self.assertRegex(dependents, r"use_ok\.py:1 unique_target .*text match")
        self.assertRegex(dependents, r"use_five\.py:1 fetch .*text match")  # exactly five characters is long enough
        for skipped in ("use_short.py", "use_dup.py"):
            self.assertNotIn(skipped, out)

    def test_tests_by_stem_and_path_literal_max_8(self):
        self.write("src/widget_engine.py", "def spin_engine():\n    return 1\n")
        self.write("tests/test_widget_engine.py", "def test_a():\n    pass\n")
        self.write("tests/widget_engine_test.py", "def test_b():\n    pass\n")
        self.write("tests/test_integration.py", "PATH = 'src/widget_engine.py'\n")
        self.write("tests/test_unrelated.py", "def test_c():\n    pass\n")
        self.write("src/helper_module.py", "PATH = 'src/widget_engine.py'\n")
        self.commit("seed")
        self.write("src/widget_engine.py", "def spin_engine():\n    return 2\n")
        out = self.ok()
        tests = self.section(out, "Tests to run")
        self.assertEqual(sorted(tests), ["tests/test_integration.py", "tests/test_widget_engine.py",
                                         "tests/widget_engine_test.py"])
        for number in range(9):
            self.write("tests/test_widget_engine_%d.py" % number, "def test_n():\n    pass\n")
        self.commit("many tests")
        self.write("src/widget_engine.py", "def spin_engine():\n    return 3\n")
        tests = self.section(self.ok(), "Tests to run")
        listed = [line for line in tests if line.startswith("tests/")]
        self.assertEqual(len(listed), 8, tests)
        self.assertIn("+4 more", tests)  # 9 + 3 matches, 8 shown
        self.assertNotIn("tests/test_unrelated.py", tests)

    def test_cap_never_exceeded_with_plus_n_more(self):
        body = "\n\n".join("def changing_function_%02d():\n    return 1" % number for number in range(30))
        self.write("lib/many.py", body + "\n")
        users = "\n".join("changing_function_%02d()" % number for number in range(30))
        for number in range(14):
            self.write("callers/caller_module_%02d.py" % number, users + "\n")
        for number in range(12):
            self.write("tests/test_many_%02d.py" % number, "pass\n")
        self.commit("seed")
        (self.repo / "lib/many.py").write_text(body.replace("return 1", "return 2") + "\n", encoding="utf-8")
        wide = self.ok("--cap", "20000")
        symbols = self.section(wide, "Changed symbols")
        shown = [line for line in symbols if line.startswith("lib/many.py:")]
        self.assertEqual(len(shown), 12)
        self.assertIn("+18 more", symbols)
        self.assertIn("(30)", [line for line in wide.splitlines() if line.startswith("Changed symbols")][0])
        self.assertEqual(len([line for line in self.section(wide, "Dependents") if "text match" in line]), 10)
        self.assertEqual(len([line for line in self.section(wide, "Tests to run") if line.startswith("tests/")]), 8)
        for cap in (300, 450, 700, 1000, 1600):
            with self.subTest(cap=cap):
                out = self.ok("--cap", str(cap))
                self.assertLessEqual(len(out), cap, out)
                self.assertRegex(out, r"\+\d+ more")
                self.assertIn("Impact brief", out)
        default = self.ok()
        self.assertLessEqual(len(default), 1600)

    def test_cap_below_300_rejected(self):
        self.seed_pkg()
        for value in ("299", "0", "-5", "abc"):
            with self.subTest(value=value):
                done = self.brief("--cap", value)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")

    def test_fixed_text_never_says_safe(self):
        self.seed_pkg()
        pattern = re.compile(r"safe", re.I)
        (self.repo / "pkg/a.py").write_text((self.repo / "pkg/a.py").read_text().replace("x + 1", "x + 2"), encoding="utf-8")
        self.assertIsNone(pattern.search(self.ok()))  # grep mode, graphify missing
        self.assertIsNone(pattern.search(self.ok("--mode", "grep")))
        self.assertIsNone(pattern.search(self.ok("--mode", "graph")))
        self.fake_graphify(version="graphify 0.0.1")
        self.assertIsNone(pattern.search(self.ok()))
        self.git("checkout", "-q", "--", ".")
        self.assertIsNone(pattern.search(self.ok()))  # nothing changed
        self.assertIsNone(pattern.search(SCRIPT.read_text(encoding="utf-8")))
        self.assertIsNone(pattern.search((SKILL / "SKILL.md").read_text(encoding="utf-8")))


# ===================================================================================================================
class GraphModeTests(ImpactCase):
    def seed_graph_repo(self):
        self.write("pkg/a.py", """
            def earlier_fn():
                return 0

            def compute_total(items):
                return len(items)
            """)
        self.write("pkg/b.py", """
            from pkg.a import compute_total


            def caller_fn():
                return compute_total([1])
            """)
        self.write("pkg/c.py", "# mentions compute_total in a comment only\n")
        self.commit("seed")
        (self.repo / "pkg/a.py").write_text((self.repo / "pkg/a.py").read_text().replace("len(items)", "len(items) + 1"),
                                            encoding="utf-8")

    def graph(self, label="compute_total()", location="L4", extra_nodes=()):
        nodes = [
            {"id": "pkg_a_earlier_fn", "label": "earlier_fn()", "source_file": str(self.repo / "pkg/a.py"),
             "source_location": "L1"},
            {"id": "node_17", "label": label, "source_file": str(self.repo / "pkg/a.py"), "source_location": location},
            {"id": "pkg_b_caller_fn", "label": "caller_fn()", "source_file": "pkg/b.py", "source_location": "L4"},
        ]
        nodes.extend(extra_nodes)
        return {"directed": True, "nodes": nodes, "links": []}

    AFFECTED = ("Affected nodes for compute_total()\nRelations: calls, imports\nDepth: 1\n"
                "- caller_fn() [calls] pkg/b.py:L5\n- b.py [imports] pkg/b.py:L1")

    def test_graph_mode_fake_logs_env_argv(self):
        self.seed_graph_repo()
        self.fake_graphify(graph=self.graph(), affected={"node_17": self.AFFECTED})
        out = self.ok()
        self.assertIn("mode: graph", out.splitlines()[0])
        dependents = "\n".join(self.section(out, "Dependents"))
        self.assertRegex(dependents, r"pkg/b\.py:5 compute_total .*graph-resolved")
        self.assertRegex(dependents, r"pkg/c\.py:1 compute_total .*text match")  # the scoped grep still runs
        calls = self.graphify_calls()
        self.assertEqual(calls[0]["argv"], ["--version"])
        update = [call for call in calls if call["argv"][:1] == ["update"]]
        self.assertEqual(len(update), 1)
        self.assertEqual(update[0]["argv"], ["update", "."])
        self.assertEqual(os.path.realpath(update[0]["cwd"]), str(self.repo))
        expected = self.cache / "optimax" / "impact-brief" / hashlib.sha256(str(self.repo).encode()).hexdigest()[:16]
        for call in calls:
            if call["argv"][:1] == ["--version"]:
                continue
            graph_out = Path(call["env"]["GRAPHIFY_OUT"])
            self.assertEqual(graph_out, expected)
            self.assertNotIn(str(self.repo), str(graph_out))
            self.assertEqual(call["env"]["GRAPHIFY_BACKEND"], "none")
            self.assertEqual(call["env"]["GRAPHIFY_NO_CTA"], "1")
            self.assertEqual(call["env"]["GRAPHIFY_NO_TIPS"], "1")
        affected = [call["argv"] for call in calls if call["argv"][:1] == ["affected"]]
        self.assertEqual(affected, [["affected", "node_17", "--depth", "1", "--graph", str(expected / "graph.json")]])
        for call in calls:
            self.assertNotIn("compute_total()", call["argv"])
            self.assertNotIn("compute_total", call["argv"])

    def test_label_mismatch_falls_back_to_text_match(self):
        self.seed_graph_repo()
        # The node nearest the def line is called something else, so it must not be queried.
        self.fake_graphify(graph=self.graph(label="renamed_elsewhere()"), affected={"node_17": self.AFFECTED})
        out = self.ok()
        self.assertEqual([c for c in self.graphify_calls() if c["argv"][:1] == ["affected"]], [])
        dependents = "\n".join(self.section(out, "Dependents"))
        self.assertRegex(dependents, r"pkg/b\.py:\d+ compute_total .*text match")
        self.assertNotIn("graph-resolved", dependents)

    def test_node_after_the_def_line_is_not_used(self):
        self.seed_graph_repo()
        # largest source_location <= def line is earlier_fn (L1), whose label does not match
        self.fake_graphify(graph=self.graph(location="L9"), affected={"node_17": self.AFFECTED})
        out = self.ok()
        self.assertEqual([c for c in self.graphify_calls() if c["argv"][:1] == ["affected"]], [])
        self.assertRegex("\n".join(self.section(out, "Dependents")), r"pkg/b\.py:\d+ compute_total .*text match")

    def test_exit_4_is_unresolved(self):
        self.seed_graph_repo()
        self.fake_graphify(graph=self.graph(), affected={})  # every affected call exits 4
        done = self.brief()
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = [c["argv"] for c in self.graphify_calls() if c["argv"][:1] == ["affected"]]
        self.assertEqual(len(calls), 1)
        self.assertIn("unresolved", done.stdout)
        dependents = "\n".join(self.section(done.stdout, "Dependents"))
        self.assertRegex(dependents, r"pkg/b\.py:\d+ compute_total .*text match")
        self.assertNotIn("graph-resolved", dependents)

    def test_wrong_or_missing_version_degrades_prints_install_never_installs(self):
        self.seed_graph_repo()
        self.fake_installers()
        install = "uv tool install graphifyy==%s" % PIN
        self.fake_graphify(version="graphify 0.9.124", graph=self.graph(), affected={"node_17": self.AFFECTED})
        for args in ((), ("--mode", "graph")):
            with self.subTest(case="wrong version", args=args):
                out = self.ok(*args)
                self.assertIn("mode: grep", out.splitlines()[0])
                self.assertIn(install, out)
                self.assertRegex("\n".join(self.section(out, "Dependents")), r"pkg/b\.py:\d+ compute_total .*text match")
        self.assertTrue(all(call["argv"] == ["--version"] for call in self.graphify_calls()), self.graphify_calls())
        # a longer version string that merely starts with the pin is also a mismatch
        self.fake_graphify(version="graphify %s1" % PIN, graph=self.graph())
        self.assertIn(install, self.ok())
        # forced grep mode never even asks graphify
        self.log.unlink()
        self.fake_graphify(graph=self.graph(), affected={"node_17": self.AFFECTED})
        out = self.ok("--mode", "grep")
        self.assertIn("mode: grep", out.splitlines()[0])
        self.assertEqual(self.graphify_calls(), [])
        # missing graphify
        (self.fakebin / "graphify").unlink()
        if shutil.which("graphify", path=self.env["PATH"]):
            self.skipTest("a graphify binary lives next to git on this machine")
        out = self.ok()
        self.assertIn("mode: grep", out.splitlines()[0])
        self.assertIn(install, out)
        self.assertIn("missing", out)
        installer_log = self.fakebin / "installer.log"
        self.assertFalse(installer_log.exists(), installer_log.read_text() if installer_log.exists() else "")

    def test_timeout_kills_group_within_budget(self):
        self.seed_graph_repo()
        self.fake_graphify(hang=True, graph=self.graph())
        started = time.monotonic()
        done = self.brief(env={"OPTIMAX_IMPACT_TIMEOUT": "2"}, timeout=60)
        elapsed = time.monotonic() - started
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLess(elapsed, 20)
        self.assertIn("mode: grep", done.stdout.splitlines()[0])
        self.assertIn("over budget", done.stdout)
        self.assertRegex("\n".join(self.section(done.stdout, "Dependents")), r"pkg/b\.py:\d+ compute_total .*text match")
        pids = [int(value) for value in (self.tmp / "pids").read_text().split()]
        self.assertEqual(len(pids), 2)
        deadline = time.monotonic() + 5
        alive = list(pids)
        while alive and time.monotonic() < deadline:
            alive = [pid for pid in alive if self._alive(pid)]
            time.sleep(0.1)
        self.assertEqual(alive, [], "the whole process group must be killed")

    @staticmethod
    def _alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        # a zombie still answers signal 0; ps says Z
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(state) and not state.startswith("Z")


# ===================================================================================================================
class SafetyAndPackagingTests(ImpactCase):
    def snapshot(self):
        status = self.git("status", "--porcelain", "--ignored")  # may refresh the index, so do it before hashing it
        listing = sorted(str(p.relative_to(self.repo)) for p in self.repo.rglob("*") if ".git" not in p.relative_to(self.repo).parts[:1])
        index = (self.repo / ".git" / "index").read_bytes()
        return listing, hashlib.sha256(index).hexdigest(), status

    def test_repo_left_clean(self):
        self.write("pkg/a.py", "def compute_total(items):\n    return len(items)\n")
        self.write("pkg/b.py", "from pkg.a import compute_total\ncompute_total([1])\n")
        self.commit("seed")
        self.write("pkg/a.py", "def compute_total(items):\n    return len(items) + 1\n")
        self.write("pkg/new.py", "def brand_new_function():\n    return 1\n")
        before = self.snapshot()
        self.ok()
        self.assertEqual(self.snapshot(), before)
        graph = {"nodes": [{"id": "n1", "label": "compute_total()", "source_file": "pkg/a.py", "source_location": "L1"}],
                 "links": []}
        self.fake_graphify(graph=graph, affected={"n1": "- caller() [calls] pkg/b.py:L2"})
        out = self.ok()
        self.assertIn("mode: graph", out.splitlines()[0])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.repo / "graphify-out").exists())
        self.assertTrue(any(self.cache.rglob("graph.json")))

    def test_shell_metachar_base_rejected(self):
        self.seed_pkg()
        for base in ("$(touch pwned)", "main; touch pwned", "`touch pwned`", "HEAD~1 --evil", "nosuchref", "-x",
                     "--output=pwned", "main|touch pwned"):
            with self.subTest(base=base):
                done = self.brief("--base=%s" % base)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
                self.assertTrue(done.stderr.strip())
        self.assertFalse((self.repo / "pwned").exists())
        self.assertFalse((Path.cwd() / "pwned").exists())

    def test_valid_base_is_used(self):
        self.write("one.py", "def first_function():\n    return 1\n")
        first = self.commit("one")
        self.write("two.py", "def second_function():\n    return 1\n")
        self.commit("two")
        out = self.ok("--base", first)
        self.assertIn("second_function", out)
        self.assertNotIn("first_function", out)
        self.assertIn(first[:7], out.splitlines()[1])

    def test_version_pin_matches_stack_knowledge(self):
        pin = module_constant(SCRIPT, "GRAPHIFY_VERSION")
        self.assertEqual(pin, PIN)
        self.assertEqual(pin, module_constant(ROOT / "skills/context-stack/scripts/stack_knowledge.py", "GRAPHIFY_VERSION"))

    def test_frontmatter_and_openai_yaml_disable_implicit(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        lines = text.split("\n")
        self.assertEqual(lines[0], "---")
        end = lines.index("---", 1)
        header = lines[1:end]
        fields = dict(line.split(": ", 1) for line in header)
        self.assertEqual(set(fields), {"name", "description", "disable-model-invocation"})
        self.assertEqual(fields["name"], "impact-brief")
        self.assertEqual(fields["disable-model-invocation"], "true")
        self.assertTrue(fields["description"].strip())
        body = [line for line in lines[end + 1:] if line.strip()]
        self.assertLessEqual(len(body), 16)
        bangs = [line for line in body if line.startswith("!") or "!`" in line]
        self.assertEqual(len(bangs), 1)
        self.assertIn('python3 -I -B "${CLAUDE_SKILL_DIR}/scripts/impact_brief.py"', bangs[0])
        self.assertNotIn("$ARGUMENTS", text)
        self.assertIn("single-quoted", text)
        self.assertIn("Codex", text)
        yaml = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        for key in ("display_name:", "short_description:", "default_prompt:"):
            self.assertIn(key, yaml)
        self.assertIn("$impact-brief", yaml)
        self.assertRegex(yaml, r"(?m)^policy:\n  allow_implicit_invocation: false$")

    def test_not_referenced_by_review_ladder(self):
        offenders = []
        for directory in ("skills/review-ladder", "skills/optimax", "agents", "hooks"):
            for path in (ROOT / directory).rglob("*"):
                if path.is_file() and "__pycache__" not in path.parts:
                    data = path.read_text(encoding="utf-8", errors="replace")
                    if "impact-brief" in data or "impact_brief" in data:
                        offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [])

    def test_script_sets_no_bytecode_flag_and_has_a_main_guard(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertRegex(source, r"(?m)^sys\.dont_write_bytecode = True\b")
        self.assertRegex(source, r'(?m)^if __name__ == "__main__":')


if __name__ == "__main__":
    unittest.main()
