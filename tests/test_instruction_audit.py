"""Observable instruction audit behavior and safety boundaries."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
from _deepjson import run_unlimited_depth
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
from performance import Engine

SCRIPT = Path(__file__).resolve().parents[1] / "skills/optimax/scripts/instruction_audit.py"


class InstructionAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = Engine(self.root, "user")

    def _require_safe_traversal(self):
        """Skip a check that needs the audit to read candidates where safe traversal is unavailable.

        Without `_SAFE_DIRFD` (the Windows fallback) the audit never opens a candidate: it reports
        `unreviewed` and no findings, so a `read`/`size_limit`/`not_regular` expectation cannot hold.
        """
        import instruction_audit
        if not instruction_audit._SAFE_DIRFD:
            self.skipTest("safe directory-relative traversal unavailable; candidates are unreviewed")
        return instruction_audit

    def test_on_fresh_idempotent_and_no_audit_on_status_or_off(self):
        self._require_safe_traversal()
        source = self.root / "AGENTS.md"
        source.write_text("No delegation to advisors.\n", encoding="utf-8")
        with patch("os.getcwd", return_value=str(self.root)):
            first = self.engine.set_enabled("s", True, platform="codex")
            before = self.engine.path.read_bytes()
            source.write_text("All subagents must use Sol model.\n", encoding="utf-8")
            second = self.engine.set_enabled("s", True, platform="codex")
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.assertNotEqual(first["instruction_audit"]["findings"], second["instruction_audit"]["findings"])
        self.assertNotIn("instruction_audit", self.engine.status("s"))
        self.assertNotIn("instruction_audit", self.engine.set_enabled("s", False))

    def test_invalid_context_cannot_mutate_session(self):
        for context in ({"unknown": True}, {"cwd": "/"}, {"host_confirmed_loaded": [3]}):
            with self.subTest(context=context), self.assertRaises(ValueError):
                self.engine.set_enabled("s", True, instruction_context=context)
            self.assertFalse(self.engine.path.exists())

    def test_standalone_claude_marks_discovery_as_unconfirmed_and_gaps(self):
        (self.root / "CLAUDE.md").write_text("All subagents must use Sol model.\n", encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPT), "--platform", "claude"], cwd=self.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        audit = json.loads(result.stdout)
        self.assertTrue(any(x["path"] == str(self.root.resolve() / "CLAUDE.md") for x in audit["candidates"]))
        self.assertEqual(audit["host_confirmed_loaded"], [])
        self.assertFalse(audit["coverage"]["complete"])
        self.assertTrue(audit["coverage"]["gaps"])
        self.check_configured_claude_global_file()

    def check_configured_claude_global_file(self):
        home = self.root / "home"
        fallback = home / ".claude" / "CLAUDE.md"
        fallback.parent.mkdir(parents=True)
        fallback.write_text("fallback\n", encoding="utf-8")
        config = self.root / "custom" / "CLAUDE.md"
        config.parent.mkdir()
        config.write_text("Use Opus for all subagents.\n", encoding="utf-8")
        with patch.object(Path, "home", return_value=home), patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(config.parent)):
            audit = self.engine.set_enabled("s", True, platform="claude")["instruction_audit"]
        import instruction_audit
        status = "read" if instruction_audit._SAFE_DIRFD else "unreviewed"
        self.assertIn({"path": str(config.resolve()), "scope": "claude_global", "read_status": status}, audit["candidates"])
        self.assertNotIn(str(fallback.resolve()), [item["path"] for item in audit["candidates"]])
        if status == "read":
            self.assertTrue(any(item["path"] == str(config.resolve()) for item in audit["findings"]))
        else:
            self.assertFalse(audit["findings"], audit)
            self.assertTrue(any("traversal unavailable" in gap for gap in audit["coverage"]["gaps"]))
        self.assertEqual(audit["host_confirmed_loaded"], [])

    @_hostcase.needs_symlinks
    def test_symlink_candidate_is_not_read(self):
        secret = self.root / "secret.txt"
        secret.write_text("All subagents must use Sol model.\n", encoding="utf-8")
        (self.root / "AGENTS.md").symlink_to(secret)
        with patch("os.getcwd", return_value=str(self.root)):
            audit = self.engine.set_enabled("s", True, platform="codex")["instruction_audit"]
        candidate = next(x for x in audit["candidates"] if x["path"] == str(self.root.resolve() / "AGENTS.md"))
        self.assertNotEqual(candidate["read_status"], "read")
        self.assertFalse(any(x["path"] == str(self.root.resolve() / "AGENTS.md") for x in audit["findings"]))
        self.assertFalse(audit["coverage"]["complete"])

    def _pair_audit(self, link, platform):
        (self.root / ".git").mkdir()
        (self.root / "AGENTS.md").write_text("Never use subagents here.\n", encoding="utf-8")
        (self.root / link).symlink_to("AGENTS.md")
        home = self.root / "home"
        home.mkdir()
        from instruction_audit import audit_instructions
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home), "CODEX_HOME": str(home / "codex"), "CLAUDE_CONFIG_DIR": ""}):
            return audit_instructions(platform)

    @_hostcase.needs_symlinks
    def test_refused_claude_symlink_does_not_hide_real_agents_file(self):
        audit = self._pair_audit("CLAUDE.md", "claude")
        by = {Path(x["path"]).name: x["read_status"] for x in audit["candidates"] if str(Path(x["path"]).parent) == str(self.root.resolve())}
        self.assertEqual(by["AGENTS.md"], "read")
        self.assertEqual(by["CLAUDE.md"], "unsafe_symlink")
        self.assertTrue(any(Path(x["path"]) == self.root.resolve() / "AGENTS.md" for x in audit["findings"]))

    @_hostcase.needs_symlinks
    def test_refused_codex_override_symlink_does_not_hide_real_agents_file(self):
        audit = self._pair_audit("AGENTS.override.md", "codex")
        by = {Path(x["path"]).name: x["read_status"] for x in audit["candidates"] if str(Path(x["path"]).parent) == str(self.root.resolve())}
        self.assertEqual(by["AGENTS.md"], "read")
        self.assertEqual(by["AGENTS.override.md"], "unsafe_symlink")
        self.assertTrue(any(Path(x["path"]) == self.root.resolve() / "AGENTS.md" for x in audit["findings"]))

    def test_same_file_reached_by_two_routes_is_read_once(self):
        audit = self._pair_audit.__func__  # placeholder to keep helper reuse explicit
        (self.root / ".git").mkdir()
        (self.root / "AGENTS.md").write_text("Never use subagents here.\n", encoding="utf-8")
        from instruction_audit import audit_instructions
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"HOME": str(self.root), "CODEX_HOME": str(self.root), "USERPROFILE": str(self.root)}):
            result = audit_instructions("codex")
        mine = [x for x in result["candidates"] if Path(x["path"]).name == "AGENTS.md"]
        self.assertEqual(len(mine), 1)

    def test_disappearing_candidate_is_reported_as_missing(self):  # P3-R1-07: it was "error" before
        from instruction_audit import audit_instructions
        source = self.root.resolve() / "AGENTS.md"
        source.write_text("instructions", encoding="utf-8")
        real_open = os.open
        def disappear(path, flags, *args, **kwargs):
            dirfd = kwargs.get("dir_fd")
            if path == source.name and dirfd is not None and os.fstat(dirfd).st_ino == source.parent.stat().st_ino:
                raise FileNotFoundError("disappeared")
            return real_open(path, flags, *args, **kwargs)
        with patch("os.getcwd", return_value=str(self.root)), patch("instruction_audit.os.open", side_effect=disappear):
            audit = audit_instructions("codex")
        candidate = next(x for x in audit["candidates"] if x["path"] == str(source))
        self.assertEqual(candidate["read_status"], "missing")
        self.assertFalse(any("Could not read" in gap and str(source) in gap for gap in audit["coverage"]["gaps"]))

    def test_oversize_reads_consume_total_budget(self):
        self._require_safe_traversal()
        from instruction_audit import audit_instructions
        global_dir = self.root / "codex"
        global_dir.mkdir()
        (global_dir / "AGENTS.override.md").write_text("12345", encoding="utf-8")
        (global_dir / "AGENTS.md").write_text("x", encoding="utf-8")
        with patch.dict(os.environ, {"CODEX_HOME": str(global_dir)}), patch("os.getcwd", return_value=str(self.root)), \
             patch("instruction_audit.MAX_FILE", 4), patch("instruction_audit.MAX_TOTAL", 5):
            audit = audit_instructions("codex")
        records = {x["path"]: x["read_status"] for x in audit["candidates"]}
        self.assertEqual(records[str(global_dir.resolve() / "AGENTS.md")], "size_limit")

    def test_p3_c2r1_03_a_codex_file_within_the_host_limit_is_read_past_the_file_cap(self):
        # codex_max_bytes is the host's own limit for its instruction files (up to the total budget): a 108 KB AGENTS.md
        # under codex_max_bytes 200000 is read in full, not stopped at the 65536-byte cap of the other candidates.
        self._require_safe_traversal()
        from instruction_audit import audit_instructions
        source = self.root.resolve() / "AGENTS.md"
        source.write_bytes(("All subagents must use Sol model.\n" + "filler line\n" * 9000).encode("utf-8"))
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}):
            audit = audit_instructions("codex", {"codex_max_bytes": 200000, "codex_fallback_names": []})
        candidate = next(x for x in audit["candidates"] if x["path"] == str(source))
        self.assertEqual(candidate["read_status"], "read")
        self.assertTrue(any(x["path"] == str(source) and x["line"] == 1 for x in audit["findings"]))
        self.assertFalse(any("exceeded" in gap for gap in audit["coverage"]["gaps"]))

    def test_p3_c2r1_03_a_codex_file_over_the_host_limit_names_codex_max_bytes_in_its_gap(self):
        self._require_safe_traversal()
        from instruction_audit import audit_instructions
        source = self.root.resolve() / "AGENTS.md"
        source.write_bytes(("All subagents must use Sol model.\n" + "filler line\n" * 9000).encode("utf-8"))
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}):
            audit = audit_instructions("codex", {"codex_max_bytes": 50000, "codex_fallback_names": []})
        candidate = next(x for x in audit["candidates"] if x["path"] == str(source))
        self.assertEqual(candidate["read_status"], "size_limit")
        self.assertIn("Candidate exceeded the codex_max_bytes limit of 50000 bytes: " + str(source), audit["coverage"]["gaps"])

    @_hostcase.needs_symlinks
    def test_p3_c2r1_02_a_symlinked_claude_directory_is_followed_like_the_working_directory(self):
        # The host reads ~/.claude/CLAUDE.md through a symlinked ~/.claude (a dotfiles checkout), so the audit resolves
        # the directory the way it resolves the working directory and reads the same file.
        from instruction_audit import audit_instructions
        home = self.root / "home"
        home.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "CLAUDE.md").write_text("All subagents must use Sol model.\n", encoding="utf-8")
        (home / ".claude").symlink_to(outside, target_is_directory=True)
        with patch("instruction_audit.Path.home", return_value=home), patch("os.getcwd", return_value=str(home)):
            audit = audit_instructions("claude")
        target = str(outside.resolve() / "CLAUDE.md")
        candidate = next(x for x in audit["candidates"] if x["scope"] == "claude_global")
        self.assertEqual((candidate["path"], candidate["read_status"]), (target, "read"))
        self.assertTrue(any(x["scope"] == "claude_global" and x["path"] == target for x in audit["findings"]))

    @_hostcase.needs_symlinks
    def test_p3_c2r1_02_a_symlinked_codex_directory_is_followed_like_the_working_directory(self):
        from instruction_audit import audit_instructions
        home = self.root / "home"
        home.mkdir()
        outside = self.root / "codex-dotfiles"
        outside.mkdir()
        (outside / "AGENTS.md").write_text("All subagents must use Sol model.\n", encoding="utf-8")
        (home / ".codex").symlink_to(outside, target_is_directory=True)
        with patch("instruction_audit.Path.home", return_value=home), patch("os.getcwd", return_value=str(home)), \
             patch.dict(os.environ, {"CODEX_HOME": ""}):
            audit = audit_instructions("codex")
        target = str(outside.resolve() / "AGENTS.md")
        candidate = next(x for x in audit["candidates"] if x["scope"] == "codex_global" and x["path"].endswith("/AGENTS.md"))
        self.assertEqual((candidate["path"], candidate["read_status"]), (target, "read"))
        self.assertTrue(any(x["path"] == target for x in audit["findings"]))

    @_hostcase.needs_symlinks
    def test_p3_c2r1_02_a_symlinked_candidate_file_is_refused_with_a_plain_gap(self):
        from instruction_audit import audit_instructions
        home = self.root / "home"
        (home / ".claude").mkdir(parents=True)
        secret = self.root / "secret-claude.md"
        secret.write_text("All subagents must use Sol model.\n", encoding="utf-8")
        (home / ".claude" / "CLAUDE.md").symlink_to(secret)
        with patch("instruction_audit.Path.home", return_value=home), patch("os.getcwd", return_value=str(home)):
            audit = audit_instructions("claude")
        refused = str(home.resolve() / ".claude" / "CLAUDE.md")
        candidate = next(x for x in audit["candidates"] if x["scope"] == "claude_global")
        self.assertEqual((candidate["path"], candidate["read_status"]), (refused, "unsafe_symlink"))
        self.assertIn("symbolic link refused: " + refused, audit["coverage"]["gaps"])
        self.assertFalse(any(x["scope"] == "claude_global" for x in audit["findings"]))

    def test_p3_c2r1_02_an_unreadable_candidate_gap_gives_the_reason_not_a_python_type(self):
        import instruction_audit as ia
        from instruction_audit import audit_instructions
        source = self.root.resolve() / "AGENTS.md"
        source.write_text("All subagents must use Sol model.\n", encoding="utf-8")
        real_open_candidate = ia._open_candidate

        def unreadable(path, *args, **kwargs):
            if path == source:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real_open_candidate(path, *args, **kwargs)

        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}), \
             patch("instruction_audit._open_candidate", side_effect=unreadable):
            audit = audit_instructions("codex")
        self.assertEqual(next(x for x in audit["candidates"] if x["path"] == str(source))["read_status"], "error")
        self.assertIn("Could not read candidate " + str(source) + ": Permission denied", audit["coverage"]["gaps"])

    def test_p3_c2r1_02_a_file_that_is_not_utf8_gives_a_plain_gap(self):
        from instruction_audit import audit_instructions
        source = self.root.resolve() / "AGENTS.md"
        source.write_bytes(b"\xff\xfe not utf-8\n")
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}):
            audit = audit_instructions("codex")
        self.assertIn("Could not read candidate " + str(source) + ": the file is not valid UTF-8", audit["coverage"]["gaps"])

    @_hostcase.needs_symlinks
    def test_no_nofollow_never_reads_replaced_symlink_target(self):
        from instruction_audit import audit_instructions
        project = self.root.resolve() / "project"
        project.mkdir()
        (project / ".git").mkdir()
        source = project / "AGENTS.md"
        source.write_text("safe contents", encoding="utf-8")
        outside = self.root.resolve() / "outside-secret"
        outside.write_text("All subagents must use Sol model. SECRET_PAYLOAD\n", encoding="utf-8")
        real_open = os.open
        def replace_before_open(path, flags, *args, **kwargs):
            if str(path) == str(source):
                source.unlink()
                source.symlink_to(outside)
            return real_open(path, flags, *args, **kwargs)
        with patch("os.getcwd", return_value=str(project)), patch.object(os, "O_NOFOLLOW", 0, create=True), \
             patch("instruction_audit.os.open", side_effect=replace_before_open):
            audit = audit_instructions("codex")
        self.assertNotIn("SECRET_PAYLOAD", json.dumps(audit))
        candidate = next(x for x in audit["candidates"] if x["path"] == str(source))
        self.assertEqual(candidate["read_status"], "unreviewed")
        self.assertTrue(any("traversal unavailable" in gap for gap in audit["coverage"]["gaps"]))

    def test_codex_discovery_stops_at_git_root(self):
        from instruction_audit import audit_instructions
        parent = self.root.resolve()
        project = parent / "project"
        project.mkdir()
        (project / ".git").mkdir()
        cwd = project / "sub"
        cwd.mkdir()
        (parent / "AGENTS.md").write_text("All subagents must use Sol model. OUTSIDE_PROJECT\n", encoding="utf-8")
        (project / "AGENTS.md").write_text("All subagents must use Sol model. PROJECT_FILE\n", encoding="utf-8")
        with patch("os.getcwd", return_value=str(cwd)), patch.dict(os.environ, {"CODEX_HOME": str(parent / "empty")}):
            audit = audit_instructions("codex")
        paths = {x["path"] for x in audit["candidates"]}
        self.assertNotIn(str(parent / "AGENTS.md"), paths)
        self.assertIn(str(project / "AGENTS.md"), paths)
        self.assertIn("PROJECT_FILE", json.dumps(audit["findings"]))
        self.assertNotIn("OUTSIDE_PROJECT", json.dumps(audit))

    def test_codex_limit_does_not_limit_claude_candidates(self):
        from instruction_audit import audit_instructions
        cwd = self.root.resolve()
        source = cwd / "CLAUDE.md"
        source.write_text("All subagents must use Sol model.\n", encoding="utf-8")
        for platform in ("claude", None):
            with self.subTest(platform=platform), patch("os.getcwd", return_value=str(cwd)), \
                 patch("instruction_audit.Path.home", return_value=cwd), \
                 patch.dict(os.environ, {"CODEX_HOME": str(cwd / "empty")}):
                audit = audit_instructions(platform, {"codex_max_bytes": 2})
            candidate = next(x for x in audit["candidates"] if x["path"] == str(source))
            self.assertEqual(candidate["read_status"], "read")
            self.assertTrue(any(x["path"] == str(source) for x in audit["findings"]))

    def test_status_and_off_never_call_audit(self):
        self.engine.set_enabled("s", True)
        with patch("performance.audit_instructions", side_effect=AssertionError("unexpected audit")):
            self.engine.status("s")
            self.engine.set_enabled("s", False)

    @_hostcase.needs_symlinks
    def test_parent_directory_replacement_never_reads_outside(self):
        from instruction_audit import audit_instructions
        project = self.root.resolve() / "project"
        project.mkdir()
        (project / ".git").mkdir()
        child = project / "child"
        child.mkdir()
        source = child / "AGENTS.md"
        source.write_text("safe contents", encoding="utf-8")
        outside = self.root.resolve() / "outside"
        outside.mkdir()
        (outside / "AGENTS.md").write_text("All subagents must use Sol model. ESCAPED_PARENT\n", encoding="utf-8")
        real_open = os.open
        child_inode = child.stat().st_ino
        swapped = []
        def replace_before_open(path, flags, *args, **kwargs):
            dirfd = kwargs.get("dir_fd")
            if path == source.name and dirfd is not None and os.fstat(dirfd).st_ino == child_inode:
                child.rename(project / "moved")
                child.symlink_to(outside, target_is_directory=True)
                swapped.append(True)
            return real_open(path, flags, *args, **kwargs)
        with patch("os.getcwd", return_value=str(child)), patch("instruction_audit.os.open", side_effect=replace_before_open), \
             patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}):
            audit = audit_instructions("codex")
        self.assertTrue(swapped)
        self.assertNotIn("ESCAPED_PARENT", json.dumps(audit))

    @_hostcase.needs_symlinks
    def test_leaf_replaced_after_stat_is_not_followed(self):
        from instruction_audit import audit_instructions
        project = self.root.resolve()
        source = project / "AGENTS.md"
        source.write_text("safe contents", encoding="utf-8")
        outside = project / "outside-secret"
        outside.write_text("All subagents must use Sol model. ESCAPED_LEAF\n", encoding="utf-8")
        real_open = os.open
        swapped = []
        def replace_before_open(path, flags, *args, **kwargs):
            dirfd = kwargs.get("dir_fd")
            if path == source.name and dirfd is not None and os.fstat(dirfd).st_ino == project.stat().st_ino:
                source.unlink()
                source.symlink_to(outside)
                swapped.append(True)
            return real_open(path, flags, *args, **kwargs)
        with patch("os.getcwd", return_value=str(project)), patch("instruction_audit.os.open", side_effect=replace_before_open), \
             patch.dict(os.environ, {"CODEX_HOME": str(project / "empty")}):
            audit = audit_instructions("codex")
        self.assertTrue(swapped)
        self.assertNotIn("ESCAPED_LEAF", json.dumps(audit))
        self.assertEqual(next(x for x in audit["candidates"] if x["path"] == str(source))["read_status"], "unsafe_symlink")

    def audit_here(self, platform="codex", **env):
        from instruction_audit import audit_instructions
        with patch("os.getcwd", return_value=str(self.root.resolve())), \
             patch.dict(os.environ, dict({"CODEX_HOME": str(self.root / "empty")}, **env)):
            return audit_instructions(platform)

    def test_p3_r1_05_line_numbers_count_newlines_only(self):
        # grep and editors number lines by \n: form feed, NEL, FS, LS and PS inside a line do not start a new one.
        for separator in ("\x0c", "\x85", "\x1c", "\u2028", "\u2029", "\x0b"):
            with self.subTest(separator=repr(separator)):
                # write_bytes: Path.write_text(newline=...) is Python 3.10+ and the declared floor is 3.9.
                (self.root / "AGENTS.md").write_bytes(
                    ("first" + separator + "second\nAll subagents must use Sol model.\n").encode("utf-8"))
                found = [x for x in self.audit_here()["findings"] if x["category"] == "fixed_helper_model_effort"]
                self.assertEqual([x["line"] for x in found], [2])

    def test_p3_r1_05_crlf_files_keep_their_numbers_and_clean_excerpts(self):
        (self.root / "AGENTS.md").write_bytes(b"first\r\nsecond\r\nAll subagents must use Sol model.\r\n")
        found = [x for x in self.audit_here()["findings"] if x["category"] == "fixed_helper_model_effort"]
        self.assertEqual([(x["line"], x["excerpt"]) for x in found], [(3, "All subagents must use Sol model.")])

    def test_p3_r1_07_a_candidate_that_disappears_before_open_is_missing_not_an_error(self):
        source = self.root.resolve() / "AGENTS.md"
        source.write_text("All subagents must use Sol model.\n", encoding="utf-8")
        real_open = os.open

        def vanish_before_open(path, flags, *args, **kwargs):
            if path == source.name and kwargs.get("dir_fd") is not None and source.exists():
                source.unlink()
            return real_open(path, flags, *args, **kwargs)

        with patch("instruction_audit.os.open", side_effect=vanish_before_open):
            audit = self.audit_here()
        status = next(x for x in audit["candidates"] if x["path"] == str(source))["read_status"]
        self.assertEqual(status, "missing")
        self.assertFalse(any("Could not read candidate" in gap for gap in audit["coverage"]["gaps"]))

    def test_p3_r1_07_a_file_where_a_directory_is_expected_has_its_own_status(self):
        from instruction_audit import audit_instructions
        home = self.root.resolve() / "home"
        home.mkdir()
        (home / ".claude").write_text("not a directory", encoding="utf-8")
        with patch("instruction_audit.Path.home", return_value=home), patch("os.getcwd", return_value=str(home)):
            audit = audit_instructions("claude")
        candidate = next(x for x in audit["candidates"] if x["scope"] == "claude_global")
        self.assertEqual(candidate["read_status"], "not_directory")

    def test_pathological_long_line_is_scanned_in_bounded_time(self):
        # A repeated word stem used to backtrack quadratically (about 14 s for a 5.6 KB line). The scan is now bounded.
        (self.root / "AGENTS.md").write_text("delegat" * 9000 + "\n", encoding="utf-8")  # 63 KB, one line
        code = ("import sys, time; sys.dont_write_bytecode = True; sys.path.insert(0, %r)\n"
                "import instruction_audit as ia\n"
                "start = time.perf_counter()\n"
                "ia.audit_instructions('codex', {'codex_fallback_names': []})\n"
                "print(time.perf_counter() - start)\n") % str(SCRIPT.parent)
        environment = dict(os.environ, CODEX_HOME=str(self.root / "empty"), HOME=str(self.root / "home"))
        try:
            completed = subprocess.run([sys.executable, "-I", "-c", code], cwd=self.root, env=environment,
                                       capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("instruction audit did not finish a 63 KB line within 60 seconds")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertLess(float(completed.stdout), 1.0)

    def test_long_line_scan_is_capped_and_reported_as_a_gap(self):
        from instruction_audit import audit_instructions
        (self.root / "AGENTS.md").write_text("x" * 5000 + " No delegation to advisors.\n", encoding="utf-8")
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}):
            audit = audit_instructions("codex")
        self.assertTrue(any("scanned only" in gap and "AGENTS.md" in gap for gap in audit["coverage"]["gaps"]))
        self.assertFalse(audit["coverage"]["complete"])

    def test_fixed_helper_phrasings_match_for_every_family_and_each_category_is_table_driven(self):
        from instruction_audit import audit_instructions
        families = ("haiku", "sonnet", "opus", "fable", "sol", "terra", "luna", "astra")
        expected = []  # (line text, the categories it must produce)
        for family in families:
            title = family.capitalize()
            for text in ("Use {F} for all subagents.", "Helpers always run on {F} High.",
                         "All sub-agents must use the {F} model.", "Delegated work runs on {F} at high effort.",
                         "The advisor model is {F}."):
                expected.append((text.replace("{F}", title).replace("{f}", family), {"fixed_helper_model_effort"}))
        expected += [
            ("No delegation to advisors.", {"delegation_advisor_restrictions"}),
            ("Advisors must not run tools.", {"delegation_advisor_restrictions"}),
            ("Never use subagents for edits.", {"delegation_advisor_restrictions"}),
            ("Scores must be stored in the ledger.", {"assessment_storage_performance_policy"}),
            ("Never disable the performance ledger.", {"assessment_storage_performance_policy"}),
        ]
        negative = ["Use the default model for code review.", "Haiku is the cheapest option.", "Write tests first."]
        lines = [text for text, _ in expected] + negative
        (self.root / "AGENTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}):
            audit = audit_instructions("codex")
        found = {}
        for item in audit["findings"]:
            found.setdefault(item["line"], set()).add(item["category"])
        for number, (text, categories) in enumerate(expected, 1):
            with self.subTest(text=text):
                self.assertEqual(found.get(number, set()), categories)
        for number in range(len(expected) + 1, len(lines) + 1):
            with self.subTest(text=lines[number - 1]):
                self.assertEqual(found.get(number, set()), set())

    def test_missing_home_directory_skips_global_candidates_with_a_gap(self):
        from instruction_audit import audit_instructions
        unknown_home = RuntimeError("Could not determine home directory.")
        for platform in ("codex", "claude"):
            with self.subTest(platform=platform), patch("os.getcwd", return_value=str(self.root)), \
                 patch("instruction_audit.Path.home", side_effect=unknown_home), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CODEX_HOME", None)
                audit = audit_instructions(platform)
                self.assertFalse(any(x["scope"].endswith("_global") for x in audit["candidates"]))
                self.assertTrue(any("home directory" in gap.lower() for gap in audit["coverage"]["gaps"]))

    def test_directory_candidate_is_not_regular_and_leaks_no_descriptor(self):
        self._require_safe_traversal()
        from instruction_audit import audit_instructions
        (self.root / "AGENTS.md").mkdir()
        opened = []
        real_open = os.open

        def recording_open(*args, **kwargs):
            descriptor = real_open(*args, **kwargs)
            opened.append(descriptor)
            return descriptor

        with patch("os.getcwd", return_value=str(self.root)), patch.dict(os.environ, {"CODEX_HOME": str(self.root / "empty")}), \
             patch("instruction_audit.os.open", side_effect=recording_open):
            audit = audit_instructions("codex")
        candidate = next(x for x in audit["candidates"] if x["path"] == str(self.root.resolve() / "AGENTS.md"))
        self.assertEqual(candidate["read_status"], "not_regular")
        self.assertTrue(any("Skipped non-regular candidate" in gap for gap in audit["coverage"]["gaps"]))
        self.assertTrue(opened)
        for descriptor in opened:
            with self.subTest(descriptor=descriptor), self.assertRaises(OSError) as closed:
                os.fstat(descriptor)
            self.assertEqual(closed.exception.errno, errno.EBADF)

    def test_nul_in_a_fallback_name_is_the_documented_validation_error(self):
        from instruction_audit import audit_instructions
        for name in ("bad\x00name", "AGENTS\x00.md"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "fallback names must be file names"):
                audit_instructions("codex", {"codex_fallback_names": [name]})

    def test_empty_codex_home_means_the_default_codex_home(self):
        from instruction_audit import audit_instructions
        home = self.root / "home"
        (home / ".codex").mkdir(parents=True)
        with patch("os.getcwd", return_value=str(self.root)), patch("instruction_audit.Path.home", return_value=home), \
             patch.dict(os.environ, {"CODEX_HOME": ""}):
            audit = audit_instructions("codex")
        global_paths = {x["path"] for x in audit["candidates"] if x["scope"] == "codex_global"}
        self.assertEqual(global_paths, {str(home.resolve() / ".codex" / "AGENTS.override.md"),
                                        str(home.resolve() / ".codex" / "AGENTS.md")})

    def test_cli_deeply_nested_context_fails_with_one_error_line(self):
        deep = "[" * 10000 + "]" * 10000
        completed = subprocess.run([sys.executable, str(SCRIPT), "--platform", "codex", "--instruction-context", deep],
                                   cwd=self.root, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertEqual(len(completed.stderr.strip().splitlines()), 1)
        self.assertNotIn("Traceback", completed.stderr)

    def test_p2b_3_cli_prints_parseable_json_under_a_non_utf8_stdout_encoding(self):
        # Windows pipes use the ANSI code page. The JSON must still print, and exit 0, with non-Latin text in an audited file.
        (self.root / "AGENTS.md").write_text("Subagent model effort rule: use Haiku for helpers. 日本語のメモ\n", encoding="utf-8")
        home = self.root / "home"
        home.mkdir()
        environment = dict(os.environ, HOME=str(home), CODEX_HOME=str(self.root / "empty"), PYTHONIOENCODING="cp1252")
        environment.pop("PYTHONUTF8", None)
        completed = subprocess.run([sys.executable, str(SCRIPT), "--platform", "codex"], cwd=self.root, env=environment,
                                   capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))
        audit = json.loads(completed.stdout.decode("utf-8"))
        excerpts = [finding["excerpt"] for finding in audit["findings"]]
        self.assertTrue(any("日本語のメモ" in excerpt for excerpt in excerpts), excerpts)

    def test_cl_003_cli_deep_nesting_fails_with_one_error_line_when_the_parser_has_no_depth_limit(self):
        deep = "[" * 10000 + "]" * 10000
        completed = run_unlimited_depth(SCRIPT, ["--platform", "codex", "--instruction-context", deep], cwd=self.root)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertEqual(len(completed.stderr.strip().splitlines()), 1)
        self.assertTrue(completed.stderr.startswith("error: "), completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)

    def test_read_dependent_checks_follow_the_no_traversal_fallback(self):
        # Where safe directory-relative traversal is unavailable (the Windows fallback) the audit
        # returns "unreviewed" with no findings, so read-dependent checks must skip rather than
        # require "read"/"size_limit"/"not_regular"; the standalone scan instead asserts that fallback.
        import instruction_audit
        with patch.object(instruction_audit, "_SAFE_DIRFD", False):
            for method_name in (
                "test_on_fresh_idempotent_and_no_audit_on_status_or_off",
                "test_oversize_reads_consume_total_budget",
                "test_p3_c2r1_03_a_codex_file_within_the_host_limit_is_read_past_the_file_cap",
                "test_p3_c2r1_03_a_codex_file_over_the_host_limit_names_codex_max_bytes_in_its_gap",
                "test_directory_candidate_is_not_regular_and_leaks_no_descriptor",
            ):
                with self.subTest(method=method_name), self.assertRaises(unittest.SkipTest):
                    getattr(self, method_name)()
            self.test_standalone_claude_marks_discovery_as_unconfirmed_and_gaps()
