"""Automatic user id: the project pin and `activation.resolve_user` (precedence, ledger matching, ask states).

Every environment here is an explicit mapping with fixture gh/glab configuration directories and a PATH that holds no
git (or a fake one), so nothing reads the developer's real configuration. The first-time id is never taken from a
ledger merely because it is the only file in model-perf/.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import patch

import test_activation as base

activation = base.activation
record = base.record
NOW = base.NOW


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

    def test_with_team_sync_on_teammates_ledgers_are_expected_and_the_detected_id_is_used(self):
        self.ledger("bob")
        self.ledger("carol")
        self.sync_on()
        self.gh_user("alice")
        found = self.who()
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
        found = self.who()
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
        directory = self.base / "bin"
        directory.mkdir()
        (directory / "git").write_text("#!/bin/sh\nprintf 'Gituser\\n'\n", encoding="utf-8")
        (directory / "git").chmod(0o755)
        self.ledger("gituser")
        found = self.who(allow_git=True, env=dict(self.env, PATH=str(directory)))
        self.assertEqual((found["user_id"], found["source"]), ("gituser", "git_github_user"))

    def test_the_guard_form_never_starts_git(self):
        directory = self.base / "bin"
        directory.mkdir()
        marker = self.base / "ran"
        (directory / "git").write_text("#!/bin/sh\n/usr/bin/touch %s\nprintf 'Gituser\\n'\n" % marker, encoding="utf-8")
        (directory / "git").chmod(0o755)
        found = self.who(allow_git=False, env=dict(self.env, PATH=str(directory)))
        self.assertEqual((found["user_id"], found["source"], found["ask"]), (None, "none", "none"))
        self.assertFalse(marker.exists())
        control = self.who(allow_git=True, env=dict(self.env, PATH=str(directory)))  # the same fake does run when allowed
        self.assertEqual(control["user_id"], "gituser")
        self.assertTrue(marker.exists())

    def test_glab_is_the_last_candidate(self):
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: LabUser\n")
        found = self.who()
        self.assertEqual((found["user_id"], found["source"]), ("labuser", "glab"))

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


class AskTextTests(UserSandbox):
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
        self.assertLess(len(text), 2400)
        return text

    def fake_git(self, body):
        directory = self.base / "bin"
        directory.mkdir(exist_ok=True)
        (directory / "git").write_text("#!/bin/sh\n" + body, encoding="utf-8")
        (directory / "git").chmod(0o755)
        return str(directory)

    def test_a_detected_id_is_stated_and_used_in_the_commands(self):
        self.gh_user("alice")
        text = self.text()
        self.assertIn("Optimax user id: alice (from the GitHub CLI login). Use it as --user; do not ask the user "
                      "for an id.", text)
        self.assertIn("--user alice --session sess-123 status", text)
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
        self.assertIn("(from git config github.user)", self.text())
        self.env["PATH"] = str(self.nobin)
        self.put(self.user_file(), record("off", "user", user="userrec"))
        self.assertIn("(from your preferences)", self.text())
        self.put(self.project_file(), record("on", user="projrec"))
        self.assertIn("(from this project's saved id)", self.text())
        activation.write_pin(self.root, "pinned", now=NOW)
        text = self.text()
        self.assertIn("Optimax user id: pinned (from this project's saved id)", text)
        self.assertIn("--user pinned", text)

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
        self.assertRegex(text, r"performance\.py --root \S+ --session sess-123 on --user <your-id> "
                               r"--source auto:env --platform <claude\|codex>")
        self.assertNotIn("Optimax user id:", text)

    def test_a_lone_foreign_ledger_is_a_continuity_question_not_an_adoption(self):
        del self.env["OPTIMAX_DEFAULT"]
        self.ledger("bob")
        self.gh_user("alice")
        text = self.text("resume")
        self.assertIn("This project has a ledger for bob and your GitHub id is alice. Ask the user once which to use",
                      text)
        self.assertIn("on --user bob --platform", text)
        self.assertIn("on --user alice --platform", text)
        self.assertIn("(continue the existing history)", text)
        self.assertIn("(start a new ledger)", text)
        self.assertNotIn("Optimax user id:", text)

    def test_with_team_sync_on_the_detected_id_is_used_and_the_other_ledgers_are_named(self):
        del self.env["OPTIMAX_DEFAULT"]
        self.ledger("bob")
        self.sync_on()
        self.gh_user("alice")
        text = self.text("resume")
        self.assertIn("Optimax user id: alice (from the GitHub CLI login)", text)
        self.assertIn("Other ledgers in model-perf/: bob. They are treated as other people's.", text)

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
        self.env["PATH"] = self.fake_git("/usr/bin/touch %s\n" % marker)
        self.assertIsNone(self.text())
        self.assertIsNone(self.text("resume"))
        self.assertFalse(marker.exists())

    def test_a_slow_git_costs_the_hook_at_most_its_half_second_budget(self):
        import time
        self.env["PATH"] = self.fake_git("/bin/sleep 5\nprintf 'late\\n'\n")
        started = time.monotonic()
        text = self.text()
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIn("could not find a GitHub or GitLab user id", text)

    def test_git_is_still_consulted_for_matching_when_gh_names_a_user(self):
        marker = self.base / "git-ran"
        self.gh_user("alice")
        self.env["PATH"] = self.fake_git("/usr/bin/touch %s\nprintf 'someone\\n'\n" % marker)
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
        return subprocess.run([sys.executable, "-I", "-B", str(base.SCRIPT), *arguments], capture_output=True,
                              text=True, env=environment, timeout=30)

    def test_help_lists_the_subcommand(self):
        done = self.cli("--help")
        self.assertIn("user", done.stdout)


if __name__ == "__main__":
    unittest.main()
