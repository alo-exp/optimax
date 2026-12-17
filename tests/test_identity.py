"""Qualification for the pure VCS identity detector (scripts/identity.py).

Every fixture is a file written into a temporary directory. No test reads the real home directory, a real gh or
glab configuration, or a real git configuration, and no token value ever appears in a fixture except the sentinel
strings the tests assert are never returned.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import os
from pathlib import Path
import re
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/optimax/scripts"
sys.path.insert(0, str(SCRIPTS))
import identity

TOKEN = "gho_SECRETTOKENVALUE0123456789"


class Sandbox(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()

    def put(self, path, text):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path


class NormalizeTests(unittest.TestCase):
    def test_detected_ids_are_stripped_and_lowercased(self):
        self.assertEqual(identity.normalize("Alice"), "alice")
        self.assertEqual(identity.normalize("  Bob-Smith \n"), "bob-smith")

    def test_enterprise_managed_user_suffix_is_accepted(self):
        self.assertEqual(identity.normalize("alice_corp"), "alice_corp")

    def test_unsafe_or_reserved_ids_are_rejected(self):
        for bad in ("auto", "AUTO", "alice.", "a" * 129, "a b", "é",
                    "-alice", ".alice", "alice/bob", "x-model-perf", "", "   ", None, 5, ["a"]):
            with self.subTest(value=bad):
                self.assertIsNone(identity.normalize(bad))

    def test_a_reserved_device_name_before_the_first_dot_is_rejected(self):
        # P1-R1-01: Windows opens <id>-model-perf.csv as a device when the part before the first dot is a device name.
        for bad in ("aux.smith", "con.x", "nul.tar", "com1.5", "lpt1.2", "COM0.x", "Lpt0.a", "PRN.b.c",
                    "com9.x.y"):
            with self.subTest(value=bad):
                self.assertIsNone(identity.normalize(bad))

    def test_names_that_only_contain_or_end_in_a_device_name_are_kept(self):
        # A bare device word (`aux`) names `aux-model-perf.csv`, which is not a device, so it is kept like
        # the lookalikes below; only a dotted id with a device stem is refused (test above).
        for good in ("auxiliary", "console.x", "alice.con", "smith.aux", "com10", "lpt10.x", "nullable", "a.com1",
                     "com-1", "aux", "con", "nul", "prn", "com0", "com1", "com9", "lpt0", "lpt9"):
            with self.subTest(value=good):
                self.assertEqual(identity.normalize(good), good)

    def test_device_and_safe_id_rules_agree_across_identity_activation_guard_and_controller(self):
        # r2ehi/F-C1-1 parity: identity.normalize, activation._safe_id, dispatch_guard._safe_user and
        # performance.Engine must agree on the shared SAFE_ID + dotted-device rule. A bare device word
        # (`aux`) names `aux-model-perf.csv`, not a device, so it is kept everywhere; only a dotted id
        # whose part before the first dot is a device name (`aux.smith`) is refused. `auto`, a trailing
        # dot and a `-model-perf` suffix are identity-only extras (auto is also refused by the guard and
        # by activation._eligible_ledger_id, not by Engine/_safe_id alone), so they are not in this set;
        # identity's stricter pins live in test_unsafe_or_reserved_ids_are_rejected above.
        import activation
        import dispatch_guard
        import performance

        accepted = ("alice", "bob-smith", "aux", "con", "nul", "prn", "com0", "com1", "com9", "lpt0", "lpt9",
                    "AUX", "COM0", "auxiliary", "console.x", "alice.con", "smith.aux", "com10", "lpt10.x",
                    "nullable", "a.com1", "com-1", "bob.smith")
        refused = ("aux.smith", "con.x", "nul.tar", "com1.5", "lpt1.2", "com0.x", "lpt0.a", "prn.b.c",
                   "com9.x.y", "AUX.smith", "CoM1.5", "a b", "-alice", ".alice", "alice/bob", "é", "", "a" * 129)
        with tempfile.TemporaryDirectory() as directory:
            for value in accepted:
                with self.subTest(value=value):
                    self.assertEqual(identity.normalize(value), value.lower())
                    self.assertTrue(activation._safe_id(value), value)
                    self.assertTrue(dispatch_guard._safe_user(value), value)
                    self.assertEqual(performance.Engine(directory, value).user, value)
            for value in refused:
                with self.subTest(value=value):
                    self.assertIsNone(identity.normalize(value), value)
                    self.assertFalse(activation._safe_id(value), value)
                    self.assertFalse(dispatch_guard._safe_user(value), value)
                    with self.assertRaises(ValueError):
                        performance.Engine(directory, value)

    def test_the_longest_safe_id_is_kept(self):
        self.assertEqual(identity.normalize("a" * 128), "a" * 128)

    def test_no_character_is_replaced(self):
        self.assertIsNone(identity.normalize("al ice"))
        self.assertIsNone(identity.normalize("al@ice"))


class GhConfigDirTests(Sandbox):
    def where(self, env, platform=None):
        return identity.gh_config_dir(env, self.home, platform)

    def test_gh_config_dir_is_first(self):
        env = {"GH_CONFIG_DIR": str(self.base / "a"), "XDG_CONFIG_HOME": str(self.base / "b"),
               "APPDATA": str(self.base / "c")}
        self.assertEqual(self.where(env, "win32"), str(self.base / "a"))

    def test_xdg_config_home_gh_is_second(self):
        env = {"XDG_CONFIG_HOME": str(self.base / "b"), "APPDATA": str(self.base / "c")}
        self.assertEqual(self.where(env, "win32"), os.path.join(str(self.base / "b"), "gh"))

    def test_windows_app_data_github_cli_is_third(self):
        for name in ("APPDATA", "AppData"):
            with self.subTest(name=name):
                self.assertEqual(self.where({name: str(self.base / "c")}, "win32"),
                                 os.path.join(str(self.base / "c"), "GitHub CLI"))

    def test_app_data_is_ignored_off_windows(self):
        self.assertEqual(self.where({"APPDATA": str(self.base / "c")}, "darwin"),
                         os.path.join(str(self.home), ".config", "gh"))

    def test_home_dot_config_gh_is_last(self):
        self.assertEqual(self.where({}), os.path.join(str(self.home), ".config", "gh"))

    def test_relative_empty_and_nul_values_are_ignored(self):
        env = {"GH_CONFIG_DIR": "relative/dir", "XDG_CONFIG_HOME": "also/relative"}
        self.assertEqual(self.where(env), os.path.join(str(self.home), ".config", "gh"))
        for bad in ("", "  ", "/abs\x00dir"):
            with self.subTest(value=bad):
                self.assertEqual(self.where({"GH_CONFIG_DIR": bad}), os.path.join(str(self.home), ".config", "gh"))

    def test_nothing_without_a_home_and_no_variable(self):
        self.assertIsNone(identity.gh_config_dir({}, None))

MODERN = textwrap.dedent("""\
    github.com:
        git_protocol: https
        users:
            alice:
        user: alice
    """)
LEGACY = textwrap.dedent("""\
    github.com:
        user: alice
        oauth_token: %s
        git_protocol: https
    """) % TOKEN
NESTED_TOKEN = textwrap.dedent("""\
    github.com:
        users:
            alice:
                oauth_token: %s
            bob:
                oauth_token: %s
        user: alice
        git_protocol: https
    """) % (TOKEN, TOKEN)


class ParseHostsTests(unittest.TestCase):
    def test_modern_layout_gives_the_active_user_and_the_account_map(self):
        self.assertEqual(identity.parse_hosts(MODERN), {"github.com": {"user": "alice", "users": ["alice"]}})

    def test_the_active_user_is_the_user_key_not_a_map_entry(self):
        text = "github.com:\n    users:\n        alice:\n        bob:\n    user: bob\n"
        self.assertEqual(identity.parse_hosts(text), {"github.com": {"user": "bob", "users": ["alice", "bob"]}})

    def test_legacy_layout_has_no_account_map_and_never_returns_the_token(self):
        result = identity.parse_hosts(LEGACY)
        self.assertEqual(result, {"github.com": {"user": "alice", "users": []}})
        self.assertNotIn(TOKEN, repr(result))

    def test_a_token_nested_under_an_account_is_never_returned(self):
        result = identity.parse_hosts(NESTED_TOKEN)
        self.assertEqual(result, {"github.com": {"user": "alice", "users": ["alice", "bob"]}})
        self.assertNotIn("SECRET", repr(result))

    def test_a_login_literally_named_user_is_not_the_active_user(self):
        for text in ("github.com:\n    users:\n        user:\n        alice:\n    user: alice\n",
                     "github.com:\n    user: alice\n    users:\n        user:\n        alice:\n"):
            with self.subTest(text=text):
                result = identity.parse_hosts(text)["github.com"]
                self.assertEqual(result["user"], "alice")
                self.assertEqual(sorted(result["users"]), ["alice", "user"])

    def test_a_tagged_or_flow_value_on_a_key_nobody_reads_is_skipped(self):
        text = ("github.com:\n    oauth_token: !!null %s\n    git_protocol: !!str https\n    editor: {a: b}\n"
                "    user: alice\n") % TOKEN
        result = identity.parse_hosts(text)
        self.assertEqual(result, {"github.com": {"user": "alice", "users": []}})
        self.assertNotIn(TOKEN, repr(result))

    def test_a_login_named_user_alone_under_users_is_not_an_active_user(self):
        result = identity.parse_hosts("github.com:\n    users:\n        user:\n")["github.com"]
        self.assertIsNone(result["user"])
        self.assertEqual(result["users"], ["user"])

    def test_several_hosts(self):
        text = "github.com:\n    user: alice\nghe.example.com:\n    user: bob\n"
        self.assertEqual(identity.parse_hosts(text), {"github.com": {"user": "alice", "users": []},
                                                      "ghe.example.com": {"user": "bob", "users": []}})

    def test_a_host_with_a_port(self):
        self.assertEqual(identity.parse_hosts("ghe.example.com:8443:\n    user: bob\n"),
                         {"ghe.example.com:8443": {"user": "bob", "users": []}})

    def test_quotes_inline_comments_blank_and_comment_lines(self):
        for line in ('user: "alice"', "user: 'alice'", "user: alice # my login", "user: alice   ", 'user: "alice" # c'):
            with self.subTest(line=line):
                text = "# header\n\ngithub.com:\n    # note\n    %s\n" % line
                self.assertEqual(identity.parse_hosts(text)["github.com"]["user"], "alice")

    def test_a_hash_inside_a_quoted_value_is_kept(self):
        self.assertEqual(identity.parse_hosts('github.com:\n    user: "a#b"\n')["github.com"]["user"], "a#b")

    def test_crlf_and_a_byte_order_mark(self):
        text = "\ufeffgithub.com:\r\n    git_protocol: https\r\n    user: alice\r\n"
        self.assertEqual(identity.parse_hosts(text), {"github.com": {"user": "alice", "users": []}})

    def test_an_empty_user_value_is_no_user(self):
        self.assertIsNone(identity.parse_hosts("github.com:\n    user:\n")["github.com"]["user"])
        self.assertIsNone(identity.parse_hosts('github.com:\n    user: ""\n')["github.com"]["user"])

    def test_text_with_no_hosts_is_empty(self):
        for text in ("", "\n\n", "# only a comment\n"):
            self.assertEqual(identity.parse_hosts(text), {})

    def test_what_this_parser_cannot_read_is_a_value_error_not_a_guess(self):
        for text in ("github.com:\n\tuser: alice\n",              # tab indentation
                     "github.com: {user: alice}\n",                # flow mapping
                     "github.com:\n    user: [alice]\n",          # flow sequence
                     "github.com:\n    user: &name alice\n",      # anchor
                     "github.com:\n    user: *name\n",            # alias
                     "github.com:\n    user: !!str alice\n",      # tag
                     "github.com:\n    user: |\n        alice\n"):  # block scalar
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    identity.parse_hosts(text)


class GhAccountsTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.config = self.base / "gh-config"
        self.env = {"GH_CONFIG_DIR": str(self.config)}

    def hosts(self, text):
        return self.put(self.config / "hosts.yml", text)

    def accounts(self, **extra):
        return identity.gh_accounts(dict(self.env, **extra), self.home)

    def test_modern_file_gives_active_user_and_the_other_accounts(self):
        self.hosts("github.com:\n    users:\n        alice:\n        bob:\n    user: bob\n")
        self.assertEqual(self.accounts(), ("bob", ["alice"], None))

    def test_legacy_file_gives_the_user_and_no_token(self):
        self.hosts(LEGACY)
        result = self.accounts()
        self.assertEqual(result, ("alice", [], None))
        self.assertNotIn(TOKEN, repr(result))

    def test_a_tagged_token_on_another_key_does_not_hide_the_user(self):
        self.hosts("github.com:\n    oauth_token: !!null %s\n    git_protocol: !!str https\n    user: alice\n" % TOKEN)
        result = self.accounts()
        self.assertEqual(result, ("alice", [], None))
        self.assertNotIn(TOKEN, repr(result))

    def test_a_tagged_user_value_fails_closed(self):
        self.hosts("github.com:\n    user: !!null alice\n")
        self.assertEqual(self.accounts(), (None, [], "gh_config_unparsed"))

    def test_an_unreadable_users_map_fails_closed(self):
        self.hosts("github.com:\n    users: {}\n    user: alice\n")
        self.assertEqual(self.accounts(), (None, [], "gh_config_unparsed"))

    def test_no_user_key_gives_nothing(self):
        self.hosts("github.com:\n    oauth_token: %s\n    git_protocol: https\n" % TOKEN)
        result = self.accounts()
        self.assertEqual(result, (None, [], None))
        self.assertNotIn(TOKEN, repr(result))

    def test_a_missing_config_is_silent(self):
        self.assertEqual(self.accounts(), (None, [], None))

    def test_gh_host_names_the_host_when_it_has_an_entry(self):
        self.hosts("github.com:\n    user: alice\nghe.example.com:\n    user: bob\n")
        self.assertEqual(self.accounts(GH_HOST="ghe.example.com")[0], "bob")
        self.assertEqual(self.accounts(GH_HOST="missing.example.com")[0], "alice")

    def test_github_com_wins_over_other_hosts(self):
        self.hosts("ghe.example.com:\n    user: bob\ngithub.com:\n    user: alice\n")
        self.assertEqual(self.accounts()[0], "alice")

    def test_the_only_host_is_used_when_it_is_not_github_com(self):
        self.hosts("ghe.example.com:\n    user: bob\n")
        self.assertEqual(self.accounts()[0], "bob")

    def test_several_hosts_none_of_them_github_com_gives_nothing(self):
        self.hosts("a.example.com:\n    user: bob\nb.example.com:\n    user: carol\n")
        self.assertEqual(self.accounts(), (None, [], None))

    def test_unparseable_unreadable_and_oversize_files_are_skipped_with_a_reason(self):
        cases = (("tab", "github.com:\n\tuser: alice\n", "gh_config_unparsed"),
                 ("flow", "github.com: {user: alice}\n", "gh_config_unparsed"),
                 ("oversize", "github.com:\n    user: alice\n" + "# pad\n" * 20000, "gh_config_unreadable"),
                 ("not utf8", b"github.com:\n    user: \xff\xfe\n", "gh_config_unreadable"))
        for name, text, reason in cases:
            with self.subTest(case=name):
                self.hosts(text)
                self.assertEqual(self.accounts(), (None, [], reason))

    def test_a_directory_in_place_of_the_file_is_skipped_with_a_reason(self):
        (self.config / "hosts.yml").mkdir(parents=True)
        self.assertEqual(self.accounts(), (None, [], "gh_config_unreadable"))

    def test_a_symlinked_hosts_file_is_read(self):
        target = self.put(self.base / "dotfiles" / "hosts.yml", MODERN)
        self.config.mkdir()
        try:
            (self.config / "hosts.yml").symlink_to(target)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(self.accounts()[0], "alice")

    def test_a_fifo_is_never_opened_blocking(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no fifo")
        self.config.mkdir()
        os.mkfifo(str(self.config / "hosts.yml"))
        self.assertEqual(self.accounts(), (None, [], "gh_config_unreadable"))

    def test_the_directory_order_is_the_one_gh_uses(self):
        xdg = self.base / "xdg"
        self.put(xdg / "gh" / "hosts.yml", "github.com:\n    user: from-xdg\n")
        self.put(self.home / ".config" / "gh" / "hosts.yml", "github.com:\n    user: from-home\n")
        self.assertEqual(identity.gh_accounts({"XDG_CONFIG_HOME": str(xdg)}, self.home)[0], "from-xdg")
        self.assertEqual(identity.gh_accounts({}, self.home)[0], "from-home")
        self.hosts("github.com:\n    user: from-config-dir\n")
        self.assertEqual(self.accounts(XDG_CONFIG_HOME=str(xdg))[0], "from-config-dir")


GLAB = textwrap.dedent("""\
    git_protocol: ssh
    check_update: true
    host: gitlab.com
    hosts:
        gitlab.com:
            token: %s
            api_host: gitlab.com
            git_protocol: ssh
            user: alice
    """) % TOKEN


GLAB_TAGGED = textwrap.dedent("""\
    check_update: false
    display_hyperlinks: false
    editor: !!null vim
    aliases: {}
    host: gitlab.com
    hosts:
        gitlab.com:
            api_host: gitlab.com
            git_protocol: https
            token: !!null glpat-SECRETTOKENVALUE0123
            user: alice
        git.example.com:
            api_host: git.example.com
            git_protocol: ssh
            token: !!null glpat-SECRETTOKENVALUE4567
            user: bob
    """)


class GlabAccountTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.config = self.base / "glab-config"
        self.env = {"GLAB_CONFIG_DIR": str(self.config)}

    def config_file(self, text):
        return self.put(self.config / "config.yml", text)

    def account(self, **extra):
        return identity.glab_account(dict(self.env, **extra), self.home)

    def test_the_user_under_the_host_is_read_and_the_token_is_not_returned(self):
        self.config_file(GLAB)
        result = self.account()
        self.assertEqual(result, ("alice", None))
        self.assertNotIn(TOKEN, repr(result))

    def test_a_realistic_config_with_tagged_tokens_and_empty_aliases_still_returns_the_user(self):
        self.config_file(GLAB_TAGGED)
        result = self.account()
        self.assertEqual(result, ("alice", None))
        self.assertEqual(self.account(GITLAB_HOST="git.example.com"), ("bob", None))
        self.assertNotIn("SECRETTOKEN", repr(result))

    def test_a_tag_on_the_user_value_fails_closed(self):
        self.config_file("hosts:\n    gitlab.com:\n        token: x\n        user: !!null alice\n")
        self.assertEqual(self.account(), (None, "glab_config_unparsed"))

    def test_an_unreadable_hosts_section_or_host_entry_fails_closed(self):
        for text in ("hosts: {gitlab.com: {user: alice}}\n",
                     "hosts: &hosts\n    gitlab.com:\n        user: alice\n",
                     "hosts:\n    gitlab.com: {user: alice}\n"):
            with self.subTest(text=text):
                self.config_file(text)
                self.assertEqual(self.account(), (None, "glab_config_unparsed"))

    def test_no_user_key_or_no_file_gives_nothing(self):
        self.assertEqual(self.account(), (None, None))
        self.config_file("hosts:\n    gitlab.com:\n        token: %s\n" % TOKEN)
        self.assertEqual(self.account(), (None, None))

    def test_the_host_choice_is_gitlab_host_then_gitlab_com_then_the_only_host(self):
        self.config_file("hosts:\n    gitlab.com:\n        user: alice\n    git.example.com:\n        user: bob\n")
        self.assertEqual(self.account()[0], "alice")
        self.assertEqual(self.account(GITLAB_HOST="git.example.com")[0], "bob")
        self.config_file("hosts:\n    git.example.com:\n        user: bob\n")
        self.assertEqual(self.account()[0], "bob")
        self.config_file("hosts:\n    a.example.com:\n        user: bob\n    b.example.com:\n        user: carol\n")
        self.assertEqual(self.account(), (None, None))

    def test_only_the_hosts_section_counts(self):
        self.config_file("user: not-this-one\nhost: gitlab.com\n")
        self.assertEqual(self.account(), (None, None))

    def test_unparseable_and_unreadable_files_are_skipped_with_a_reason(self):
        self.config_file("hosts:\n\tgitlab.com:\n        user: alice\n")
        self.assertEqual(self.account(), (None, "glab_config_unparsed"))
        (self.config / "config.yml").unlink()
        (self.config / "config.yml").mkdir()
        self.assertEqual(self.account(), (None, "glab_config_unreadable"))

    def test_the_directory_order(self):
        xdg = self.base / "xdg"
        self.put(xdg / "glab-cli" / "config.yml", "hosts:\n    gitlab.com:\n        user: from-xdg\n")
        self.put(self.home / ".config" / "glab-cli" / "config.yml", "hosts:\n    gitlab.com:\n        user: from-home\n")
        self.assertEqual(identity.glab_account({"XDG_CONFIG_HOME": str(xdg)}, self.home)[0], "from-xdg")
        self.assertEqual(identity.glab_account({}, self.home)[0], "from-home")
        self.config_file("hosts:\n    gitlab.com:\n        user: from-dir\n")
        self.assertEqual(self.account(XDG_CONFIG_HOME=str(xdg))[0], "from-dir")


@unittest.skipIf(os.name == "nt", "the fake git is a POSIX shell script")
class GitGithubUserTests(Sandbox):
    def fake_git(self, body):
        directory = self.base / "bin"
        directory.mkdir(exist_ok=True)
        path = directory / "git"
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return {"PATH": str(directory)}

    def test_it_runs_exactly_one_global_config_read_from_the_home_directory(self):
        argv, cwd, child = self.base / "argv.txt", self.base / "cwd.txt", self.base / "env.txt"
        env = self.fake_git("printf '%%s\\n' \"$@\" > %s\npwd -P > %s\n/usr/bin/env > %s\nprintf 'Alice\\n'\n"
                            % (shlex.quote(str(argv)), shlex.quote(str(cwd)), shlex.quote(str(child))))
        env.update(GITHUB_TOKEN="tok", GH_TOKEN="tok", OPTIMAX_USER="x", OPENAI_API_KEY="k")
        self.assertEqual(identity.git_github_user(env, self.home, timeout=10.0), ("Alice", None))
        self.assertEqual(argv.read_text().split(), ["config", "--global", "--includes", "--get", "github.user"])
        self.assertEqual(Path(cwd.read_text().strip()), self.home.resolve())
        names = {line.split("=", 1)[0] for line in child.read_text().splitlines()}
        for leaked in ("GITHUB_TOKEN", "GH_TOKEN", "OPTIMAX_USER", "OPENAI_API_KEY"):
            self.assertNotIn(leaked, names)
        lines = child.read_text().splitlines()
        self.assertIn("HOME=" + str(self.home), lines)
        self.assertIn("GIT_TERMINAL_PROMPT=0", lines)
        self.assertIn("GIT_OPTIONAL_LOCKS=0", lines)

    def test_an_unset_key_is_silent_and_another_failure_has_a_reason(self):
        self.assertEqual(identity.git_github_user(self.fake_git("exit 1\n"), self.home, timeout=10.0), (None, None))
        self.assertEqual(identity.git_github_user(self.fake_git("exit 2\n"), self.home, timeout=10.0), (None, "git_failed"))

    def test_a_missing_git_binary_yields_nothing_with_a_reason(self):
        empty = self.base / "nothing"
        empty.mkdir()
        self.assertEqual(identity.git_github_user({"PATH": str(empty)}, self.home), (None, "git_unavailable"))

    def test_a_slow_git_is_cut_off_with_its_children(self):
        import inspect
        self.assertEqual(inspect.signature(identity.git_github_user).parameters["timeout"].default, 5.0)
        self.assertEqual(inspect.signature(identity.detect).parameters["git_timeout"].default, 5.0)

        env = self.fake_git("/bin/sleep 5\nprintf 'late\\n'\n")
        started = time.monotonic()
        result = identity.git_github_user(env, self.home, timeout=0.3)
        self.assertEqual(result, (None, "git_timeout"))
        self.assertLess(time.monotonic() - started, 2.5)

    def test_no_home_means_no_command(self):
        marker = self.base / "ran"
        env = self.fake_git("/usr/bin/touch %s\n" % shlex.quote(str(marker)))
        self.assertEqual(identity.git_github_user(env, None), (None, "no_home"))
        self.assertFalse(marker.exists())
        identity.git_github_user(env, self.home, timeout=10.0)  # control: the same fake does run with a home
        self.assertTrue(marker.exists())

    def test_with_the_real_git_only_the_global_config_counts(self):
        if shutil.which("git") is None:
            self.skipTest("git unavailable")
        project = self.base / "project"
        project.mkdir()
        subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True,
                       env=dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1"))
        self.put(project / ".git" / "config", "[github]\n    user = teammate\n")
        self.put(self.home / ".gitconfig", "[include]\n    path = extra.gitconfig\n")
        env = {"PATH": os.environ.get("PATH", "")}
        self.assertEqual(identity.git_github_user(env, self.home), (None, None))
        self.put(self.home / "extra.gitconfig", "[github]\n    user = Alice\n")
        self.assertEqual(identity.git_github_user(env, self.home), ("Alice", None))

    def test_email_and_name_are_never_an_id(self):
        if shutil.which("git") is None:
            self.skipTest("git unavailable")
        self.put(self.home / ".gitconfig", "[user]\n    email = a@example.test\n    name = Alice Example\n")
        self.assertEqual(identity.git_github_user({"PATH": os.environ.get("PATH", "")}, self.home), (None, None))


class DetectTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.gh = self.base / "gh"
        self.glab = self.base / "glab"
        self.empty = self.base / "empty-bin"
        self.empty.mkdir()
        self.env = {"GH_CONFIG_DIR": str(self.gh), "GLAB_CONFIG_DIR": str(self.glab), "PATH": str(self.empty)}

    def git_returns(self, value, marker=None):
        _hostcase.require_posix_shell(self)
        directory = self.base / "bin"
        directory.mkdir(exist_ok=True)
        body = ("#!/bin/sh\n" + ("/usr/bin/touch %s\n" % shlex.quote(str(marker)) if marker else "")
                + "printf '%%s\\n' %s\n" % shlex.quote(value))
        (directory / "git").write_text(body, encoding="utf-8")
        (directory / "git").chmod(0o755)
        self.env["PATH"] = str(directory)

    def detect(self, **keywords):
        return identity.detect(self.env, self.home, **keywords)

    def test_nothing_anywhere_is_an_empty_list_and_never_an_error(self):
        self.assertEqual(self.detect(), {"candidates": [], "reasons": ["git_unavailable"]})

    def test_order_is_gh_active_then_other_gh_accounts_then_git_then_glab(self):
        self.put(self.gh / "hosts.yml", "github.com:\n    users:\n        Work:\n        Home:\n    user: Work\n")
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: Lab\n")
        self.git_returns("GitUser")
        self.assertEqual(self.detect(git_timeout=10.0)["candidates"],
                         [("work", "gh"), ("home", "gh"), ("gituser", "git_github_user"), ("lab", "glab")])

    def test_the_same_id_from_two_sources_is_listed_once_case_insensitively(self):
        self.put(self.gh / "hosts.yml", "github.com:\n    user: Alice\n")
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: alice\n")
        marker = self.base / "git-ran"
        self.git_returns("ALICE", marker)
        self.assertEqual(self.detect(git_timeout=10.0)["candidates"], [("alice", "gh")])
        self.assertTrue(marker.exists(), "git did run and answered, so the single entry is a real merge")

    def test_git_is_the_fallback_when_gh_has_no_user(self):
        self.put(self.gh / "hosts.yml", "github.com:\n    oauth_token: %s\n" % TOKEN)
        self.git_returns("fallback")
        result = self.detect(git_timeout=10.0)
        self.assertEqual(result["candidates"], [("fallback", "git_github_user")])
        self.assertNotIn(TOKEN, repr(result))

    def test_unsafe_detected_ids_are_skipped_with_a_reason(self):
        # A bare device word (`con`) is a valid detected id: `con-model-perf.csv` is not a device.
        self.put(self.gh / "hosts.yml", "github.com:\n    user: con\n")
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: has space\n")
        result = self.detect()
        self.assertEqual(result["candidates"], [("con", "gh")])
        self.assertIn("unsafe_detected_id", result["reasons"])

    def test_source_problems_are_reasons_not_exceptions(self):
        self.put(self.gh / "hosts.yml", "github.com: {user: alice}\n")
        self.put(self.glab / "config.yml", "hosts:\n\tx: y\n")
        reasons = self.detect()["reasons"]
        self.assertIn("gh_config_unparsed", reasons)
        self.assertIn("glab_config_unparsed", reasons)

    def test_a_source_that_raises_is_skipped(self):
        self.put(self.gh / "hosts.yml", "github.com:\n    user: alice\n")
        self.put(self.glab / "config.yml", "hosts:\n    gitlab.com:\n        user: lab\n")
        original = identity.gh_accounts
        identity.gh_accounts = lambda env, home: 1 / 0
        try:
            result = self.detect()
        finally:
            identity.gh_accounts = original
        self.assertEqual(result["candidates"], [("lab", "glab")])
        self.assertIn("gh_error", result["reasons"])

    @unittest.skipIf(os.name == "nt", "the fake git is a POSIX shell script")
    def test_allow_git_false_never_starts_a_process(self):
        marker = self.base / "git-ran"
        self.git_returns("someone", marker)
        self.put(self.gh / "hosts.yml", "github.com:\n    oauth_token: x\n")
        result = self.detect(allow_git=False)
        self.assertEqual(result["candidates"], [])
        self.assertFalse(marker.exists())
        self.assertNotIn("git_unavailable", result["reasons"])
        self.assertEqual(self.detect(git_timeout=10.0)["candidates"], [("someone", "git_github_user")])
        self.assertTrue(marker.exists())

    def test_email_and_name_alone_yield_no_candidate(self):
        if shutil.which("git") is None:
            self.skipTest("git unavailable")
        self.put(self.home / ".gitconfig", "[user]\n    email = a@example.test\n    name = alice\n")
        self.env["PATH"] = os.environ.get("PATH", "")
        self.assertEqual(self.detect()["candidates"], [])

    def test_the_default_environment_and_home_are_the_process_ones(self):
        saved = dict(os.environ)
        try:
            os.environ["HOME"] = str(self.home)
            os.environ["GH_CONFIG_DIR"] = str(self.gh)
            self.put(self.gh / "hosts.yml", "github.com:\n    user: viaenv\n")
            self.assertEqual(identity.detect(allow_git=False)["candidates"], [("viaenv", "gh")])
        finally:
            os.environ.clear()
            os.environ.update(saved)



class DocstringTests(unittest.TestCase):
    def test_tree_docstring_says_what_happens_to_list_items(self):
        # P1-R1-07: a `- key: value` line is read as a key named `- key`, so it is not "skipped".
        text = identity._tree.__doc__
        self.assertNotIn("list items, document markers) are skipped", text)
        self.assertIn("- key: value", text)
        self.assertIn("- key", identity._tree("- key: value\n"))


class PatternTests(unittest.TestCase):
    def test_every_safe_id_pattern_is_the_same_string(self):
        import activation
        import dispatch_guard
        import performance
        patterns = {"identity": identity.SAFE_ID.pattern, "activation": activation._SAFE_ID.pattern,
                    "dispatch_guard": dispatch_guard._SAFE_ID.pattern, "performance": performance._SAFE_ID.pattern}
        self.assertEqual(len(set(patterns.values())), 1, patterns)


if __name__ == "__main__":
    unittest.main()
