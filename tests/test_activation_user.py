"""Automatic user id: the project pin and `activation.resolve_user` (precedence, ledger matching, ask states).

Every environment here is an explicit mapping with fixture gh/glab configuration directories and a PATH that holds no
git (or a fake one), so nothing reads the developer's real configuration. The first-time id is never taken from a
ledger merely because it is the only file in model-perf/.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import tempfile
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

import test_activation as base

activation = base.activation
record = base.record
NOW = base.NOW
LIMIT = getattr(activation, "HOOK_CONTEXT_LIMIT", 2400)  # the code's bound; 2400 is the bound the old tests used


class UserSandbox(base.Sandbox):
    def setUp(self):
        super().setUp()
        self.gh = self.base / "gh"
        self.glab = self.base / "glab"
        self.nobin = self.base / "nobin"
        self.nobin.mkdir()
        self.env = {"GH_CONFIG_DIR": str(self.gh), "GLAB_CONFIG_DIR": str(self.glab), "PATH": str(self.nobin)}

    def gh_user(self, name, *others):
        accounts = "".join("        %s:\n" % other for other in (name,) + others)
        self.put(self.gh / "hosts.yml", "github.com:\n    users:\n%s    user: %s\n" % (accounts, name))

    def ledger(self, user, text="x"):
        path = self.root / "model-perf" / (user + "-model-perf.csv")
        self.put(path, text)
        return path

    def sync_on(self):
        self.put(self.root / ".optimax" / "team.json", {"schema": 1, "sync": "on"})

    def who(self, allow_git=False, env=None, **keywords):
        return activation.resolve_user(self.root, env=env if env is not None else self.env, home=self.home,
                                       allow_git=allow_git, **keywords)

    def fake_git(self, body):
        _hostcase.require_posix_shell(self)
        directory = self.base / "bin"
        directory.mkdir(exist_ok=True)
        (directory / "git").write_text("#!/bin/sh\n" + body, encoding="utf-8")
        (directory / "git").chmod(0o755)
        return str(directory)

    def pin_file(self):
        if (self.root / ".git").is_dir():
            return self.root / ".git" / "optimax" / "identity.json"
        return self.root / ".optimax" / "identity.json"


class PinTests(UserSandbox):
    def test_a_written_pin_is_read_back(self):
        self.assertIsNone(activation.read_pin(self.root))
        self.assertIs(activation.write_pin(self.root, "Alice", now=NOW), True)
        self.assertEqual(activation.read_pin(self.root), "Alice")

    def test_the_pin_sits_next_to_the_project_preference(self):
        activation.write_pin(self.root, "alice", now=NOW)
        self.assertEqual(self.pin_file(), self.root / ".optimax" / "identity.json")
        self.assertTrue(self.pin_file().is_file())
        shared = self.root / ".git"
        shared.mkdir()
        activation.write_pin(self.root, "alice", now=NOW)
        self.assertTrue((shared / "optimax" / "identity.json").is_file())
        self.assertEqual(activation.read_pin(self.root), "alice")

    def test_outside_git_the_optimax_directory_ignores_the_pin_file(self):
        activation.write_pin(self.root, "alice", now=NOW)
        lines = (self.root / ".optimax" / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("identity.json", lines)

    def test_inside_a_git_directory_nothing_else_is_created(self):
        (self.root / ".git").mkdir()
        activation.write_pin(self.root, "alice", now=NOW)
        self.assertFalse((self.root / ".optimax").exists())
        self.assertEqual(sorted(path.name for path in (self.root / ".git" / "optimax").iterdir()), ["identity.json"])

    def test_the_file_holds_exactly_the_binding_and_nothing_a_ledger_could_use(self):
        activation.write_pin(self.root, "alice", now=NOW)
        data = json.loads(self.pin_file().read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"schema", "user_id", "root", "root_id", "set_at"})
        self.assertEqual((data["schema"], data["user_id"], data["root"]), (1, "alice", str(self.root)))
        self.assertEqual(data["set_at"], "2026-11-29T12:30:45Z")
        (self.root / ".git").mkdir()
        activation.write_pin(self.root, "alice", now=NOW)
        data = json.loads((self.root / ".git" / "optimax" / "identity.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"schema", "user_id", "root", "set_at"})

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_the_file_is_private(self):
        activation.write_pin(self.root, "alice", now=NOW)
        self.assertEqual(stat.S_IMODE(os.stat(self.pin_file()).st_mode), 0o600)

    def test_a_second_write_replaces_the_first(self):
        activation.write_pin(self.root, "alice", now=NOW)
        activation.write_pin(self.root, "bob", now=NOW)
        self.assertEqual(activation.read_pin(self.root), "bob")
        self.assertEqual([path.name for path in self.pin_file().parent.iterdir() if path.name.endswith(".tmp")], [])

    def test_unsafe_ids_and_blocked_targets_are_refused_before_writing(self):
        for bad in ("", "a b", "../x", "auto ", None, 5):
            with self.subTest(user=bad):
                with self.assertRaises(ValueError):
                    activation.write_pin(self.root, bad, now=NOW)
        self.assertFalse((self.root / ".optimax").exists())
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        try:
            (self.root / ".optimax").symlink_to(elsewhere)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            activation.write_pin(self.root, "alice", now=NOW)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_a_pin_for_another_checkout_is_ignored(self):
        activation.write_pin(self.root, "alice", now=NOW)
        copy = self.base / "copy"
        (copy / ".optimax").mkdir(parents=True)
        (copy / ".optimax" / "identity.json").write_bytes(self.pin_file().read_bytes())
        self.assertIsNone(activation.read_pin(copy))

    def test_a_pin_copied_to_a_moved_checkout_with_the_same_path_but_another_inode_is_ignored(self):
        activation.write_pin(self.root, "alice", now=NOW)
        saved = self.pin_file().read_bytes()
        stale = json.loads(saved.decode("utf-8"))
        stale["root_id"] = "1:2"
        self.pin_file().write_text(json.dumps(stale), encoding="utf-8")
        self.assertIsNone(activation.read_pin(self.root))

    def test_a_malformed_pin_is_ignored(self):
        activation.write_pin(self.root, "alice", now=NOW)
        good = json.loads(self.pin_file().read_text(encoding="utf-8"))
        cases = {"extra key": dict(good, extra=1), "missing key": {k: v for k, v in good.items() if k != "set_at"},
                 "unsafe id": dict(good, user_id="a b"), "bad schema": dict(good, schema=2),
                 "bool schema": dict(good, schema=True), "id not text": dict(good, user_id=7),
                 "bad time": dict(good, set_at="yesterday"), "list": [good], "not json": "{nope",
                 "empty": "", "oversize": " " * 20000}
        for name, value in cases.items():
            with self.subTest(case=name):
                self.pin_file().write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
                self.assertIsNone(activation.read_pin(self.root))

    def test_a_symbolic_link_is_ignored(self):
        activation.write_pin(self.root, "alice", now=NOW)
        target = self.base / "real-pin.json"
        target.write_bytes(self.pin_file().read_bytes())
        self.pin_file().unlink()
        try:
            self.pin_file().symlink_to(target)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertIsNone(activation.read_pin(self.root))

    def test_a_symlinked_preference_directory_is_ignored(self):
        activation.write_pin(self.root, "alice", now=NOW)
        moved = self.base / "moved-optimax"
        (self.root / ".optimax").rename(moved)
        try:
            (self.root / ".optimax").symlink_to(moved)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertIsNone(activation.read_pin(self.root))

    @unittest.skipIf(os.name == "nt", "owner check needs POSIX uids")
    def test_a_file_owned_by_another_user_is_ignored(self):
        activation.write_pin(self.root, "alice", now=NOW)
        with patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertIsNone(activation.read_pin(self.root))

    def test_a_directory_or_fifo_in_place_of_the_file_is_ignored(self):
        self.pin_file().mkdir(parents=True)
        self.assertIsNone(activation.read_pin(self.root))
        self.pin_file().rmdir()
        if hasattr(os, "mkfifo"):
            os.mkfifo(str(self.pin_file()))
            self.assertIsNone(activation.read_pin(self.root))

    def test_the_pin_never_changes_the_standing_default(self):
        before = self.resolve()
        activation.write_pin(self.root, "alice", now=NOW)
        self.assertEqual(self.resolve(), before)


class PrecedenceUserTests(UserSandbox):
    """One test per adjacent pair of: flag, env, session ledger, pin, project record, user record, detected, none."""

    def setUp(self):
        super().setUp()
        self.gh_user("ghuser")
        self.put(self.user_file(), record("off", "user", user="userrec"))
        self.put(self.project_file(), record("off", user="projrec"))
        activation.write_pin(self.root, "pinned", now=NOW)
        self.env["OPTIMAX_USER"] = "envuser"

    def test_the_flag_beats_the_environment(self):
        found = self.who(explicit="flaguser", session_user="sess")
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("flaguser", "flag", None))

    def test_auto_is_not_a_flag(self):
        found = self.who(explicit="auto", session_user="sess")
        self.assertEqual((found["user_id"], found["source"]), ("envuser", "env"))

    def test_the_environment_beats_the_session_ledger(self):
        found = self.who(session_user="sess")
        self.assertEqual((found["user_id"], found["source"]), ("envuser", "env"))

    def test_the_session_ledger_beats_the_pin(self):
        del self.env["OPTIMAX_USER"]
        found = self.who(session_user="sess")
        self.assertEqual((found["user_id"], found["source"]), ("sess", "session_ledger"))

    def test_the_pin_beats_the_project_record(self):
        del self.env["OPTIMAX_USER"]
        found = self.who()
        self.assertEqual((found["user_id"], found["source"]), ("pinned", "pin"))

    def test_the_project_record_beats_the_user_record_whatever_its_value(self):
        del self.env["OPTIMAX_USER"]
        self.pin_file().unlink()
        found = self.who()
        self.assertEqual((found["user_id"], found["source"]), ("projrec", "project_record"))

    def test_the_user_record_beats_a_detected_id(self):
        del self.env["OPTIMAX_USER"]
        self.pin_file().unlink()
        self.project_file().unlink()
        found = self.who()
        self.assertEqual((found["user_id"], found["source"]), ("userrec", "user_record"))

    def test_a_detected_id_beats_asking(self):
        del self.env["OPTIMAX_USER"]
        self.pin_file().unlink()
        self.project_file().unlink()
        self.user_file().unlink()
        found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("ghuser", "gh", None))

    def test_nothing_known_means_ask(self):
        for path in (self.pin_file(), self.project_file(), self.user_file(), self.gh / "hosts.yml"):
            path.unlink()
        del self.env["OPTIMAX_USER"]
        found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"]), (None, "none", "none"))

    def test_an_invalid_project_record_falls_through_to_the_user_record(self):
        del self.env["OPTIMAX_USER"]
        self.pin_file().unlink()
        self.project_file().write_text("{not json", encoding="utf-8")
        self.assertEqual(self.who()["user_id"], "userrec")

    def test_an_unsafe_environment_user_never_falls_through(self):
        for bad in ("a b", "../x", "x" * 129):
            with self.subTest(value=bad):
                found = self.who(env=dict(self.env, OPTIMAX_USER=bad), session_user="sess")
                self.assertIsNone(found["user_id"])
                self.assertEqual((found["source"], found["ask"]), ("env", None))
                self.assertIn("unsafe_user_id", found["reasons"])

    def test_an_unsafe_flag_is_refused_not_replaced(self):
        found = self.who(explicit="a b")
        self.assertIsNone(found["user_id"])
        self.assertIn("unsafe_user_id", found["reasons"])

    def test_an_empty_environment_user_counts_as_unset(self):
        self.assertEqual(self.who(env=dict(self.env, OPTIMAX_USER=""))["source"], "pin")

    def test_an_unsafe_session_user_is_ignored(self):
        del self.env["OPTIMAX_USER"]
        self.assertEqual(self.who(session_user="a b")["source"], "pin")

    def test_a_reserved_auto_session_user_is_ignored_like_no_session_ledger(self):
        # HYP (S4): `auto` is never a user id, not even as the name of the ledger that holds the session.
        del self.env["OPTIMAX_USER"]
        for value in ("auto", "AUTO", "Auto"):
            with self.subTest(value=value):
                found = self.who(session_user=value)
                self.assertEqual((found["user_id"], found["source"]), ("pinned", "pin"))

    def test_resolving_never_writes(self):
        del self.env["OPTIMAX_USER"]
        before = (base.snapshot(self.root), base.snapshot(self.home))
        self.who()
        self.who(allow_git=True)
        self.assertEqual((base.snapshot(self.root), base.snapshot(self.home)), before)


class DetectedUserTests(UserSandbox):
    def test_a_fresh_project_uses_the_first_detected_id_lowercased_without_asking(self):
        self.gh_user("Alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"], found["note"]), ("alice", "gh", None, None))

    def test_detected_login_settles_the_id_unless_real_unsynced_history_needs_a_choice(self):
        self.ledger("AuTo")  # not another user's history, despite the legacy filename
        self.assertEqual((self.who()["user_id"], self.who()["ask"]), (None, "none"))
        self.gh_user("alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["ask"]), ("alice", None))
        self.ledger("bob")
        found = self.who()
        self.assertEqual((found["user_id"], found["ask"], found["others"]), (None, "continuity", ["bob"]))
        self.ledger("Alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["ask"]), ("Alice", None))

    def test_an_empty_model_perf_directory_is_still_a_fresh_project(self):
        (self.root / "model-perf").mkdir()
        self.gh_user("alice")
        self.assertEqual(self.who()["user_id"], "alice")

    def test_a_lone_foreign_ledger_is_never_adopted_and_asks_once_for_the_continuity_choice(self):
        self.ledger("bob")
        self.gh_user("alice")
        found = self.who()
        self.assertIsNone(found["user_id"])
        self.assertEqual((found["source"], found["ask"]), ("gh", "continuity"))
        self.assertEqual(found["others"], ["bob"])
        self.assertEqual(found["candidate"], "alice")

    def test_an_incomplete_ledger_listing_asks_instead_of_adopting_the_detected_id(self):
        self.ledger("bob")
        self.gh_user("alice")
        for name in ("junk-one.txt", "junk-two.txt"):
            self.put(self.root / "model-perf" / name, "x")
        with patch.object(activation, "_LEDGER_LISTING_LIMIT", 1):
            found = self.who()
            text = activation.ask_text(found, lambda user: "ON --user " + user)
        self.assertIsNone(found["user_id"])
        self.assertEqual((found["source"], found["ask"], found["candidate"]), ("gh", "continuity", "alice"))
        self.assertIn("ledger_listing_incomplete", found["reasons"])
        self.assertIn("could not list", text)
        self.assertNotIn("ledgers for  and", text)
        self.assertIn("ON --user <your-id>", text)

    def test_a_listed_own_ledger_wins_when_the_listing_is_cut_short_after_it(self):
        # r6ehi/F-P2b-1: a listing cut short after alice was listed must not
        # discard her. Force alice first regardless of filesystem order, keep
        # the cap at 1 so the cut fires after her, and expect the match branch.
        self.ledger("alice")
        self.gh_user("alice")
        for name in ("junk-one.txt", "junk-two.txt"):
            self.put(self.root / "model-perf" / name, "x")
        from contextlib import contextmanager
        from types import SimpleNamespace

        @contextmanager
        def fake_scandir(_target):
            yield iter([
                SimpleNamespace(name="alice-model-perf.csv"),
                SimpleNamespace(name="junk-one.txt"),
                SimpleNamespace(name="junk-two.txt"),
            ])

        with patch.object(activation, "_LEDGER_LISTING_LIMIT", 1), \
                patch.object(os, "scandir", fake_scandir):
            found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("alice", "gh", None))

    def test_with_verified_team_sync_teammates_ledgers_are_expected_and_the_detected_id_is_used(self):
        self.ledger("bob")
        self.ledger("carol")
        self.sync_on()
        self.gh_user("alice")
        found = self.who(team_check=lambda root, payload: None)
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("alice", "gh", None))
        self.assertEqual(found["others"], ["bob", "carol"])
        self.assertIn("bob", found["note"])
        self.assertIn("carol", found["note"])
        self.assertIn("--pin-user", found["note"])

    def test_the_note_names_at_most_five_other_ids(self):
        for name in ("a1", "a2", "a3", "a4", "a5", "a6", "a7"):
            self.ledger(name)
        self.sync_on()
        self.gh_user("alice")
        found = self.who(team_check=lambda root, payload: None)
        self.assertEqual(len(found["others"]), 5)
        self.assertNotIn("a6", found["note"])

    def test_an_existing_ledger_spelling_wins_over_the_lowercased_id(self):
        self.ledger("Alice")
        self.gh_user("alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("Alice", "gh", None))

    def test_a_ledger_of_the_detected_id_is_continued_whatever_other_ledgers_exist(self):
        self.ledger("alice")
        self.ledger("bob")
        self.gh_user("alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["ask"]), ("alice", None))

    def test_after_gh_auth_switch_the_account_that_has_a_ledger_is_chosen(self):
        self.ledger("home")
        self.gh_user("work", "home")
        found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("home", "gh", None))

    def test_two_accounts_with_ledgers_prefer_the_active_one_and_say_so(self):
        self.ledger("home")
        self.ledger("work")
        self.gh_user("work", "home")
        found = self.who()
        self.assertEqual(found["user_id"], "work")
        self.assertIn("home", found["note"])

    def test_two_accounts_with_ledgers_where_only_the_other_matches_are_not_confused(self):
        self.ledger("home")
        self.ledger("someone")
        self.gh_user("work", "home")
        self.assertEqual(self.who()["user_id"], "home")

    def test_git_github_user_is_a_candidate_and_matches_an_existing_ledger(self):
        self.env["PATH"] = self.fake_git("printf 'Gituser\\n'\n")
        self.ledger("gituser")
        found = self.who(allow_git=True, git_timeout=10.0)
        self.assertEqual((found["user_id"], found["source"]), ("gituser", "git_github_user"))

    def test_the_guard_form_never_starts_git(self):
        marker = self.base / "ran"
        self.env["PATH"] = self.fake_git("/usr/bin/touch %s\nprintf 'Gituser\\n'\n" % shlex.quote(str(marker)))
        found = self.who(allow_git=False)
        self.assertEqual((found["user_id"], found["source"], found["ask"]), (None, "none", "none"))
        self.assertFalse(marker.exists())
        control = self.who(allow_git=True, git_timeout=10.0)  # the same fake does run when allowed
        self.assertEqual(control["user_id"], "gituser")
        self.assertTrue(marker.exists())

    def test_glab_is_the_last_candidate_and_ineligible_after_a_git_timeout(self):
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: LabUser\n")
        found = self.who()
        self.assertEqual((found["user_id"], found["source"]), ("labuser", "glab"))

        from inspect import signature
        self.assertEqual(signature(activation.resolve_user).parameters["git_timeout"].default, 5.0)
        self.assertEqual(activation._HOOK_GIT_TIMEOUT, 0.5)
        self.env["PATH"] = self.fake_git("/bin/sleep 30\nprintf 'late\\n'\n")
        for budget, options in (("hook", {"git_timeout": activation._HOOK_GIT_TIMEOUT}), ("controller", {})):
            with self.subTest(budget=budget):
                found = self.who(allow_git=True, **options)
                self.assertIn("git_timeout", found["reasons"])
                self.assertEqual((found["user_id"], found["source"], found["ask"]), (None, "none", "none"))

        # A higher-ranked candidate still works, but a ledger match cannot rescue glab.
        self.gh_user("work")
        options = {"allow_git": True, "git_timeout": activation._HOOK_GIT_TIMEOUT}
        found = self.who(**options)
        self.assertIn("git_timeout", found["reasons"])
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("work", "gh", None))

        self.ledger("labuser")
        found = self.who(**options)
        self.assertEqual((found["user_id"], found["ask"], found["candidate"]), (None, "continuity", "work"))
        for text in (activation.ask_text(found, lambda user: "on --user " + user), activation._ask_for_status(found)):
            self.assertIn("git was too slow to read", text)
            self.assertIn("--user", text)

        self.ledger("Work")
        found = self.who(**options)
        self.assertEqual((found["user_id"], found["source"], found["ask"]), ("Work", "gh", None))

    def test_no_detected_id_asks_even_when_a_ledger_exists_and_never_lists_model_perf(self):
        self.ledger("dave")
        with patch.object(os, "listdir", side_effect=AssertionError("listed")):
            found = self.who()
        self.assertEqual((found["user_id"], found["source"], found["ask"]), (None, "none", "none"))
        self.assertNotIn("dave", json.dumps(found))

    def test_model_perf_files_that_are_not_ledgers_are_not_ids(self):
        for name in ("notes.txt", "-model-perf.csv", "x-model-perf.csv.bak", "README"):
            self.put(self.root / "model-perf" / name, "x")
        self.gh_user("alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["ask"]), ("alice", None))

    def test_a_symlinked_model_perf_directory_is_not_listed(self):
        elsewhere = self.base / "elsewhere"
        self.put(elsewhere / "bob-model-perf.csv", "x")
        try:
            (self.root / "model-perf").symlink_to(elsewhere)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.gh_user("alice")
        found = self.who()
        self.assertEqual((found["user_id"], found["others"]), ("alice", []))

    def test_the_operating_system_user_name_is_never_used(self):
        env = dict(self.env, USER="osuser-sentinel", LOGNAME="osuser-sentinel", USERNAME="osuser-sentinel")
        found = self.who(env=env)
        self.assertIsNone(found["user_id"])
        self.assertNotIn("osuser-sentinel", json.dumps(found))

    def test_the_continuity_policy_lives_behind_one_switch_point(self):
        self.ledger("bob")
        self.gh_user("alice")
        with patch.object(activation, "_continuity_policy", return_value="adopt_detected"):
            found = self.who()
        self.assertEqual((found["user_id"], found["ask"]), ("alice", None))
        self.assertIn("bob", found["note"])
        with patch.object(activation, "_continuity_policy", return_value="ask"):
            self.assertEqual(self.who()["ask"], "continuity")


class IdentityPromptDiscoveryTests(unittest.TestCase):
    def test_all_five_direct_identity_prompt_cases_are_discoverable(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        discovered = {case._testMethodName for group in suite for case in group}
        self.assertLessEqual({
            "test_none_text_asks_once_and_names_the_ready_command",
            "test_none_text_never_names_an_existing_ledger",
            "test_continuity_text_offers_both_choices",
            "test_continuity_text_with_several_ledgers_asks_which_is_theirs",
            "test_nothing_to_ask_is_no_text",
        }, discovered)


class DirectAskTextTests(UserSandbox):
    def command(self, user):
        return "ON --user " + user

    def test_none_text_asks_once_and_names_the_ready_command(self):
        text = activation.ask_text({"ask": "none", "others": [], "candidate": None}, self.command)
        self.assertIn("could not find a GitHub or GitLab user id", text)
        self.assertIn("Ask the user once", text)
        self.assertIn("ON --user <your-id>", text)
        self.assertIn("OPTIMAX_USER", text)
        self.assertIn("remembers", text)

    def test_none_text_never_names_an_existing_ledger(self):
        text = activation.ask_text({"ask": "none", "others": ["dave"], "candidate": None}, self.command)
        self.assertNotIn("dave", text)

    def test_continuity_text_offers_both_choices(self):
        text = activation.ask_text({"ask": "continuity", "others": ["bob"], "candidate": "alice"}, self.command)
        self.assertIn("ledger for bob", text)
        self.assertIn("your GitHub id is alice", text)
        self.assertIn("ON --user bob", text)
        self.assertIn("ON --user alice", text)
        self.assertIn("continue the existing history", text)
        self.assertIn("start a new ledger", text)

    def test_continuity_text_with_several_ledgers_asks_which_is_theirs(self):
        text = activation.ask_text({"ask": "continuity", "others": ["bob", "carol"], "candidate": "alice"},
                                   self.command)
        self.assertIn("bob, carol", text)
        self.assertIn("ON --user <chosen-id>", text)
        self.assertIn("ON --user alice", text)

    def test_continuity_text_with_no_known_ledgers_does_not_name_an_empty_list(self):
        result = {"ask": "continuity", "others": [], "candidate": "alice",
                  "reasons": ["ledger_listing_incomplete"]}
        text = activation.ask_text(result, self.command)
        self.assertNotIn("ledgers for  and", text)
        self.assertIn("could not list", text)
        self.assertIn("your GitHub id is alice", text)
        self.assertIn("ON --user <your-id>", text)
        status_text = activation._ask_for_status(result)
        self.assertNotIn("ledgers for  and", status_text)
        self.assertIn("could not list", status_text)
        self.assertIn("your GitHub id is alice", status_text)

    def test_nothing_to_ask_is_no_text(self):
        self.assertIsNone(activation.ask_text({"ask": None, "others": [], "candidate": None}, self.command))

class HookUserTests(UserSandbox):
    """SessionStart context: the resolved id line, the ask texts, and what the hook may and may not do."""

    def setUp(self):
        super().setUp()
        self.env["CLAUDE_PROJECT_DIR"] = str(self.root)
        self.env["OPTIMAX_DEFAULT"] = "on"

    def payload(self, source="startup", **extra):
        data = {"hook_event_name": "SessionStart", "source": source, "session_id": "sess-123", "cwd": str(self.root)}
        data.update(extra)
        return data

    def text(self, source="startup", env=None, **extra):
        out = activation.hook_output(self.payload(source, **extra), env=env if env is not None else self.env,
                                     home=self.home)
        if out is None:
            return None
        text = out["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(text), activation.HOOK_CONTEXT_LIMIT)
        return text

    def test_a_detected_id_is_stated_and_used_in_the_commands(self):
        # Existing stop hints are explicitly arguments to the already-loaded skill.
        ALLOWLIST = {
            "off --scope project": "standing-default stop hint refers to the loaded skill",
            "off --scope user": "standing-default stop hint refers to the loaded skill",
        }
        state = activation.resolve(self.root, env={}, home=self.home)
        variants = [
            ("environment on", dict(state, default="on", source="env"), False),
            ("project on", dict(state, default="on", source="project"), False),
            ("user on", dict(state, default="on", source="user"), False),
            ("reconfirm", dict(state, reconfirm_scopes=["project", "user"]), False),
            ("corrupt", dict(state, project_issue="corrupt_pref"), False),
            ("foreign", dict(state, project_issue="foreign_pref"), False),
            ("suggest", dict(state, suggest=True), False),
            ("ledger", state, True),
        ]
        self.gh_user("alice")
        for host, invoke in (("claude", "/optimax:optimax"), ("codex", "$optimax")):
            for label, variant, ledger in variants:
                for source in ("startup", "clear", "resume", "compact", "unknown"):
                    data = self.payload(source, transcript_path=str(self.home / ("." + host) / "session"))
                    with self.subTest(host=host, variant=label, source=source), \
                            patch.object(activation, "_hook_project", return_value=(self.root, variant, ledger)):
                        text = activation._hook_text(data, self.env, self.home) or ""
                        for command in re.findall(r"`([^`\n]*--scope[^`\n]*)`", text):
                            if label.endswith(" on") and command in ALLOWLIST:
                                continue
                            self.assertTrue(command.startswith((invoke + " ", "python3 ")), command)
                        if source in ("startup", "clear") and label in ("corrupt", "foreign"):
                            self.assertIn("`%s off --scope project`" % invoke, text)

        self.gh_user("alice")
        text = self.text()
        self.assertIn("Optimax user id: alice (from the GitHub CLI login). Use it as --user; do not ask the user "
                      "for an id.", text)
        self.assertIn("on --user alice --source auto:env", text)
        status = [w for w in _hostcase.printed_commands(text)
                  if len(w) >= 4 and w[0] == "python3" and w[3].endswith("performance.py") and "status" in w]
        self.assertEqual(len(status), 1, text)
        words = status[0]  # no --user: P3-05
        self.assertEqual(words[words.index("--root") + 1], _hostcase.expected_root(self.root))
        self.assertEqual(words[words.index("--session") + 1], "sess-123")
        self.assertNotIn("--user", words)
        self.assertNotIn("<user>", text)
        self.assertNotIn("<your-id>", text)
        self.assertNotIn("could not find", text)

    def test_the_source_is_named_in_plain_words(self):
        cases = []
        self.gh_user("ghuser")
        cases.append(("the GitHub CLI login", dict(self.env)))
        cases.append(("OPTIMAX_USER", dict(self.env, OPTIMAX_USER="envuser")))
        for words, env in cases:
            with self.subTest(words=words):
                self.assertIn("(from %s)" % words, self.text(env=env))
        (self.gh / "hosts.yml").unlink()
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: lab\n")
        self.assertIn("(from the GitLab CLI login)", self.text())
        (self.glab / "config.yml").unlink()
        self.env["PATH"] = self.fake_git("printf 'gitu\\n'\n")
        with patch.object(activation, "_HOOK_GIT_TIMEOUT", 10.0):  # this test checks the label, not timing
            self.assertIn("(from git config github.user)", self.text())
        self.env["PATH"] = str(self.nobin)
        self.put(self.user_file(), record("off", "user", user="userrec"))
        self.assertIn("(from your preferences)", self.text())
        self.put(self.project_file(), record("on", user="projrec"))
        self.assertIn("(from this project's saved id)", self.text())
        activation.write_pin(self.root, "pinned", now=NOW)
        text = self.text()
        # PX-03: the standing default belongs to projrec; a different pin is named, never used for `on --source`.
        self.assertIn("Optimax user id: projrec (from this project's saved id)", text)
        self.assertIn("This project's saved id is pinned, but the standing default belongs to projrec", text)
        self.assertIn("on --user projrec --source auto:project", text)
        self.assertNotIn("--user pinned", text)

    def test_the_resume_and_compact_texts_state_the_id_too(self):
        self.gh_user("alice")
        for source in ("resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                self.assertIn("Optimax user id: alice (from the GitHub CLI login)", text)
                self.assertIn("--user alice", text)

    def test_a_ledger_without_a_default_gets_the_id_line_on_resume(self):
        del self.env["OPTIMAX_DEFAULT"]
        self.ledger("alice")
        self.gh_user("alice")
        text = self.text("resume")
        self.assertIn("Optimax user id: alice (from the GitHub CLI login)", text)

    def test_no_id_asks_once_with_one_ready_command(self):
        text = self.text()
        self.assertIn("Optimax could not find a GitHub or GitLab user id on this machine. Ask the user once", text)
        self.assertIn("model-perf/<id>-model-perf.csv", text)
        self.assertIn("export OPTIMAX_USER", text)
        on = [w for w in _hostcase.printed_commands(text)
              if len(w) >= 4 and w[0] == "python3" and w[3].endswith("performance.py") and "on" in w]
        self.assertEqual(len(on), 1, text)
        words = on[0]
        self.assertEqual(words[words.index("--root") + 1], _hostcase.expected_root(self.root))
        self.assertEqual(words[words.index("--session") + 1], "sess-123")
        self.assertEqual(words[words.index("--user") + 1], "<your-id>")
        self.assertEqual(words[words.index("--source") + 1], "auto:env")
        self.assertEqual(words[words.index("--platform") + 1], "<claude|codex>")
        self.assertNotIn("Optimax user id:", text)

    def test_a_lone_foreign_ledger_is_a_continuity_question_not_an_adoption(self):
        del self.env["OPTIMAX_DEFAULT"]
        self.ledger("bob")
        self.gh_user("alice")
        text = self.text("resume")
        self.assertIn("This project has a ledger for bob and your GitHub id is alice. Ask the user once which id is "
                      "theirs", text)
        # P3-01: no standing default here, so no `on` command is printed; only the id for `status` is asked.
        self.assertNotRegex(text, r"\bon --user")
        self.assertNotIn("--source", text)
        self.assertIn("--user <user> --session sess-123 status", text)
        self.assertNotIn("Optimax user id:", text)

    def test_unverified_team_sync_does_not_suppress_the_continuity_question(self):
        del self.env["OPTIMAX_DEFAULT"]
        self.ledger("bob")
        self.sync_on()
        self.gh_user("alice")
        text = self.text("resume")
        self.assertIn("This project has a ledger for bob and your GitHub id is alice. Ask the user once", text)
        self.assertIn("--user <user> --session sess-123 status", text)
        self.assertNotIn("Optimax user id: alice", text)

    def test_an_unsafe_environment_user_is_reported_and_never_replaced_by_a_guess(self):
        self.gh_user("alice")
        text = self.text(env=dict(self.env, OPTIMAX_USER="not valid!"))
        self.assertIn("OPTIMAX_USER is set but is not a valid user id", text)
        self.assertNotIn("Optimax user id:", text)
        self.assertNotIn("--user alice", text)

    def test_the_operating_system_user_name_never_appears(self):
        env = dict(self.env, USER="osuser-sentinel", LOGNAME="osuser-sentinel", USERNAME="osuser-sentinel")
        self.assertNotIn("osuser-sentinel", self.text(env=env))
        self.gh_user("alice")
        self.assertNotIn("osuser-sentinel", self.text(env=env))

    def test_the_hook_writes_nothing(self):
        self.gh_user("alice")
        self.ledger("alice")
        before = (base.snapshot(self.root), base.snapshot(self.home), base.snapshot(self.gh))
        self.text()
        self.text("resume")
        self.assertEqual((base.snapshot(self.root), base.snapshot(self.home), base.snapshot(self.gh)), before)

    def test_nothing_is_resolved_and_no_process_starts_when_the_hook_has_nothing_to_say(self):
        del self.env["OPTIMAX_DEFAULT"]
        marker = self.base / "git-ran"
        self.env["PATH"] = self.fake_git("/usr/bin/touch %s\n" % shlex.quote(str(marker)))
        self.assertIsNone(self.text())
        self.assertIsNone(self.text("resume"))
        self.assertFalse(marker.exists())
        # control: the same fake does run when git is allowed, so the line above can tell
        self.who(allow_git=True, git_timeout=10.0)
        self.assertTrue(marker.exists())

    def test_a_slow_git_costs_the_hook_at_most_its_half_second_budget(self):
        self.env["PATH"] = self.fake_git("/bin/sleep 5\nprintf 'late\\n'\n")
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: LabUser\n")
        started = time.monotonic()
        text = self.text()
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIn("git was too slow to read", text)
        self.assertNotIn("Optimax user id:", text)
        self.assertIn("Ask the user once", text)
        self.assertIn("OPTIMAX_USER", text)
        self.assertIn("on --user <your-id>", text)

        # With no standing default, a matching lower-ranked ledger must still trigger the status-only ask.
        del self.env["OPTIMAX_DEFAULT"]
        self.ledger("labuser")
        text = self.text("resume")
        self.assertIn("git was too slow to read", text)
        self.assertNotIn("labuser", text)
        self.assertIn("Ask the user once", text)
        self.assertIn("OPTIMAX_USER", text)
        self.assertIn("--user <user> --session sess-123 status", text)
        self.assertNotIn("on --user", text)

    def test_git_is_still_consulted_for_matching_when_gh_names_a_user(self):
        marker = self.base / "git-ran"
        self.gh_user("alice")
        self.env["PATH"] = self.fake_git("/usr/bin/touch %s\nprintf 'someone\\n'\n" % shlex.quote(str(marker)))
        with patch.object(activation, "_HOOK_GIT_TIMEOUT", 10.0):
            text = self.text()
        self.assertIn("Optimax user id: alice", text)
        self.assertTrue(marker.exists(), "git is consulted for matching candidates in the hook (design section 2)")


class GuardFormUserTests(UserSandbox):
    def test_the_env_user_mapping_is_the_only_input_for_the_environment(self):
        self.gh_user("alice")
        found = activation.resolve_user(self.root, env={"GH_CONFIG_DIR": str(self.gh), "OPTIMAX_USER": "zed"},
                                        home=self.home, allow_git=False)
        self.assertEqual((found["user_id"], found["source"]), ("zed", "env"))



class UserCommandLineTests(UserSandbox):
    def test_the_user_subcommand_prints_the_resolution_as_json(self):
        self.gh_user("alice")
        done = self.cli("user", "--root", str(self.root))
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual((data["user_id"], data["source"], data["ask"]), ("alice", "gh", None))
        self.assertEqual(set(data), {"user_id", "source", "note", "ask", "others", "reasons", "candidate"})

    def test_the_subcommand_reports_the_ask_state(self):
        done = self.cli("user", "--root", str(self.root))
        data = json.loads(done.stdout)
        self.assertEqual((data["user_id"], data["ask"]), (None, "none"))

        # The same CLI with process creation instrumented must not try the Git fallback.
        with patch.dict(os.environ, dict(self.env, HOME=str(self.home)), clear=True), \
                patch("subprocess.Popen") as spawn, patch("builtins.print") as output:
            spawn.return_value.communicate.return_value = (b"gituser\n", b"")
            spawn.return_value.returncode = 0
            self.assertEqual(activation.main(["user", "--root", str(self.root)]), 0)
        spawn.assert_not_called()
        result = json.loads(output.call_args.args[0])
        self.assertEqual((result["user_id"], result["ask"]), (None, "none"))

    def test_a_bad_root_is_an_error(self):
        done = self.cli("user", "--root", str(self.base / "missing"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("error:", done.stderr)

    def test_it_writes_nothing(self):
        self.gh_user("alice")
        before = (base.snapshot(self.root), base.snapshot(self.home))
        self.cli("user", "--root", str(self.root))
        self.assertEqual((base.snapshot(self.root), base.snapshot(self.home)), before)

    def cli(self, *arguments):
        import subprocess
        environment = {"PATH": str(self.nobin), "HOME": str(self.home), "GH_CONFIG_DIR": str(self.gh),
                       "GLAB_CONFIG_DIR": str(self.glab)}
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            environment["SYSTEMROOT"] = systemroot
        return subprocess.run([sys.executable, "-I", "-B", str(base.SCRIPT), *arguments], capture_output=True,
                              text=True, env=environment, timeout=30)

    def test_help_lists_the_subcommand(self):
        done = self.cli("--help")
        self.assertIn("user", done.stdout)


# ---------------------------------------------------------------- 0.7.6 pre-sweep repairs (R5)


class HookSandbox(UserSandbox):
    """A project with no standing default unless a test writes one; every id source is a fixture."""

    def setUp(self):
        super().setUp()
        self.env["CLAUDE_PROJECT_DIR"] = str(self.root)

    def transcript(self, host="claude"):
        directory = ".claude" if host == "claude" else ".codex"
        return str(self.home / directory / "projects" / "p" / "sess.jsonl")

    def payload(self, source="startup", host="claude", **extra):
        data = {"hook_event_name": "SessionStart", "source": source, "session_id": "sess-123",
                "cwd": str(self.root), "transcript_path": self.transcript(host)}
        data.update(extra)
        return data

    def text(self, source="startup", env=None, host="claude", **extra):
        out = activation.hook_output(self.payload(source, host, **extra), env=env if env is not None else self.env,
                                     home=self.home)
        if out is None:
            return None
        return out["hookSpecificOutput"]["additionalContext"]

    @staticmethod
    def commands(text):
        return [span for span in re.findall(r"`([^`]+)`", text) if span.startswith("python3 ")]

    def status_commands(self, text):
        return [w for w in _hostcase.printed_commands(text)
                if len(w) >= 4 and w[0] == "python3" and w[3].endswith("performance.py") and "status" in w]

    def run_command(self, command, env=None):
        """Run one printed command with this interpreter; the environment is the fixture one."""
        words = _hostcase.split(command)
        self.assertEqual(words[:3], ["python3", "-I", "-B"], command)
        process_env = {"HOME": str(self.home), "PATH": str(self.nobin), "GH_CONFIG_DIR": str(self.gh),
                       "GLAB_CONFIG_DIR": str(self.glab), "CODEX_HOME": str(self.home / ".codex")}
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            process_env["SYSTEMROOT"] = systemroot
        process_env.update(env or {})
        done = subprocess.run([sys.executable] + words[1:], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, env=process_env, timeout=60)
        self.assertEqual(done.returncode, 0, "%s\n%s\n%s" % (command, done.stdout, done.stderr))
        return json.loads(done.stdout)


class StandingDefaultUserTests(HookSandbox):
    """PX-03 / P3-05: with a standing default on, the printed commands name the default's own user id."""

    def setUp(self):
        super().setUp()
        self.put(self.project_file(), record("on", user="alice"))

    def test_the_on_command_names_the_default_user_when_the_project_pin_differs(self):
        activation.write_pin(self.root, "bob", now=NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                self.assertIn("on --user alice --source auto:project --platform claude", text)
                self.assertNotIn("--user bob", text)
                self.assertIn("This project's saved id is bob, but the standing default belongs to alice", text)

    def test_no_pin_note_when_the_pin_is_the_default_user(self):
        activation.write_pin(self.root, "alice", now=NOW)
        text = self.text()
        self.assertIn("on --user alice --source auto:project --platform claude", text)
        self.assertNotIn("saved id is", text)

    def test_the_status_command_names_the_default_user_when_the_pin_differs(self):
        # P3-C2R1-01: the default is alice and the pin is bob; status without --user would resolve bob, so it names alice.
        activation.write_pin(self.root, "bob", now=NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                status = self.status_commands(text)
                self.assertEqual(len(status), 1, text)
                words = status[0]
                self.assertTrue(words[3].endswith("performance.py"))
                self.assertEqual(words[words.index("--root") + 1], _hostcase.expected_root(self.root))
                self.assertEqual(words[words.index("--user") + 1], "alice")
                self.assertEqual(words[words.index("--session") + 1], "sess-123")
                self.assertNotRegex(text, r"--user bob")

    def test_the_status_command_has_no_user_when_the_pin_is_the_default_user_so_the_session_ledger_applies(self):
        # P3-05: the controller finds the ledger that already holds the session before the saved id, and the saved id is
        # the default's own id here, so status is printed without --user.
        activation.write_pin(self.root, "alice", now=NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                status = self.status_commands(text)
                self.assertEqual(len(status), 1, text)
                words = status[0]
                self.assertEqual(words[words.index("--root") + 1], _hostcase.expected_root(self.root))
                self.assertEqual(words[words.index("--session") + 1], "sess-123")
                self.assertNotIn("--user", words)
                self.assertNotRegex(text, r"--user \S+ --session sess-123 status")

    def test_a_user_scope_default_names_its_own_user_too(self):
        self.project_file().unlink()
        self.put(self.user_file(), record("on", "user", user="carol"))
        activation.write_pin(self.root, "bob", now=NOW)
        text = self.text()
        self.assertIn("on --user carol --source auto:user --platform claude", text)
        self.assertIn("standing default belongs to carol", text)

    def activate_and_check(self, env, pin=None):
        if pin:
            activation.write_pin(self.root, pin, now=NOW)
        startup = self.text("startup", env=env)
        for command in self.commands(startup):
            self.assertNotIn("<", command)  # every printed command is runnable as it stands
        status, on = None, None
        for command in self.commands(startup):
            if command.endswith(" status"):
                status = command
            elif " on --user" in command:
                on = command
        self.assertIsNotNone(status, startup)
        self.assertIsNotNone(on, startup)
        self.assertEqual(self.run_command(status)["session_state"], "unset")
        self.assertEqual(self.run_command(on)["session_state"], "on")
        for source in ("resume", "compact"):
            later = self.text(source, env=env)
            for command in self.commands(later):
                self.assertNotIn("<", command)
                if command.endswith(" status"):  # the on command is only for an unset session: it is refused now
                    self.assertEqual(self.run_command(command)["session_state"], "on", command)

    def test_every_printed_command_exits_zero_when_the_pin_differs(self):
        self.activate_and_check(dict(self.env), pin="bob")

    def test_every_printed_command_exits_zero_without_a_pin(self):
        self.activate_and_check(dict(self.env))

    def test_every_printed_command_exits_zero_for_a_user_scope_default(self):
        self.project_file().unlink()
        self.put(self.user_file(), record("on", "user", user="carol"))
        self.activate_and_check(dict(self.env), pin="bob")


class SessionHolderUserTests(HookSandbox):
    """P3-C3R1-01: a ledger that already holds the session is the id the controller uses, so the printed status and on
    commands take no --user and the holder wins over the standing default. Without a holder, a standing default under
    another id still names its own id (P3-C2R1-01)."""

    def setUp(self):
        super().setUp()
        self.put(self.user_file(), record("on", "user", user="bob"))

    def controller(self, *arguments):
        """Run performance.py for this project as a printed command does (the real controller writes the ledger)."""
        words = ["python3", "-I", "-B", str(base.SCRIPTS / "performance.py"), "--root", str(self.root)]
        return self.run_command(" ".join(shlex.quote(word) for word in words + list(arguments)))

    def hold(self, user, *flags):
        return self.controller("--session", "sess-123", "--user", user, *flags, "on", "--platform", "claude")

    def printed(self, text):
        """The one status and the one on command printed in the hook text."""
        commands = self.commands(text)
        status = [command for command in commands if command.endswith(" status")]
        on = [command for command in commands if re.search(r" on --(platform|user) ", command)]
        self.assertEqual((len(status), len(on)), (1, 1), text)
        return status[0], on[0]

    def test_case_mismatched_env_id_names_the_holder_spelling_in_the_printed_status(self):
        # fh/F-PXa-3: OPTIMAX_USER wins over the session holder in resolve_user, but only in letter case here.
        # The printed status must still name the holder's spelling, or the controller refuses it for case.
        self.hold("alice")
        env = dict(self.env, OPTIMAX_USER="Alice")
        text = self.text("resume", env=env)
        self.assertIsNotNone(text)
        status = [command for command in self.commands(text) if command.endswith(" status")][0]
        self.assertIn("--user alice --session sess-123 status", status)
        self.assertNotIn("finds it by itself", text)
        self.assertNotIn("--user Alice", text)
        self.assertIn("already recorded under alice", text)

    def test_case_mismatched_env_default_id_names_the_holder_spelling_without_the_source_flag(self):
        # A standing default whose owner is the holder's id in another letter case than OPTIMAX_USER:
        # resolve() gates the default off on the case mismatch, so use a default under the env spelling itself.
        # The mismatch branch must name the holder in status and on, and drop --source (an auto:* on is refused
        # for an id other than the default's own spelling).
        self.put(self.user_file(), record("on", "user", user="Alice"))
        self.hold("alice")
        env = dict(self.env, OPTIMAX_USER="Alice")
        text = self.text("startup", env=env)
        self.assertIsNotNone(text)
        status = [command for command in self.commands(text) if command.endswith(" status")][0]
        self.assertIn("--user alice --session sess-123 status", status)
        self.assertNotIn("--source", text)
        self.assertIn("on --user alice", text)
        self.assertNotIn("finds it by itself", text)

    def test_the_printed_status_reports_on_for_a_session_held_under_the_pin(self):
        activation.write_pin(self.root, "carol", now=NOW)
        self.hold("carol")
        text = self.text("resume")
        status, on = self.printed(text)
        self.assertNotIn("--user", status)
        self.assertNotIn("--user", on)
        self.assertNotIn("--source", on)  # the default belongs to bob: an auto:user `on` would be refused for carol
        self.assertIn("Optimax user id: carol (from the ledger that already holds this session)", text)
        self.assertIn("This session is already recorded under carol", text)
        done = self.run_command(status)
        self.assertEqual((done["session_state"], done["user_id"]), ("on", "carol"))

    def test_the_printed_status_then_on_never_hit_a_second_user_refusal(self):
        activation.write_pin(self.root, "carol", now=NOW)
        self.hold("carol")
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                status, on = self.printed(self.text(source))
                self.assertEqual(self.run_command(status)["session_state"], "on")
                # a refusal here ("recorded under user carol") fails the run; on an already-on session it is a no-op
                done = self.run_command(on)
                self.assertEqual((done["session_state"], done["user_id"]), ("on", "carol"))

    def test_without_a_holder_the_printed_commands_name_the_default_user(self):
        activation.write_pin(self.root, "carol", now=NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                status, on = self.printed(text)
                self.assertIn("--user bob --session sess-123 status", status)
                self.assertIn("on --user bob --source auto:user --platform claude", on)
                self.assertIn("no ledger holds this session yet", text)
                self.assertNotIn("already recorded under", text)
        status, on = self.printed(self.text("resume"))
        self.assertEqual(self.run_command(status)["session_state"], "unset")
        done = self.run_command(on)
        self.assertEqual((done["session_state"], done["user_id"]), ("on", "bob"))

    def test_two_ledgers_holding_the_session_are_reported_instead_of_using_the_default_owner(self):
        activation.write_pin(self.root, "carol", now=NOW)
        self.hold("carol")
        self.hold("dana", "--allow-second-user")
        text = self.text("resume")
        self.assertIn("This session is already recorded under multiple user ids: carol, dana", text)
        self.assertNotIn("no ledger holds this session yet", text)
        self.assertNotIn("--user bob", text)
        self.assertNotIn("--source auto:user", text)
        self.assertIn("Ask the user to choose an existing holder", text)
        commands = re.findall(r"`([^`]*performance\.py[^`]* status)`", text)
        self.assertEqual(len(commands), 1, text)
        done = self.run_command(commands[0].replace("<user>", "carol"))
        self.assertEqual((done["session_state"], done["user_id"]), ("on", "carol"))

    def test_a_ledger_named_auto_is_never_the_session_holder(self):
        # `auto` is not a user id, so a ledger file named auto-model-perf.csv that holds the session counts for nothing.
        activation.write_pin(self.root, "carol", now=NOW)
        self.put(self.root / "model-perf" / "auto-model-perf.csv", 'x,"session":"sess-123"\n')
        text = self.text("resume")
        status, _on = self.printed(text)
        self.assertIn("--user bob --session sess-123 status", status)
        self.assertNotIn("user id: auto", text)
        self.assertNotIn("already recorded under", text)

    def test_reserved_legacy_holders_do_not_steal_the_real_holders_slot(self):
        import performance
        from _legacy_holder import write_legacy_holder

        activation.write_pin(self.root, "bob", now=NOW)
        write_legacy_holder(self.root, "carol", "sess-123")
        for user in ("auto", "AUTO", "Auto"):
            with self.subTest(user=user):
                reserved = write_legacy_holder(self.root, user, "sess-123")
                try:
                    with patch.object(activation, "_HOLDER_FILES", 1), patch.object(performance, "_HOLDER_FILES", 1):
                        status, on = self.printed(self.text())
                        self.assertNotIn("--user", status)
                        self.assertNotIn("--user", on)
                        self.assertEqual(performance._ledger_holders(reserved.parent, "sess-123"), ["carol"])
                    self.assertEqual(self.run_command(status)["user"], "carol")
                    self.assertEqual(self.run_command(on)["user"], "carol")  # also checks second-user refusal
                finally:
                    reserved.unlink()

    def two_holders(self):
        from _legacy_holder import write_legacy_holder
        activation.write_pin(self.root, "bob", now=NOW)
        write_legacy_holder(self.root, "carol", "sess-123")
        write_legacy_holder(self.root, "dana", "sess-123")

    def test_a_scan_cut_by_the_file_cap_names_no_session_holder(self):
        self.two_holders()
        with patch.object(activation, "_HOLDER_FILES", 1):
            text = self.text("resume")
        self.assertNotIn("user id: carol", text)
        self.assertNotIn("already recorded under carol", text)
        self.assertNotIn("--user carol", text)

    def test_a_file_capped_scan_falls_through_to_optimax_user(self):
        self.two_holders()
        env = dict(self.env, OPTIMAX_USER="alice")
        with patch.object(activation, "_HOLDER_FILES", 1):
            found = activation._hook_user(self.root, env, self.home, "sess-123")
            text = self.text("resume", env=env)
        self.assertEqual(found["user_id"], "alice")
        self.assertEqual(found["source"], "env")
        self.assertIn("scan was incomplete", found.get("note") or "")
        self.assertIn("--session sess-123 status", text)
        self.assertNotIn("Do not apply a standing default or activate until the holder is established", text)
        self.assertNotIn("user id: carol", text)
        self.assertNotIn("--user carol", text)

    def test_a_deadline_cut_scan_falls_through_to_optimax_user(self):
        self.two_holders()
        # the clock is in budget until the first ledger has been read, then past it, as in the test above
        state = {"late": False}
        real = activation._file_has_session

        def read_then_expire(*args, **kwargs):
            try:
                return real(*args, clock=lambda: 0.0)  # the file read itself is in budget
            finally:
                state["late"] = True

        env = dict(self.env, OPTIMAX_USER="alice")
        with patch.object(activation.time, "monotonic", lambda: 1000.0 if state["late"] else 0.0), \
                patch.object(activation, "_file_has_session", read_then_expire):
            found = activation._hook_user(self.root, env, self.home, "sess-123")
        self.assertEqual(found["user_id"], "alice")
        self.assertEqual(found["source"], "env")
        self.assertIn("scan was incomplete", found.get("note") or "")

    def test_an_enumeration_cut_scan_falls_through_to_optimax_user(self):
        self.two_holders()
        env = dict(self.env, OPTIMAX_USER="alice")
        with patch.object(activation, "_bounded_ledger_names", return_value=([], True)):
            found = activation._hook_user(self.root, env, self.home, "sess-123")
        self.assertEqual(found["user_id"], "alice")
        self.assertEqual(found["source"], "env")
        self.assertIn("scan was incomplete", found.get("note") or "")

    def test_a_scan_cut_by_the_deadline_names_no_session_holder(self):
        self.two_holders()
        # the clock is in budget until the first ledger has been read, then past it: carol is read, dana is not
        state = {"late": False}
        real = activation._file_has_session  # its own clock defaults to the real one: pass a fixed clock

        def read_then_expire(*args, **kwargs):
            try:
                return real(*args, clock=lambda: 0.0)  # the file read itself is in budget
            finally:
                state["late"] = True

        with patch.object(activation.time, "monotonic", lambda: 1000.0 if state["late"] else 0.0), \
                patch.object(activation, "_file_has_session", read_then_expire):
            found = activation._hook_user(self.root, self.env, self.home, "sess-123")
        self.assertNotEqual(found.get("source"), "session_ledger")
        self.assertNotEqual(found.get("user_id"), "carol")

    def test_byte_limited_holder_scan_is_incomplete_for_hook_and_controller(self):
        import performance
        from _legacy_holder import write_legacy_holder

        write_legacy_holder(self.root, "carol", "sess-123")
        activation.write_pin(self.root, "alice", now=NOW)
        with patch.object(activation, "_HOLDER_BYTES", 100):
            self.assertEqual(activation.session_holders(self.root, "sess-123", with_incomplete=True), ([], True))
            self.assertEqual(performance._ledger_scan(self.root / "model-perf", "sess-123"), ([], True))
            with self.assertRaisesRegex(ValueError, "byte limit"):
                performance.Engine(self.root, "bob")._refuse_second_user("sess-123")
            for source in ("startup", "resume"):
                text = self.text(source)
                self.assertNotIn("no ledger holds this session yet", text)
                self.assertNotIn("--user bob", text)
                self.assertIn("incomplete", text)

    def test_the_holder_scan_reports_whether_it_was_cut_short(self):
        self.two_holders()
        self.assertEqual(activation.session_holders(self.root, "sess-123", with_incomplete=True),
                         (["carol", "dana"], False))
        with patch.object(activation, "_HOLDER_FILES", 1):
            self.assertEqual(activation.session_holders(self.root, "sess-123", with_incomplete=True),
                             (["carol"], True))
        self.assertEqual(activation.session_holders(self.root, "sess-123"), ["carol", "dana"])

    def test_a_complete_scan_with_one_holder_still_names_it(self):
        from _legacy_holder import write_legacy_holder
        activation.write_pin(self.root, "bob", now=NOW)
        write_legacy_holder(self.root, "carol", "sess-123")
        self.assertEqual(activation.session_holders(self.root, "sess-123"), ["carol"])
        text = self.text("resume")
        self.assertIn("Optimax user id: carol (from the ledger that already holds this session)", text)

    def test_the_hook_scan_finds_the_same_ledgers_as_the_controller(self):
        # Parity on actual session events, imported records, a longer session id, a reserved name,
        # a directory, a malformed ledger, a non-ledger and a symbolic link (where available).
        import performance
        from _legacy_holder import write_legacy_holder

        directory = self.root / "model-perf"
        write_legacy_holder(self.root, "carol", "sess-123")
        write_legacy_holder(self.root, "dana", "sess-123", enabled=False)
        write_legacy_holder(self.root, "bob", "sess-1234")
        performance.Engine(self.root, "archive").import_history([{"session": "sess-123"}])
        self.put(directory / "malformed-model-perf.csv", 'h\nrow,{"session":"sess-123"}\n')
        self.put(directory / "auto-model-perf.csv", 'h\n"session":"sess-123"\n')
        self.put(directory / "notes.txt", '"session":"sess-123"')
        (directory / "erin-model-perf.csv").mkdir()
        try:
            os.symlink(directory / "carol-model-perf.csv", directory / "frank-model-perf.csv")
        except (OSError, NotImplementedError):
            pass  # no symbolic links here: the other files still decide
        expected = performance._ledger_holders(directory, "sess-123")
        self.assertEqual(expected, ["carol", "dana"])
        self.assertEqual(activation.session_holders(self.root, "sess-123"), expected)
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            self.assertEqual(activation.session_holders(self.root, "sess-123"), expected)
            self.assertEqual(performance._ledger_holders(directory, "sess-123"), expected)

    @_hostcase.needs_symlinks
    def test_neither_holder_scan_follows_a_directory_or_ledger_link(self):
        import performance
        external = self.base / "external"
        target = external / "carol-model-perf.csv"
        self.put(target, 'row,{"session":"sess-123"}\n')
        directory = self.root / "model-perf"
        for location in ("directory", "leaf"):
            with self.subTest(link=location):
                if location == "directory":
                    link = directory
                    link.symlink_to(external, target_is_directory=True)
                else:
                    directory.mkdir()
                    link = directory / target.name
                    link.symlink_to(target)
                try:
                    self.assertEqual(activation.session_holders(self.root, "sess-123"), [])
                    self.assertEqual(performance._ledger_holders(directory, "sess-123"), [])
                    self.assertNotIn("already recorded under carol", self.text())
                finally:
                    link.unlink()

    def test_a_session_key_split_across_reads_is_still_found(self):
        needle = '"session":"sess-123"'
        path = self.root / "model-perf" / "split-model-perf.csv"
        for lead in range(10):
            with self.subTest(lead=lead):
                self.put(path, "a" * lead + needle + "c")
                self.assertTrue(activation._file_holds(str(path), (needle.encode("utf-8"),), chunk=3))
                self.put(path, "a" * lead + needle[:-1] + "c")
                self.assertFalse(activation._file_holds(str(path), (needle.encode("utf-8"),), chunk=3))


class NoDefaultNoOnCommandTests(HookSandbox):
    """P3-01: without a standing default the hook never prints a ready `on` command."""

    def assert_no_on_command(self, text):
        self.assertIsNotNone(text)
        for command in self.commands(text):
            self.assertNotRegex(command, r"\bon\b", command)
        self.assertNotIn("--source", text)
        self.assertNotRegex(text, r"\bon --user")

    def test_an_unknown_id_asks_only_for_the_status_id(self):
        self.ledger("bob")  # model-perf/ exists, nobody is detected, no default
        for source in ("resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                self.assert_no_on_command(text)
                self.assertIn("could not find a GitHub or GitLab user id", text)
                self.assertIn("Ask the user once", text)
                self.assertIn("--user <user> --session sess-123 status", text)
                self.assertIn("in the status command. Run `", text)

    def test_a_continuity_choice_asks_only_for_the_status_id(self):
        self.ledger("bob")
        self.gh_user("alice")
        for source in ("resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source)
                self.assert_no_on_command(text)
                self.assertIn("This project has a ledger for bob and your GitHub id is alice. Ask the user once", text)
                self.assertIn("--user <user> --session sess-123 status", text)

    def test_several_ledgers_ask_only_for_the_status_id(self):
        self.ledger("bob")
        self.ledger("carl")
        self.gh_user("alice")
        self.assert_no_on_command(self.text("resume"))

    def test_an_invalid_environment_user_asks_for_the_status_id_only(self):
        self.ledger("bob")
        text = self.text("resume", env=dict(self.env, OPTIMAX_USER="not valid!"))
        self.assert_no_on_command(text)
        self.assertIn("OPTIMAX_USER is set but is not a valid user id", text)

    def test_a_known_id_status_command_has_no_user(self):
        self.ledger("alice")
        self.gh_user("alice")
        text = self.text("resume")
        self.assert_no_on_command(text)
        self.assertIn("Optimax user id: alice (from the GitHub CLI login)", text)
        status = self.status_commands(text)
        self.assertEqual(len(status), 1, text)
        words = status[0]
        self.assertEqual(words[words.index("--root") + 1], _hostcase.expected_root(self.root))
        self.assertEqual(words[words.index("--session") + 1], "sess-123")
        self.assertNotIn("--user", words)
        self.assertNotRegex(text, r"--user \S+ --session sess-123 status")

    def test_a_standing_default_that_is_on_still_prints_its_on_command(self):
        self.put(self.project_file(), record("on", user="alice"))
        self.assertIn("on --user alice --source auto:project", self.text("resume"))


class HostDetectionTests(HookSandbox):
    """P3-06: the host comes from the transcript path under $CODEX_HOME or $CLAUDE_CONFIG_DIR, or a null transcript."""

    def setUp(self):
        super().setUp()
        self.other = self.base / "other"
        self.other.mkdir()
        activation.write_default(self.other, "project", "bob", True, env={}, home=self.home, now=NOW)
        self.put(self.project_file(), record("on", user="alice"))

    def codex_payload(self, **extra):
        data = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "sess-123",
                "cwd": str(self.other)}
        data.update(extra)
        return data

    def context(self, payload, env):
        out = activation.hook_output(payload, env=env, home=self.home)
        return out["hookSpecificOutput"]["additionalContext"] if out else None

    def test_a_transcript_under_a_custom_codex_home_is_codex(self):
        custom = self.base / "stores" / "agent-home"
        env = dict(self.env, CODEX_HOME=str(custom))
        text = self.context(self.codex_payload(transcript_path=str(custom / "sessions" / "2026" / "rollout-1.jsonl")),
                            env)
        self.assertIn("--root " + _hostcase.quote(str(self.other)), text)
        self.assertNotIn(str(self.root), text)
        self.assertIn("--platform codex", text)

    def test_a_transcript_under_a_custom_claude_config_dir_is_claude(self):
        custom = self.base / "stores" / "cfg"
        env = dict(self.env, CLAUDE_CONFIG_DIR=str(custom))
        text = self.context(self.codex_payload(transcript_path=str(custom / "projects" / "p" / "s.jsonl")), env)
        self.assertIn("--root " + _hostcase.quote(_hostcase.expected_root(self.root)), text)
        self.assertIn("--platform claude", text)

    def test_a_null_transcript_on_a_codex_payload_does_not_let_the_claude_project_dir_win(self):
        text = self.context(self.codex_payload(transcript_path=None), self.env)
        self.assertIn("--root " + _hostcase.quote(str(self.other)), text)
        self.assertNotIn(str(self.root), text)
        self.assertIn("--platform codex", text)

    def test_a_turn_id_marks_a_codex_payload(self):
        text = self.context(self.codex_payload(turn_id="t-1"), self.env)
        self.assertIn("--root " + _hostcase.quote(str(self.other)), text)

    def test_a_null_transcript_with_an_unusable_cwd_may_still_use_the_project_dir(self):
        text = self.context(self.codex_payload(transcript_path=None, cwd="relative"), self.env)
        self.assertIn("--root " + _hostcase.quote(_hostcase.expected_root(self.root)), text)

    def test_a_payload_without_a_transcript_key_keeps_the_claude_project_dir_first(self):
        text = self.context(self.codex_payload(), self.env)
        self.assertIn("--root " + _hostcase.quote(_hostcase.expected_root(self.root)), text)

    def test_the_literal_dot_dirs_still_name_the_host(self):
        for host, directory in (("codex", ".codex"), ("claude", ".claude")):
            with self.subTest(host=host):
                path = str(self.home / directory / "sessions" / "r.jsonl")
                self.assertEqual(activation._hook_host({"transcript_path": path}, {}), host)

    def test_the_environment_homes_outrank_a_misleading_dot_dir(self):
        custom = self.base / ".claude" / "codexdata"
        path = str(custom / "sessions" / "r.jsonl")
        self.assertEqual(activation._hook_host({"transcript_path": path}, {"CODEX_HOME": str(custom)}), "codex")


class AutoIsNotAUserTests(HookSandbox):
    """P2-09: `auto`, in any case, means unset; it is never a literal user id."""

    def test_the_environment_value_auto_resolves_like_unset(self):
        self.gh_user("alice")
        for value in ("auto", "AUTO", "Auto"):
            with self.subTest(value=value):
                found = self.who(env=dict(self.env, OPTIMAX_USER=value))
                self.assertEqual((found["user_id"], found["source"]), ("alice", "gh"))

    def test_the_flag_value_auto_resolves_in_any_case(self):
        self.gh_user("alice")
        for value in ("auto", "AUTO", "Auto"):
            with self.subTest(value=value):
                found = self.who(explicit=value)
                self.assertEqual((found["user_id"], found["source"]), ("alice", "gh"))

    def test_the_environment_value_auto_with_nothing_known_asks(self):
        found = self.who(env=dict(self.env, OPTIMAX_USER="AUTO"))
        self.assertEqual((found["user_id"], found["ask"]), (None, "none"))
        self.assertEqual(found["reasons"], [])

    def test_the_standing_default_does_not_mismatch_on_auto(self):
        self.put(self.project_file(), record("on", user="alice"))
        for value in ("auto", "AUTO"):
            with self.subTest(value=value):
                state = activation.resolve(self.root, env={"OPTIMAX_USER": value}, home=self.home)
                self.assertEqual((state["default"], state["user_id"]), ("on", "alice"))
                self.assertNotIn("user_mismatch", state["reasons"])

    def test_the_hook_never_names_auto_as_the_user(self):
        self.put(self.project_file(), record("on", user="alice"))
        text = self.text(env=dict(self.env, OPTIMAX_USER="auto"))
        self.assertIsNotNone(text)
        self.assertIn("--user alice", text)
        self.assertNotRegex(text, r"--user auto\b|user id: auto", "auto must not be taken as an id")


class WindowsQuotingTests(base.Sandbox):
    """P3-13: a path given to a Windows shell is one literal word under cmd.exe, Git Bash and PowerShell."""

    def quoted(self, text):
        with patch.object(activation, "_WINDOWS", True):
            return activation._shell_path(text, "<project-root>")

    def test_a_plain_windows_path_is_double_quoted(self):
        self.assertEqual(self.quoted("C:\\Users\\me\\my project"), '"C:\\Users\\me\\my project"')

    def test_characters_a_shell_would_expand_get_the_placeholder(self):
        for text in ("C:\\work\\a$b", "C:\\work\\a`b", "C:\\work\\$(x)", 'C:\\work\\a"b', "C:\\work\\%PATH%",
                     "C:\\work\\a!b", "C:\\work\\!NAME!\\project",
                     "C:\\work\\", "\\\\server\\share\\dir", "C:\\work\\a\nb"):
            with self.subTest(text=text):
                self.assertEqual(self.quoted(text), '"<project-root>"')
        # The '<path>' placeholder used by printed on/status/doctor commands gets the same '!' treatment.
        self.assertEqual(activation._shell_path("C:\\a!b\\p.py", "<path>", windows=True), '"<path>"')

    def test_the_posix_form_is_unchanged(self):
        with patch.object(activation, "_WINDOWS", False):
            self.assertEqual(activation._shell_path("/tmp/a b", "<p>"), "'/tmp/a b'")
            self.assertEqual(activation._shell_path("/tmp/a$b", "<p>"), "'/tmp/a$b'")

    def test_the_hook_text_never_carries_an_expandable_path_on_windows(self):
        root = self.base / "dollar$dir"
        root.mkdir()
        activation.write_default(root, "project", "alice", True, env={}, home=self.home, now=NOW)
        with patch.object(activation, "_WINDOWS", True):
            out = activation.hook_output({"source": "startup", "session_id": "s", "cwd": str(root)},
                                         env={"CLAUDE_PROJECT_DIR": str(root)}, home=self.home)
        text = out["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("dollar$dir", text)
        self.assertIn('--root "<project-root>"', text)


class WindowsReadTests(base.Sandbox):
    """P3-14: binary opens where the flag exists, and a stdin read that stops at its deadline."""

    FLAG = 1 << 30  # stands in for os.O_BINARY, which only Windows has

    def test_preference_files_are_opened_with_o_binary_where_it_exists(self):
        path = self.base / "pref.json"
        path.write_bytes(b"{}")
        seen = []
        real_open = os.open

        def spy(file, flags, *args, **keywords):
            seen.append(flags)
            return real_open(file, flags & ~self.FLAG, *args, **keywords)

        with patch.object(os, "O_BINARY", self.FLAG, create=True), patch.object(os, "open", spy):
            self.assertEqual(activation._read_small(str(path), 100), ("ok", b"{}"))
        self.assertTrue(seen and seen[0] & self.FLAG, "O_BINARY was not requested")

    def test_a_system_without_o_binary_still_opens_files(self):
        path = self.base / "pref.json"
        path.write_bytes(b"{}")
        self.assertEqual(activation._read_small(str(path), 100), ("ok", b"{}"))

    def windows_stdin(self, descriptor):
        class Buffer:
            def read(self, size=-1):  # a text-mode style read: blocks until the writer closes
                time.sleep(3)
                return b""

        class Stdin:
            buffer = Buffer()

            def fileno(self):
                return descriptor

        return Stdin()

    def read_on_windows(self, descriptor, deadline):
        with patch.object(os, "name", "nt"), patch.object(activation, "_WINDOWS", True), \
                patch.object(sys, "stdin", self.windows_stdin(descriptor)):
            started = time.monotonic()
            value = activation._read_stdin(deadline=deadline)
            return value, time.monotonic() - started

    def pipe(self):
        read_end, write_end = os.pipe()
        self.addCleanup(os.close, read_end)
        self.addCleanup(os.close, write_end)
        return read_end, write_end

    def test_a_partial_payload_on_an_open_pipe_ends_at_the_deadline(self):
        read_end, write_end = self.pipe()
        os.write(write_end, b'{"source": "startup", ')
        value, elapsed = self.read_on_windows(read_end, 0.4)
        self.assertIsNone(value)
        self.assertLess(elapsed, 1.5)

    def test_a_complete_payload_on_an_open_pipe_returns_at_once(self):
        read_end, write_end = self.pipe()
        os.write(write_end, b'{"source": "startup", "session_id": "s1", "cwd": "/x"}')
        value, elapsed = self.read_on_windows(read_end, 3.5)
        self.assertEqual(value, {"source": "startup", "session_id": "s1", "cwd": "/x"})
        self.assertLess(elapsed, 1.0)

    def test_a_payload_in_two_pieces_is_assembled(self):
        read_end, write_end = self.pipe()
        os.write(write_end, b'{"source": "sta')
        timer = threading.Timer(0.3, os.write, (write_end, b'rtup", "cwd": "/y"}'))
        timer.start()
        self.addCleanup(timer.join)
        value, elapsed = self.read_on_windows(read_end, 3.5)
        self.assertEqual(value, {"source": "startup", "cwd": "/y"})

    def test_an_oversize_payload_is_refused(self):
        if os.environ.get("OPTIMAX_SMALL_PIPE_CHILD") != "1":
            env = dict(os.environ, OPTIMAX_SMALL_PIPE_CHILD="1")
            done = subprocess.run([sys.executable, "-B", "-m", "unittest",
                                   "test_activation_user.WindowsReadTests.test_an_oversize_payload_is_refused"],
                                  cwd=str(Path(__file__).parent), env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual(done.returncode, 0, done.stderr)
            return
        read_end, write_end = self.pipe()
        try:
            import fcntl
            if hasattr(fcntl, "F_SETPIPE_SZ"):
                fcntl.fcntl(write_end, fcntl.F_SETPIPE_SZ, 4096)
        except ImportError:
            pass
        reader_started = threading.Event()
        original_write = os.write
        original_read = activation._read_stdin

        def blocked_write(fd, data):
            if fd == write_end:
                reader_started.wait()
            return original_write(fd, data)

        def start_read(*args, **kwargs):
            reader_started.set()
            return original_read(*args, **kwargs)

        with patch.object(os, "write", blocked_write), patch.object(activation, "_read_stdin", start_read), \
                patch.object(os, "name", "nt"), patch.object(activation, "_WINDOWS", True), \
                patch.object(sys, "stdin", self.windows_stdin(read_end)):
            writer = threading.Thread(target=os.write, args=(write_end, b'{"pad": "' + b"x" * 2000), daemon=True)
            writer.start()
            try:
                self.assertIsNone(activation._read_stdin(limit=1000, deadline=1.0))
            finally:
                reader_started.set()
                writer.join(2)
            self.assertFalse(writer.is_alive())


class ContextBoundTests(HookSandbox):
    """P5-14: the hook text is bounded in code, with paths as long as the checkout and project allow."""

    def long_root(self):
        root = self.base
        if len(str(root)) >= 289:
            root = None
            for directory in ('/tmp', tempfile.gettempdir()):
                if not os.path.isdir(directory):
                    continue
                try:
                    candidate = Path(tempfile.mkdtemp(dir=directory)).resolve()
                except OSError:
                    continue
                self.addCleanup(shutil.rmtree, candidate)
                if len(str(candidate)) < 289:
                    root = candidate
                    break
            if root is None:
                self.skipTest('cannot create a temporary base shorter than 289 characters')
        while len(str(root)) < 240:
            root = root / ("long-directory-name-%d" % len(str(root)))
        # One last directory lands the path at 290 characters: over 285 but under the 300-character path bound
        # whatever the temporary directory is (macOS TMPDIR is long), so the paths are still printed in full.
        padding = 289 - len(str(root))
        root = root / ("p" * padding)
        self.assertEqual(len(str(root)), 290)
        try:
            root.mkdir(parents=True)
        except OSError as exc:
            if os.name == 'nt' and getattr(exc, 'winerror', None) in (3, 206):
                self.skipTest('host cannot create ordinary long paths: %s' % exc)
            raise
        return root

    def test_long_bound_with_windows_unsafe_temp_path(self):
        self.base = self.base / 'qa$files'
        self.base.mkdir()
        with patch.object(activation, '_WINDOWS', True):
            self.check_long_root_paths_never_push_the_text_past_the_bound()

    def test_synthetic_long_root_bound_without_long_filesystem_path(self):
        activation.write_default(self.root, "project", "alice", True, env={}, home=self.home, now=NOW)
        data = {"source": "startup", "session_id": "s" * 100, "cwd": str(self.root),
                "transcript_path": self.transcript()}
        env = {"CLAUDE_PROJECT_DIR": str(self.root)}
        chosen = activation._hook_project(data, env, self.home)
        synthetic = "/" + "a" * 289
        with patch.object(activation, '_hook_project', return_value=(synthetic, chosen[1], chosen[2])), \
                patch.object(activation, '_hook_user', return_value={"user_id": "alice", "source": "default", "note": "", "ask": False}), \
                patch.object(activation, '__file__', self.long_script()), \
                patch.object(activation, '_WINDOWS', False):
            text = activation.hook_output(data, env=env, home=self.home)["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(text), LIMIT)
        self.assertIn('--root ' + synthetic, text)
        self.assertNotIn('<project-root>', text)

    def test_long_root_fixture_with_long_base(self):
        long_base = self.base / ('a' * 150) / ('b' * 150)
        try:
            long_base.mkdir(parents=True)
        except OSError as exc:
            if os.name == 'nt' and getattr(exc, 'winerror', None) in (3, 206):
                self.skipTest('host cannot create ordinary long paths: %s' % exc)
            raise
        self.base = long_base
        root = self.long_root()
        self.assertEqual(len(str(root)), 290)
        self.assertTrue(root.is_dir())

    def long_script(self):
        directory = self.base / ("s" * 120) / ("t" * 120)
        return str(directory / "scripts" / "activation.py")

    def check_long_paths_never_push_the_text_past_the_bound(self, synthetic):
        # A synthetic 290-character root: long enough to exercise the bound and the
        # under-300 full-print rule, with no real long directory to create, so this
        # needs no skip on a Windows host without long-path support. The real short
        # project holds the standing default; the synthetic root is what the hook
        # is told the project is.
        self.assertEqual(len(synthetic), 290)
        activation.write_default(self.root, "project", "alice", True, env={}, home=self.home, now=NOW)
        env = {"CLAUDE_PROJECT_DIR": str(self.root)}
        chosen = activation._hook_project(
            {"source": "startup", "session_id": "s" * 100, "cwd": str(self.root),
             "transcript_path": self.transcript()},
            env, self.home)
        self.assertIsNotNone(chosen)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source), \
                    patch.object(activation, "_hook_project", return_value=(synthetic, chosen[1], chosen[2])), \
                    patch.object(activation, "_hook_user",
                                 return_value={"user_id": "alice", "source": "default", "note": "", "ask": False}), \
                    patch.object(activation, "__file__", self.long_script()):
                out = activation.hook_output({"source": source, "session_id": "s" * 100, "cwd": str(self.root),
                                              "transcript_path": self.transcript()},
                                             env=env, home=self.home)
                text = out["hookSpecificOutput"]["additionalContext"]
                self.assertLessEqual(len(text), LIMIT)
                self.assertIn("--root", text)  # the command is still printed, with placeholders for the paths
                self.assertIn("status", text)
                unsafe = activation._WINDOWS and (any(c in synthetic for c in ('$', '%', '`', '"'))
                                                  or '\\\\' in synthetic or synthetic.endswith('\\'))
                if unsafe:
                    self.assertIn('--root "<project-root>"', text)
                    self.assertNotIn(synthetic, text)
                else:
                    quote = (lambda value: '"' + str(value) + '"') if activation._WINDOWS else _hostcase.quote
                    self.assertIn("--root " + quote(synthetic), text)
                    self.assertNotIn("<project-root>", text)

    def test_synthetic_long_paths_never_push_the_text_past_the_bound(self):
        self.check_long_paths_never_push_the_text_past_the_bound("/" + "a" * 289)

    def test_long_paths_never_push_the_text_past_the_bound(self):
        # A synthetic 290-character root, so no skip is reachable on a passed path:
        # this is a HOST_QUOTING must-pass entry. The real-long-path case stays
        # in check_long_root_paths_never_push_the_text_past_the_bound below.
        self.check_long_paths_never_push_the_text_past_the_bound("/" + "a" * 289)

    def check_long_root_paths_never_push_the_text_past_the_bound(self):
        root = self.long_root()
        activation.write_default(root, "project", "alice", True, env={}, home=self.home, now=NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source), patch.object(activation, "__file__", self.long_script()):
                out = activation.hook_output({"source": source, "session_id": "s" * 100, "cwd": str(root),
                                              "transcript_path": self.transcript()},
                                             env={"CLAUDE_PROJECT_DIR": str(root)}, home=self.home)
                text = out["hookSpecificOutput"]["additionalContext"]
                self.assertLessEqual(len(text), LIMIT)
                self.assertIn("--root", text)  # the command is still printed, with placeholders for the paths
                self.assertIn("status", text)
                resolved = str(root.resolve())
                unsafe = activation._WINDOWS and (any(c in resolved for c in ('$', '%', '`', '"'))
                                                  or '\\\\' in resolved or resolved.endswith('\\'))
                if unsafe:
                    self.assertIn('--root "<project-root>"', text)
                    self.assertNotIn(resolved, text)
                else:
                    quote = (lambda value: '"' + str(value) + '"') if activation._WINDOWS else _hostcase.quote
                    self.assertIn("--root " + quote(resolved), text)
                    self.assertNotIn("<project-root>", text)

    def test_long_root_paths_never_push_the_text_past_the_bound(self):
        self.check_long_root_paths_never_push_the_text_past_the_bound()

    def hook_with_limit(self, root, limit, source="startup"):
        with patch.object(activation, "__file__", self.long_script()), patch.object(activation, "HOOK_CONTEXT_LIMIT", limit):
            out = activation.hook_output({"source": source, "session_id": "sess-123", "cwd": str(root),
                                          "transcript_path": self.transcript()},
                                         env={"CLAUDE_PROJECT_DIR": str(root)}, home=self.home)
        return out["hookSpecificOutput"]["additionalContext"]

    def test_a_text_over_the_bound_uses_placeholders_for_the_paths(self):
        root = self.long_root()
        activation.write_default(root, "project", "alice", True, env={}, home=self.home, now=NOW)
        # Exercise length-based shortening independently of Windows shell-unsafe temp names.
        with patch.object(activation, '_WINDOWS', False):
            full = self.hook_with_limit(root, 100000)
            shortened = self.hook_with_limit(root, len(full) - 1)
        self.assertIn(str(root), full)
        self.assertLess(len(shortened), len(full))
        self.assertNotIn(str(root), shortened)
        self.assertIn("--root '<project-root>'", shortened)
        self.assertIn("<path-to-optimax>/performance.py", shortened)
        self.assertIn("on --user alice --source auto:project --platform claude", shortened)

    def test_a_text_that_cannot_be_shortened_enough_is_replaced_by_the_short_fixed_text(self):
        root = self.long_root()
        activation.write_default(root, "project", "alice", True, env={}, home=self.home, now=NOW)
        text = self.hook_with_limit(root, 700)
        self.assertEqual(text, activation._OVERLONG_TEXT)
        self.assertLessEqual(len(text), 700)
        self.assertIn("status", text)
        self.assertIn("optimax:optimax", text)

    def test_the_context_stack_line_is_dropped_before_the_fixed_text(self):
        root = self.long_root()
        activation.write_default(root, "project", "alice", True, env={}, home=self.home, now=NOW)
        with patch.object(activation, "_stack_line", return_value="STACK-LINE " * 40):
            with_stack = self.hook_with_limit(root, 100000)
            self.assertIn("STACK-LINE", with_stack)
            shortened = self.hook_with_limit(root, len(with_stack) - 1)
            self.assertIn("STACK-LINE", shortened)  # shortening the paths comes first
            without = self.hook_with_limit(root, len(shortened) - 1)
        self.assertNotIn("STACK-LINE", without)
        self.assertIn("on --user alice --source auto:project", without)

    def test_short_paths_are_printed_in_full(self):
        self.put(self.project_file(), record("on", user="alice"))
        text = self.text()
        self.assertIn(str(self.root), text)
        self.assertIn(str(base.SCRIPTS / "performance.py"), text)

    def test_the_worst_case_with_placeholders_fits_the_bound(self):
        # Five 128-character other ledgers, a 128-character session id and a detected id: the longest text there is.
        self.gh_user("alice")
        for index in range(5):
            self.ledger(("%d" % index) * 128)
        self.sync_on()
        self.put(self.project_file(), record("on", user="alice"))
        root = self.root
        with patch.object(activation, "__file__", self.long_script()):
            out = activation.hook_output({"source": "startup", "session_id": "s" * 128, "cwd": str(root),
                                          "transcript_path": self.transcript()},
                                         env=dict(self.env), home=self.home)
        self.assertLessEqual(len(out["hookSpecificOutput"]["additionalContext"]), LIMIT)

    def test_the_bound_holds_for_the_ask_texts(self):
        for index in range(5):
            self.ledger(("%d" % index) * 128)
        self.gh_user("a" * 100)
        root = self.long_root()
        for index in range(5):
            path = root / "model-perf" / (("%d" % index) * 128 + "-model-perf.csv")
            try:
                path.parent.mkdir(exist_ok=True)
                path.write_text("x")
            except OSError as exc:
                if os.name == 'nt' and getattr(exc, 'winerror', None) in (3, 206):
                    self.skipTest('host cannot create ordinary long paths: %s' % exc)
                raise
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(root))
        with patch.object(activation, "__file__", self.long_script()):
            out = activation.hook_output({"source": "resume", "session_id": "s" * 128, "cwd": str(root),
                                          "transcript_path": self.transcript()}, env=env, home=self.home)
        self.assertLessEqual(len(out["hookSpecificOutput"]["additionalContext"]), LIMIT)


class HookStillWritesNothingTests(HookSandbox):
    def test_the_hook_writes_nothing_in_the_new_branches(self):
        self.put(self.project_file(), record("on", user="alice"))
        activation.write_pin(self.root, "bob", now=NOW)
        self.ledger("alice")
        before = (base.snapshot(self.root), base.snapshot(self.home))
        for source in ("startup", "resume", "compact"):
            self.text(source)
            self.text(source, host="codex", turn_id="t")
        self.assertEqual((base.snapshot(self.root), base.snapshot(self.home)), before)


# ---------------------------------------------------------------- batch 2 (package R9c)
# A Codex hook never announces a default or an id its agent shell cannot reproduce, the no-id question forbids
# network lookups and the OS login name, casual wording never waives activation, the Codex guard self-test follows
# `on`, and ids that start with a dash are printed in the `--flag=value` form.

SELF_TEST = "ox_guard_selftest"


class CodexEnvDefaultTests(HookSandbox):
    """RT-rtU-3 and RT-rtB-2: the Codex hook sees OPTIMAX_DEFAULT and OPTIMAX_USER; the agent's shell may not."""

    def env_default(self, **extra):
        return dict(self.env, OPTIMAX_DEFAULT="on", OPTIMAX_USER="bob", **extra)

    def test_codex_startup_does_not_print_the_env_source_flag(self):
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env_default(), host="codex")
                self.assertNotIn("auto:env", text)
                self.assertNotIn("--source auto", text)
                self.assertIn("on --user bob --platform codex", text)
                self.assertIn("OPTIMAX_DEFAULT", text)
                self.assertRegex(text, r"(?i)without --source")

    def test_claude_keeps_the_env_source_flag(self):
        text = self.text("startup", env=self.env_default(), host="claude")
        self.assertIn("on --user bob --source auto:env --platform claude", text)
        self.assertNotRegex(text, r"(?i)without --source")

    def test_other_sources_keep_their_flag_on_codex(self):
        self.put(self.project_file(), record("on", user="alice"))
        text = self.text("startup", env=self.env, host="codex")
        self.assertIn("on --user alice --source auto:project --platform codex", text)

    def test_codex_status_names_an_id_that_came_from_the_hook_environment(self):
        text = self.text("startup", env=self.env_default(), host="codex")
        self.assertIn("--user bob", [c for c in self.commands(text) if c.endswith(" status")][0])
        claude = self.text("startup", env=self.env_default(), host="claude")
        self.assertNotIn("--user", [c for c in self.commands(claude) if c.endswith(" status")][0])

    def test_codex_status_names_a_github_login_id_too(self):
        self.gh_user("carol")
        env = dict(self.env, OPTIMAX_DEFAULT="on")  # the id comes from the hook's gh configuration only
        status = [c for c in self.commands(self.text("startup", env=env, host="codex")) if c.endswith(" status")][0]
        self.assertIn("--user carol", status)
        claude = [c for c in self.commands(self.text("startup", env=env, host="claude")) if c.endswith(" status")][0]
        self.assertNotIn("--user", claude)


class AskTextTests(HookSandbox):
    """RT-rtU-4: the no-id question never invites a network lookup or the OS login name."""

    PHRASES = ("do not run gh api or any other network call", "never offer the OS login name")

    def assert_phrases(self, text):
        for phrase in self.PHRASES:
            self.assertIn(phrase, text)

    def test_ask_text_none(self):
        self.assert_phrases(activation.ask_text({"ask": "none", "others": [], "candidate": None}, lambda user: "c"))

    def test_hook_ask_for_a_session_with_a_ledger_but_no_id(self):
        (self.root / "model-perf").mkdir()
        text = self.text("resume", env=self.env)
        self.assert_phrases(text)

    def test_hook_ask_with_a_default_and_no_id(self):
        text = self.text("startup", env=dict(self.env, OPTIMAX_DEFAULT="on"))
        self.assert_phrases(text)


class CasualWordingTests(HookSandbox):
    """RT-rtA-1: no setup, skip the bookkeeping: casual wording never waives activation."""

    def test_every_default_on_text_says_only_turning_it_off_waives_activation(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "clear", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertIn("no setup", text)
                self.assertIn("skip the bookkeeping", text)
                self.assertRegex(text, r"never waive[s]? activation")
                self.assertIn("asking to turn Optimax off", text)


class GuardSelfTestTests(HookSandbox):
    """RT-rtB-3: on Codex the agent runs the guard self-test right after `on`."""

    def test_codex_default_on_texts_name_the_self_test(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env, host="codex")
                self.assertIn(SELF_TEST, text)
                self.assertIn("right after `on`", text)
                self.assertIn("Optimax guard active", text)

    def test_claude_texts_do_not_mention_it(self):
        self.put(self.project_file(), record("on", user="alice"))
        self.assertNotIn(SELF_TEST, self.text("startup", env=self.env, host="claude"))


class DashSessionTests(HookSandbox):
    def test_a_session_id_with_a_leading_dash_is_printed_in_the_equals_form(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env, session_id="-abc-1")
                self.assertIn("--session=-abc-1", text)
                self.assertNotIn("--session -abc-1", text)

    def test_an_ordinary_session_id_keeps_the_space_form(self):
        self.put(self.project_file(), record("on", user="alice"))
        self.assertIn("--session sess-123", self.text("startup", env=self.env))


# ---------------------------------------------------------------- batch 3 (package S3)
# P3-R1-01/02/03/06/08, P1-R1-01, CL-002, CL-006 and CL-007 for the activation hook and preference code.


class OverlongFallbackTests(HookSandbox):
    """P3-R1-01: the fixed fallback text keeps what a Codex session needs after `on`."""

    def worst_case(self, host, source="startup", **env_extra):
        self.gh_user("g" * 128)
        for index in range(5):
            self.ledger(("%d" % index) * 128)
        env = dict(self.env, OPTIMAX_DEFAULT="on", **env_extra)
        return self.text(source, env=env, host=host, session_id="s" * 128)

    def test_p3_r1_01_codex_env_default_with_128_char_ids_keeps_the_self_test_line(self):
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.worst_case("codex", source)
                self.assertLessEqual(len(text), activation.HOOK_CONTEXT_LIMIT)
                self.assertIn(SELF_TEST, text)
                self.assertIn("Optimax guard active", text)
                self.assertRegex(text, r"(?i)without --source")
                self.assertIn("optimax:optimax", text)  # the skill still gets loaded first

    def test_p3_r1_01_claude_keeps_the_plain_fixed_text(self):
        text = self.worst_case("claude")
        self.assertEqual(text, activation._OVERLONG_TEXT)

    def test_p3_r1_01_codex_without_a_default_gets_no_self_test_line(self):
        self.gh_user("g" * 128)
        for index in range(5):
            self.ledger(("%d" % index) * 128)
        text = self.text("resume", env=self.env, host="codex", session_id="s" * 128)
        self.assertNotIn(SELF_TEST, text)


class UnusableCodexCwdTests(HookSandbox):
    """P3-R1-06: the hook mirrors the guard: an unusable Codex cwd uses the inherited project dir, and only it."""

    def test_px02_unusable_codex_cwd_uses_the_inherited_project_dir_as_the_only_base(self):
        self.put(self.project_file(), record("on", user="alice"))
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.root))
        for cwd in ("relative", str(self.base / "no-such-dir"), None, 5):
            with self.subTest(cwd=cwd):
                text = self.text("startup", env=env, host="codex", cwd=cwd)
                self.assertIsNotNone(text)
                self.assertIn("--root " + _hostcase.quote(_hostcase.expected_root(self.root)), text)
                self.assertIn("--platform codex", text)

    def test_px02_unusable_codex_cwd_never_falls_through_to_another_base(self):
        # the inherited dir is unusable too: nothing to print
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.base / "no-such-dir"))
        self.assertIsNone(self.text("startup", env=env, host="codex", cwd="relative"))

    def test_px02_a_usable_codex_cwd_still_wins_over_the_inherited_dir(self):
        other = self.base / "other"
        other.mkdir()
        activation.write_default(other, "project", "bob", True, env={}, home=self.home, now=base.NOW)
        self.put(self.project_file(), record("on", user="alice"))
        text = self.text("startup", env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)), host="codex",
                         cwd=str(other))
        self.assertIn("--root " + _hostcase.quote(str(other)), text)
        self.assertNotIn(str(self.root), text)


class PrefsFileNamedSyncTests(base.Sandbox):
    """CL-006: with OPTIMAX_PREFS_PATH naming a file called sync.json, the retired-consent cleanup is not the prefs file."""

    def setUp(self):
        super().setUp()
        self.prefs = self.base / "elsewhere" / "sync.json"
        self.env = {"OPTIMAX_PREFS_PATH": str(self.prefs)}

    def test_cl_006_off_user_scope_keeps_the_prefs_file_it_just_wrote(self):
        activation.write_default(self.root, "user", "alice", False, env=self.env, home=self.home, now=base.NOW)
        self.assertTrue(self.prefs.is_file())
        self.assertFalse(activation.clear_sync(self.root, "user", env=self.env, home=self.home))
        self.assertTrue(self.prefs.is_file())
        state = activation.resolve(self.root, env=self.env, home=self.home)
        self.assertEqual((state["default"], state["source"]), ("off", "auto:user"))

    def test_cl_006_the_prefs_file_is_not_reported_as_a_retired_sync_consent_file(self):
        activation.write_default(self.root, "user", "alice", True, env=self.env, home=self.home, now=base.NOW)
        state = activation.sync_state(self.root, env=self.env, home=self.home)
        self.assertNotIn("sync_consent_ignored", state["details"])

    def test_cl_006_a_real_retired_consent_file_beside_another_prefs_name_is_still_removed(self):
        prefs = self.base / "elsewhere" / "prefs.json"
        env = {"OPTIMAX_PREFS_PATH": str(prefs)}
        activation.write_default(self.root, "user", "alice", False, env=env, home=self.home, now=base.NOW)
        consent = prefs.parent / "sync.json"
        consent.write_text(json.dumps({"schema": 1, "user_id": "alice", "sync": True, "scope": "user",
                                       "set_at": "2026-11-29T00:00:00Z", "set_by": "explicit"}), encoding="utf-8")
        self.assertTrue(activation.clear_sync(self.root, "user", env=env, home=self.home))
        self.assertFalse(consent.exists())
        self.assertTrue(prefs.is_file())

    def test_cl_006_the_controller_off_user_scope_leaves_the_off_default_in_place(self):
        script = base.SCRIPTS / "performance.py"
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", ""), "OPTIMAX_PREFS_PATH": str(self.prefs)}
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            env["SYSTEMROOT"] = systemroot
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(script), "--root", str(self.root), "--session", "s1", "--user", "alice",
             "off", "--scope", "user"], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.prefs.is_file(), done.stdout)
        self.assertNotIn("sync_consent_cleared", done.stdout)


class CodexInvocationTests(HookSandbox):
    """CL-007: a Codex session is told the Codex form of the skill, not the Claude-only slash command."""

    def codex(self, **extra):
        return self.text("startup", env=self.env, host="codex", **extra)

    def assert_codex_form(self, text, scope_words):
        self.assertIsNotNone(text)
        self.assertNotIn("/optimax:optimax", text)
        for words in scope_words:
            self.assertIn("`$optimax on --scope %s`" % words, text)

    def test_cl_007_reconfirm_text_on_codex(self):
        self.put(self.project_file(), record("on", policy_version="activation-v0"))
        self.put(self.user_file(), record("on", "user", policy_version="activation-v0"))
        self.assert_codex_form(self.codex(), ("project", "user"))

    def test_cl_007_suggest_text_on_codex(self):
        self.put(self.root / ".optimax" / "team.json", {"schema": 1, "suggest": "on"})
        self.assert_codex_form(self.codex(), ("project",))

    def test_cl_007_foreign_or_corrupt_pref_text_on_codex(self):
        self.put(self.project_file(), "not json")
        text = self.codex()
        self.assertNotIn("/optimax:optimax", text)
        self.assertIn("`$optimax on --scope project`", text)
        self.assertIn("`$optimax off --scope project`", text)

    def test_cl_007_claude_keeps_the_slash_command(self):
        self.put(self.project_file(), record("on", policy_version="activation-v0"))
        text = self.text("startup", env=self.env, host="claude")
        self.assertIn("`/optimax:optimax on --scope project`", text)
        self.assertNotIn("$optimax", text)


class StatusUserTests(HookSandbox):
    """P3-R1-03 and P3-R1-02: the status command names the user the text tells the model to use."""

    def status_command(self, text):
        return [c for c in self.commands(text) if c.endswith(" status")][0]

    def test_p3_r1_03_the_text_names_the_default_user_for_status_and_on_when_the_pin_differs(self):
        # The status command names the default's id when the pin differs (P3-C2R1-01), so the text says the id is for
        # both commands; a bare "Use it as --user;" (which could be read as the saved id) is still not used.
        self.put(self.project_file(), record("on", user="bob"))
        activation.write_pin(self.root, "carol", now=base.NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertIn("Optimax user id: bob", text)
                self.assertIn("on --user bob", text)
                self.assertRegex(self.status_command(text), r" --user bob --session sess-123 status$")
                self.assertNotIn("Use it as --user;", text)
                self.assertIn("Use it as --user in the status and `on` commands; do not ask the user for an id", text)

    def test_p3_c2r1_01_the_status_command_names_the_default_user_when_the_pin_differs(self):
        # The standing default is bob and the project pin is carol: without --user, status would resolve carol before
        # any ledger for bob exists, so the printed status command names bob.
        self.put(self.project_file(), record("on", user="bob"))
        activation.write_pin(self.root, "carol", now=base.NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertRegex(self.status_command(text), r" --user bob --session sess-123 status$")

    def test_p3_c2r1_01_the_printed_status_resolves_the_default_user_before_any_activation(self):
        self.put(self.project_file(), record("on", user="bob"))
        activation.write_pin(self.root, "carol", now=base.NOW)
        status = self.status_command(self.text("startup", env=self.env))
        self.assertEqual(self.run_command(status)["user"], "bob")

    def test_p3_r1_02_the_hook_comment_does_not_claim_git_is_never_run(self):
        source = activation.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        self.assertFalse("the hook never runs git" in text, "the comment in _hook_project is false")
        self.assertFalse("This module\nnever runs git:" in text, "the module docstring is false for the hook's id lookup")


class HostFromTurnIdTests(unittest.TestCase):
    """P3-R1-08: a turn_id marks Codex when the transcript path names no host."""

    def test_p3_r1_08_turn_id_with_an_unnamed_transcript_path_is_codex(self):
        data = {"turn_id": "t", "transcript_path": "/x/logs/a.jsonl"}
        self.assertEqual(activation._hook_host(data, {}), "codex")

    def test_p3_r1_08_no_turn_id_and_an_unnamed_path_stays_unknown(self):
        self.assertIsNone(activation._hook_host({"transcript_path": "/x/logs/a.jsonl"}, {}))

    def test_p3_r1_08_a_path_that_names_a_host_still_wins_over_turn_id(self):
        data = {"turn_id": "t", "transcript_path": "/home/u/.claude/projects/p/s.jsonl"}
        self.assertEqual(activation._hook_host(data, {}), "claude")


class ReservedDeviceNameTests(UserSandbox):
    """P1-R1-01: an id with a dot whose part before the first dot is a Windows device name is refused.

    A bare device word (prn, com0) names prn-model-perf.csv, which is not a device, so the controller accepts it
    and so does the id check (r2sl/F-C1-1)."""

    NAMES = ("aux.smith", "AUX.smith", "con.x", "nul.tar", "com1.5", "lpt1.2", "com0.x", "Com9.a.b")

    def test_p1_r1_01_the_id_check_refuses_dotted_device_names(self):
        for name in self.NAMES:
            with self.subTest(name=name):
                self.assertFalse(activation._safe_id(name))

    def test_p1_r1_01_ordinary_ids_and_bare_device_words_stay_valid(self):
        for name in ("smith.aux", "auxiliary", "console", "com10", "lpt10.x", "a.con", "com", "nully", "alice",
                     "com0", "lpt0", "prn", "NUL"):
            with self.subTest(name=name):
                self.assertTrue(activation._safe_id(name))

    def test_p1_r1_01_writers_refuse_a_device_name_before_writing(self):
        with self.assertRaises(ValueError):
            activation.write_pin(self.root, "aux.smith", now=base.NOW)
        with self.assertRaises(ValueError):
            activation.write_default(self.root, "project", "con.x", True, env={}, home=self.home, now=base.NOW)
        self.assertFalse((self.root / ".optimax").exists())

    def test_p1_r1_01_an_environment_user_that_is_a_device_name_is_not_an_id(self):
        result = self.who(env=dict(self.env, OPTIMAX_USER="aux.smith"))
        self.assertIsNone(result["user_id"])


class HookTextBoundTests(HookSandbox):
    """CL-002: the casual-wording sentence appears once, and the long-path fixtures fit under macOS TMPDIR."""

    def test_cl_002_the_casual_wording_rule_is_stated_once(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertEqual(text.count("Casual wording"), 1)
                self.assertEqual(text.count("skip the bookkeeping"), 1)
                self.assertEqual(text.count("waive"), 1)  # one sentence, not two that say the same
                self.assertEqual(text.count("only the user asking to turn Optimax off"), 1)

    def test_cl_002_the_single_sentence_still_names_the_waiver_rule(self):
        self.assertIn("no setup", activation._CASUAL_LINE)
        self.assertIn("skip the bookkeeping", activation._CASUAL_LINE)
        self.assertRegex(activation._CASUAL_LINE, r"never waive[s]? activation")
        self.assertIn("asking to turn Optimax off", activation._CASUAL_LINE)


class LedgerSafetyTests(base.Sandbox):
    def test_ambiguous_sync_is_preserved_and_reported(self):
        prefs = self.base / "custom" / "prefs.json"
        env = dict(os.environ, HOME=str(self.home), OPTIMAX_PREFS_PATH=str(prefs))
        activation.write_default(self.root, "user", "alice", True, env=env, home=self.home)
        sibling = prefs.parent / "sync.json"
        raw = b'{"unrelated": true}\n'
        sibling.write_bytes(raw)
        commands = ([sys.executable, "-B", str(base.SCRIPTS / "performance.py"), "--root", str(self.root),
                     "--session", "s1", "--user", "alice", "off", "--scope", "user"],
                    [sys.executable, "-B", str(base.SCRIPT), "clear-default", "--root", str(self.root), "--scope", "user"])
        for command in commands:
            done = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(sibling.read_bytes(), raw)
            self.assertNotIn('"sync_consent_cleared"', done.stdout)
            self.assertNotIn('"sync_cleared"', done.stdout)
            self.assertIn('sync', done.stdout.lower())

    def test_exact_root_off_refuses_its_ledger_before_mutation(self):
        sub = self.root / "old"
        sub.mkdir()
        script = base.SCRIPTS / "performance.py"
        env = dict(os.environ, HOME=str(self.home))
        env.pop("OPTIMAX_PREFS_PATH", None)
        cmd = [sys.executable, "-B", str(script), "--root", str(sub), "--session", "s1", "--user", "alice"]
        initial = subprocess.run(cmd + ["on"], env=env, capture_output=True, text=True)
        self.assertEqual(initial.returncode, 0, initial.stderr)
        ledger = sub / "model-perf" / "alice-model-perf.csv"
        before = base.snapshot(sub / "model-perf")
        git_env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
        git = subprocess.run(["git", "init", "-q", str(self.root)], env=git_env, capture_output=True, text=True)
        self.assertEqual(git.returncode, 0, git.stderr)
        env["OPTIMAX_PREFS_PATH"] = str(ledger)
        done = subprocess.run(cmd + ["--exact-root", "off", "--scope", "user"], env=env, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(base.snapshot(sub / "model-perf"), before)

    @_hostcase.needs_symlinks
    def test_clear_refuses_ledger_and_alias_but_clears_preferences(self):
        ledger = self.root / "model-perf" / "alice-model-perf.csv"
        self.put(ledger, "ledger sentinel\n")
        alias = self.base / "alias"
        alias.symlink_to(ledger.parent, target_is_directory=True)
        for target in (ledger, alias / ledger.name):
            env = dict(os.environ, HOME=str(self.home), OPTIMAX_PREFS_PATH=str(target))
            done = subprocess.run([sys.executable, "-B", str(base.SCRIPT), "clear-default", "--root", str(self.root), "--scope", "user"], env=env, capture_output=True, text=True)
            self.assertNotEqual(done.returncode, 0, done.stdout)
            self.assertEqual(ledger.read_bytes(), b"ledger sentinel\n")
        prefs = self.base / "prefs.json"
        for content in ('{"schema": 1}', 'not json'):
            prefs.write_text(content, encoding="utf-8")
            env = dict(os.environ, HOME=str(self.home), OPTIMAX_PREFS_PATH=str(prefs))
            done = subprocess.run([sys.executable, "-B", str(base.SCRIPT), "clear-default", "--root", str(self.root), "--scope", "user"], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse(prefs.exists())


class HookHostTildeOverrideTests(base.Sandbox):
    """PXa-5: a literal ~/... override names the same home the stack and host expand."""

    def test_a_tilde_codex_home_names_a_transcript_under_the_expanded_home(self):
        # A transcript under ~/.codex-alt through a literal CODEX_HOME=~/.codex-alt is Codex, exactly as absolute.
        with patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertEqual(os.environ.get("USERPROFILE"), str(self.home))
            path = str(self.home / ".codex-alt" / "sessions" / "r.jsonl")
            self.assertEqual(activation._hook_host({"transcript_path": path}, {"CODEX_HOME": "~/.codex-alt"}), "codex")
            self.assertEqual(activation._hook_host({"transcript_path": path}, {"CODEX_HOME": str(self.home / ".codex-alt")}), "codex")
            claude_path = str(self.home / ".claude-alt" / "projects" / "s.jsonl")
            self.assertEqual(activation._hook_host({"transcript_path": claude_path}, {"CLAUDE_CONFIG_DIR": "~/.claude-alt"}), "claude")

    def test_the_deeper_tilde_override_wins_as_its_expanded_spelling_does(self):
        # When one override holds the other, depth is measured after expansion, not on the raw ~ spelling.
        shallow = self.home / ".codex-alt"
        deep = shallow / "cfg"
        path = str(deep / "projects" / "p" / "s.jsonl")
        tilde = {"CODEX_HOME": "~/.codex-alt", "CLAUDE_CONFIG_DIR": "~/.codex-alt/cfg"}
        # The expanded absolute spellings name the same files; both must pick claude (the deeper directory).
        absolute = {"CODEX_HOME": str(shallow), "CLAUDE_CONFIG_DIR": str(deep)}
        with patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertEqual(os.environ.get("USERPROFILE"), str(self.home))
            self.assertEqual(activation._hook_host({"transcript_path": path}, absolute), "claude")
            self.assertEqual(activation._hook_host({"transcript_path": path}, tilde), "claude")



if __name__ == "__main__":
    unittest.main()
